import assert from "node:assert/strict";
import { readFile, writeFile } from "node:fs/promises";
import { test } from "node:test";
import { chromium } from "playwright";

test("HR commences, moves, separates and rehires the same fictional personnel record", async () => {
  const ui = process.env.SKILLPOOL_ACCEPTANCE_UI;
  const api = process.env.SKILLPOOL_ACCEPTANCE_API;
  const password = process.env.STAGE11_BROWSER_PASSWORD;
  const clockFile = process.env.STAGE11_EMPLOYMENT_CLOCK;
  assert.equal(ui, "http://127.0.0.1:55171");
  assert.equal(api, "http://127.0.0.1:55180");
  assert.ok(password && clockFile, "Use the isolated Mission 3 browser fixture and clock file.");
  const initialDay = (await readFile(clockFile, "utf8")).trim();
  const separationDay = "2026-12-05";
  assert.equal(initialDay, "2026-12-04");
  const channel = process.env.SCREENSHOT_BROWSER_CHANNEL ?? "chrome";
  const browser = await chromium.launch(channel === "chromium" ? {} : { channel });

  async function login(page, role, target) {
    await page.goto(ui + "/login");
    await page.getByLabel("Work Email").fill(`m3-${role}@example.com`);
    await page.getByLabel("Password", { exact: true }).fill(password);
    await page.getByRole("button", { name: "Sign In", exact: true }).click();
    await page.waitForURL(ui + target);
  }

  try {
    const page = await browser.newPage({ viewport: { width: 1200, height: 850 } });
    await login(page, "hr", "/hr");
    await page.getByRole("link", { name: "Create pre-employment record" }).click();
    await page.getByLabel("Full name").fill("Fictional Employment Browser");
    await page.getByRole("combobox", { name: /^Department/ }).selectOption({ label: "Lifecycle Source" });
    await page.getByRole("button", { name: "Create record", exact: true }).click();
    const reference = await page.getByText(/^HR-\d{4}-\d{6,}$/).textContent();
    await page.getByRole("link", { name: "Manage employment" }).click();
    const id = new URL(page.url()).searchParams.get("id");
    await page.getByText("Pre-employment", { exact: true }).waitFor();

    async function savePlacement(action, day, department, jobTitle, classification) {
      await page.getByRole("button", { name: action, exact: true }).first().click();
      await page.getByLabel("Effective date").fill(day);
      await page.getByLabel("Employment department").selectOption({ label: department });
      await page.getByLabel("Employment job title").selectOption({ label: jobTitle });
      if (classification) await page.getByLabel("Classification").selectOption(classification);
      page.once("dialog", dialog => dialog.accept());
      await page.getByRole("button", { name: action, exact: true }).last().click();
      await page.getByText("Employment change saved.", { exact: true }).waitFor();
    }

    // Mission 3 separates employment recording from account activation/onboarding.
    await savePlacement("Commence employment", "2026-12-01", "Lifecycle Source", "Engineer I", "REGULAR");
    await page.getByText("Active employment", { exact: true }).waitFor();
    await savePlacement("Change placement", initialDay, "Lifecycle Destination", "Engineer II");
    await page.getByText(/Current placement: Lifecycle Destination/).waitFor();

    const destination = await browser.newPage();
    await login(destination, "destination", "/hr");
    await destination.getByRole("link", { name: "Personnel", exact: true }).click();
    const destinationRow = destination.getByRole("listitem").filter({ has:
      destination.getByRole("link", { name: "Fictional Employment Browser", exact: true }) }).last();
    await destinationRow.getByText("Active employment", { exact: true }).waitFor();
    await destinationRow.getByText("No account linked", { exact: true }).waitFor();
    await destinationRow.getByRole("link", { name: "Fictional Employment Browser", exact: true }).click();
    await destination.getByText("No employment episodes to display.", { exact: true }).waitFor();
    assert.equal(await destination.getByText("Intake reference", { exact: true }).count(), 0);
    await destination.getByRole("link", { name: "Manage employment" }).click();
    await destination.getByRole("button", { name: "Separate employment" }).waitFor();
    assert.equal(await destination.getByText(/2026-12-01|Lifecycle Source/).count(), 0);
    await destination.close();

    await page.getByRole("button", { name: "Separate employment", exact: true }).first().click();
    await page.getByLabel("First day no longer employed").fill(separationDay);
    await page.getByLabel("Separation category").selectOption("resignation");
    await page.getByLabel("Justification").fill("Fictional browser separation.");
    page.once("dialog", dialog => dialog.accept());
    await page.getByRole("button", { name: "Separate employment", exact: true }).last().click();
    await page.getByText("Separation scheduled", { exact: true }).waitFor();
    await writeFile(clockFile, separationDay, "utf8");
    await page.getByRole("button", { name: "Refresh employment" }).click();
    await page.getByText("Separated", { exact: true }).waitFor();
    await page.getByText(/Last employed day 2026-12-04/).waitFor();
    await savePlacement("Rehire", separationDay, "Lifecycle Destination", "Engineer II", "REGULAR");
    await page.getByText("Active employment", { exact: true }).waitFor();
    await page.getByLabel("History view").selectOption("events");
    for (const event of ["commenced", "moved", "separated", "rehired"]) {
      await page.getByText(event, { exact: true }).last().waitFor();
    }
    await page.setViewportSize({ width: 390, height: 850 });
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth), 390);
    await page.getByRole("link", { name: "Back to personnel record" }).click();
    await page.getByText(reference, { exact: true }).waitFor();

    const manager = await browser.newPage();
    await login(manager, "manager", "/manager");
    const result = await manager.evaluate(async ({ api, id }) => {
      const token = sessionStorage.getItem("skillpool_access_token");
      return (await fetch(`${api}/hr/personnel/${id}/employment`, {
        headers: { Authorization: `Bearer ${token}` },
      })).status;
    }, { api, id });
    assert.equal(result, 403);
  } finally {
    await writeFile(clockFile, initialDay, "utf8");
    await browser.close();
  }
});
