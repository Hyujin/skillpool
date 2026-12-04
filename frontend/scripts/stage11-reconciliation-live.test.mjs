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
    await page.getByRole("button", { name: "Commence employment", exact: true }).first().click();
    await page.getByLabel("Effective date").fill("2026-12-04");
    await page.getByLabel("Employment department").selectOption({ label: "Cutover Engineering" });
    await page.getByLabel("Employment job title").selectOption({ label: "Cutover Engineer" });
    await page.getByLabel("Classification").selectOption("REGULAR");
    page.once("dialog", dialog => dialog.accept());
    await page.getByRole("button", { name: "Commence employment", exact: true }).last().click();
    await page.getByText("Employment change saved.").waitFor();
    await page.setViewportSize({ width: 390, height: 850 });
    page.once("dialog", dialog => dialog.accept());
    await page.getByRole("button", { name: "Confirm HR employment authority" }).click();
    await page.getByText(/Verified HR employment/).waitFor();
    await page.reload();
    await page.getByText(/Verified HR employment/).waitFor();
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth), 390);
  } finally {
    await browser.close();
  }
});
