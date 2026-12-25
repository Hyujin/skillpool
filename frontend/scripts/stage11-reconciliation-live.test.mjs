import assert from "node:assert/strict";
import { test } from "node:test";
import { chromium } from "playwright";

test("scoped HR confirms employment authority for a separately linked identity", async () => {
  const ui = process.env.SKILLPOOL_ACCEPTANCE_UI;
  const password = process.env.M4_FIXTURE_PASSWORD;
  const id = process.env.M4_FIXTURE_PERSONNEL_ID;
  assert.equal(ui, "http://127.0.0.1:55173");
  assert.ok(password && /^\d+$/.test(id ?? ""), "Use the isolated reconciliation browser fixture.");
  const browser = await chromium.launch({ channel: "chrome" });
  try {
    const page = await browser.newPage({ viewport: { width: 1200, height: 850 } });
    await page.goto(ui + "/login");
    await page.getByLabel("Work Email").fill("cutover-hr@example.com");
    await page.getByLabel("Password", { exact: true }).fill(password);
    await page.getByRole("button", { name: "Sign In", exact: true }).click();
    await page.waitForURL(ui + "/hr");
    await page.getByRole("link", { name: "Personnel", exact: true }).click();
    await page.getByRole("link", { name: "Fictional Cutover employee", exact: true }).click();
    assert.equal(new URL(page.url()).searchParams.get("id"), id);
    await page.getByRole("link", { name: "Manage employment" }).click();
    await page.getByText(/Legacy employment record/).waitFor();
    const commence = page.getByRole("button", { name: "Start employment", exact: true }).first();
    await commence.waitFor();
    if (!(await commence.isEnabled())) {
      await page.getByText(/Commencement requires verified official legal identity/).waitFor();
      await page.getByRole("link", { name: "Back to personnel record" }).click();
      await page.getByRole("button", { name: "Official identity", exact: true }).click();
      await page.getByText(/^(Record legal name|Edit legal name)$/).click();
      const fullName = page.getByLabel("Full legal name");
      await fullName.waitFor();
      if (!(await fullName.inputValue())) {
        await fullName.fill("Fictional Cutover employee");
        page.once("dialog", dialog => dialog.accept());
        await page.getByRole("button", { name: "Save official identity" }).click();
        await page.getByText(/Current legal name: Fictional Cutover employee/).waitFor();
      }
      await page.getByText("Verify legal identity", {exact:true}).click();
      await page.getByLabel("Verification outcome").selectOption("verified");
      page.once("dialog", dialog => dialog.accept());
      await page.getByRole("button", { name: "Record official verification" }).click();
      await page.getByText("Official verification: Verified", { exact: true }).waitFor();
      await page.getByRole("link", { name: "Manage employment" }).click();
      await page.getByText("The current official legal identity is verified.", { exact: true }).waitFor();
    }
    await page.getByRole("button", { name: "Start employment", exact: true }).first().click();
    await page.getByLabel("Effective date").fill("2026-12-04");
    await page.getByLabel("Employment department").selectOption({ label: "Cutover Engineering" });
    await page.getByLabel("Employment job title").selectOption({ label: "Cutover Engineer" });
    await page.getByLabel("Classification").selectOption("REGULAR");
    page.once("dialog", dialog => dialog.accept());
    await page.getByRole("button", { name: "Start employment", exact: true }).last().click();
    await page.getByText("Employment change saved.").waitFor();
    await page.setViewportSize({ width: 390, height: 850 });
    await page.getByRole("button", { name: "Confirm HR employment authority" }).click();
    await page.getByRole("button", { name: "Use verified HR employment" }).click();
    await page.getByText(/Verified HR employment/).waitFor();
    await page.reload();
    await page.getByText(/Verified HR employment/).waitFor();
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth), 390);
  } finally {
    await browser.close();
  }
});
