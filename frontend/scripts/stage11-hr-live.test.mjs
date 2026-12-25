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
    await page.getByRole("heading", { name: "Personnel preview" }).waitFor();
    await page.getByText("Browser Department", { exact: true }).first().waitFor();
    await page.getByRole("link", { name: "Personnel", exact: true }).click();
    if (process.env.STAGE11_STABILIZATION_FIXTURES === "1") {
      await page.getByRole("button", { name: "Next", exact: true }).click();
      await page.getByRole("link", { name: "Paging Fixture 21", exact: true }).waitFor();
      await page.getByLabel("Search personnel").fill("Foreign Browser Record");
      await page.getByRole("button", { name: "Search", exact: true }).click();
      await page.getByText(/no personnel records found in your scope for these filters/i).waitFor();
      await page.getByRole("link", { name: "Organization", exact: true }).click();
      await page.getByRole("combobox", { name: /^Department/ }).selectOption({ label: "Browser Department" });
      await page.getByText("No units recorded.").waitFor();
      const unit = `Verification Unit ${Date.now()}`;
      await page.getByText("Create organizational unit", {exact:true}).click();
      await page.getByLabel("New unit name").fill(unit);
      await page.getByRole("button", { name: "Create unit" }).click();
      await page.getByText("Unit created.", { exact: true }).waitFor();
      await page.locator("li").filter({ hasText: unit }).getByText("Edit unit", { exact: true }).click();
      await page.getByRole("checkbox", { name: "Active", exact: true }).uncheck();
      page.once("dialog", dialog => dialog.accept());
      await page.getByRole("button", { name: "Save unit", exact: true }).click();
      await page.getByText("Inactive", { exact: true }).waitFor();
      await page.getByRole("link", { name: "Personnel", exact: true }).click();
    }
    await page.getByRole("link", { name: "Create pre-employment record" }).click();
    const prospectName = page.getByLabel("Full name");
    assert.ok((await prospectName.boundingBox()).height >= 40);
    await prospectName.fill("Fictional browser intake");
    assert.equal(await page.getByRole("textbox", { name: "Intake reference" }).count(), 0);
    await page.getByLabel("Department").selectOption({ label: "Browser Department" });
    const creation = page.waitForResponse(response => response.url() === api + "/hr/personnel"
      && response.request().method() === "POST");
    await page.getByRole("button", { name: "Create record", exact: true }).click();
    const response = await creation;
    assert.equal(response.status(), 201);
    const created = await response.json();
    assert.equal(created.has_account, false);
    assert.match(created.intake_reference, /^HR-\d{4}-\d{6,}$/);
    await page.getByText(created.intake_reference, { exact: true }).waitFor();
    await page.getByText("No account linked", { exact: true }).waitFor();
    await page.getByRole("link", { name: "Back to personnel directory" }).click();
    await page.getByLabel("Search personnel").fill("Fictional browser intake");
    await page.getByRole("button", { name: "Search", exact: true }).click();
    await page.getByRole("link", { name: "Fictional browser intake" }).last().click();
    await page.getByRole("heading", { name: "Fictional browser intake" }).waitFor();
    await page.getByRole("button", { name: "Onboarding", exact: true }).click();
    await page.getByRole("list", { name: "Onboarding progress" }).waitFor();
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
