import assert from "node:assert/strict";
import { test } from "node:test";
import { chromium } from "playwright";

test("disposable HR user creates an intake record through the live workspace", async () => {
  const ui = process.env.SKILLPOOL_ACCEPTANCE_UI;
  const api = process.env.SKILLPOOL_ACCEPTANCE_API;
  const password = process.env.STAGE11_BROWSER_PASSWORD;
  assert.equal(ui, "http://127.0.0.1:55171");
  assert.equal(api, "http://127.0.0.1:55180");
  assert.ok(password, "Disposable test credentials required.");
  const channel = process.env.SCREENSHOT_BROWSER_CHANNEL ?? "chrome";
  const browser = await chromium.launch(channel === "chromium" ? {} : { channel });

  async function login(page, role) {
    await page.goto(ui + "/login");
    await page.getByLabel("Work Email").fill(`stage11-${role}@example.com`);
    await page.getByLabel("Password", { exact: true }).fill(password);
    await page.getByRole("button", { name: "Sign In", exact: true }).click();
  }

  try {
    const page = await browser.newPage({ viewport: { width: 1200, height: 850 } });
    await login(page, "hr");
    await page.waitForURL(ui + "/hr");
    await page.getByRole("link", { name: "Personnel", exact: true }).click();
    await page.getByRole("link", { name: "Create pre-employment record" }).click();
    await page.getByLabel("Prospect name").fill("Fictional browser intake");
    await page.getByLabel("Intake reference").fill(`BROWSER-${Date.now()}`);
    await page.getByLabel("Department").selectOption({ label: "Browser Department" });
    const creation = page.waitForResponse(response => response.url() === api + "/hr/personnel"
      && response.request().method() === "POST");
    await page.getByRole("button", { name: "Create record", exact: true }).click();
    const response = await creation;
    assert.equal(response.status(), 201);
    assert.equal((await response.json()).has_account, false);
    await page.getByText("No login linked", { exact: true }).waitFor();
    await page.getByRole("link", { name: "Back to personnel directory" }).click();
    await page.getByRole("link", { name: "Fictional browser intake" }).last().click();
    await page.getByRole("heading", { name: "Fictional browser intake" }).waitFor();
    await page.setViewportSize({ width: 390, height: 850 });
    await page.getByRole("button", { name: "Open navigation" }).click();
    await page.keyboard.press("Escape");
    await page.getByRole("button", { name: "Open navigation" }).waitFor();
    for (const theme of ["light", "dark"]) {
      await page.getByLabel("Color theme").selectOption(theme);
      assert.equal(await page.evaluate(() => document.documentElement.scrollWidth), 390);
    }

    const manager = await browser.newPage();
    await login(manager, "manager");
    await manager.waitForURL(ui + "/manager");
    const denied = await manager.evaluate(async origin => {
      const token = sessionStorage.getItem("skillpool_access_token");
      const response = await fetch(origin + "/hr/personnel", { headers: { Authorization: `Bearer ${token}` } });
      return response.status;
    }, api);
    assert.equal(denied, 403);
    await manager.goto(ui + "/hr?section=personnel");
    await manager.waitForURL(ui + "/manager");
  } finally {
    await browser.close();
  }
});
