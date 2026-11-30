import assert from "node:assert/strict";
import { test } from "node:test";
import { chromium } from "playwright";

const ui = process.env.SKILLPOOL_ACCEPTANCE_UI;
const backend = process.env.SKILLPOOL_ACCEPTANCE_API;
const api = "http://127.0.0.1:8000";

test("administrator provisions, imports, and activates accounts through the live workspace", async () => {
  assert.match(ui ?? "", /^http:\/\/127\.0\.0\.1:\d+$/);
  assert.match(backend ?? "", /^http:\/\/127\.0\.0\.1:\d+$/);
  assert.notEqual(backend, api);
  const bootstrapPassword = process.env.SKILLPOOL_ACCEPTANCE_PASSWORD;
  assert.ok(bootstrapPassword, "Disposable bootstrap credentials are required.");
  const password = "Disposable activated user password!";
  const channel = process.env.SCREENSHOT_BROWSER_CHANNEL ?? "chrome";
  const browser = await chromium.launch(channel === "chromium" ? {} : { channel });

  async function page() {
    const context = await browser.newContext({ acceptDownloads: true });
    await context.route(api + "/**", async route => {
      try {
        const request = route.request();
        const response = await route.fetch({ url: backend + request.url().slice(api.length),
          headers: { ...request.headers(), origin: "http://127.0.0.1:5173" },
          maxRetries: request.method() === "GET" ? 1 : 0 });
        await route.fulfill({ response, headers: { ...response.headers(), "access-control-allow-origin": ui } });
      } catch {
        await route.abort().catch(() => {});
      }
    });
    const tab = await context.newPage();
    tab.setDefaultTimeout(15000);
    return tab;
  }

  async function login(tab, email, secret, dashboard) {
    await tab.goto(ui + "/login");
    await tab.getByLabel("Work Email").fill(email);
    await tab.getByLabel("Password", { exact: true }).fill(secret);
    await tab.getByRole("button", { name: "Sign In", exact: true }).click();
    await tab.waitForURL(ui + dashboard);
  }

  async function activate(token, email, dashboard) {
    const tab = await page();
    await tab.goto(ui + "/activate");
    await tab.getByLabel("Activation code").fill(token);
    await tab.getByLabel("New password").fill(password);
    await tab.getByLabel("Confirm password").fill(password);
    await tab.getByRole("button", { name: "Set password" }).click();
    await tab.getByRole("status").filter({ hasText: "Password set." }).waitFor();
    await login(tab, email, password, dashboard);
    await tab.goto(ui + "/administration");
    await tab.waitForURL(ui + dashboard);
    assert.equal(await tab.getByRole("heading", { name: "Account administration" }).count(), 0);
    await tab.context().close();
  }

  try {
    const admin = await page();
    await login(admin, "batch1-admin@example.com", bootstrapPassword, "/manager");
    await admin.getByRole("link", { name: "Administration" }).click();
    await admin.getByRole("heading", { name: "Account administration" }).waitFor();
    await admin.route(api + "/auth/me", async route => {
      if (route.request().method() !== "GET") return route.fallback();
      await route.fulfill({ status: 503, headers: { "access-control-allow-origin": ui }, json: { detail: "Fixture outage" } });
    });
    await admin.reload();
    await admin.getByRole("alert").filter({ hasText: "could not be verified" }).waitFor();
    assert.equal(await admin.getByRole("heading", { name: "Account administration" }).count(), 0);
    assert.equal(await admin.evaluate(() => Boolean(sessionStorage.getItem("skillpool_access_token"))), true);
    await admin.unroute(api + "/auth/me");
    await admin.getByRole("button", { name: "Retry", exact: true }).click();
    await admin.getByRole("heading", { name: "Account administration" }).waitFor();
    for (const theme of ["light", "dark"]) {
      await admin.getByLabel("Color theme").selectOption(theme);
      for (const width of [1200, 390]) {
        await admin.setViewportSize({ width, height: 850 });
        assert.equal(await admin.evaluate(() => document.documentElement.scrollWidth), width);
      }
    }
    for (const [role, destination] of [["employee", "/dashboard"], ["manager", "/manager"]]) {
      const email = role === "employee" ? "ren\u00e9e@example.com" : "batch1-manager@example.com";
      await admin.getByLabel("Full name").fill(`Browser ${role}`);
      await admin.getByLabel("Email", { exact: true }).fill(email);
      await admin.getByLabel("Role", { exact: true }).selectOption(role);
      await admin.getByRole("button", { name: "Create account" }).click();
      const code = admin.getByLabel(`Activation code for ${email}`);
      await code.waitFor();
      await activate(await code.inputValue(), email, destination);
    }
    const storageBlocked = await page();
    await storageBlocked.addInitScript(() => {
      Object.defineProperty(window, "sessionStorage", {
        get() { throw new DOMException("Browser session storage is blocked", "SecurityError"); },
      });
    });
    await storageBlocked.goto(ui + "/manager");
    await storageBlocked.waitForURL(ui + "/login");
    const projects = storageBlocked.waitForResponse(response =>
      response.url() === api + "/manager/projects" && response.request().method() === "GET");
    await login(storageBlocked, "batch1-manager@example.com", password, "/manager");
    assert.equal((await projects).status(), 200);
    await storageBlocked.reload();
    await storageBlocked.waitForURL(ui + "/login");
    await storageBlocked.context().close();
    await admin.getByLabel("Account file").setInputFiles({ name: "test.csv", mimeType: "text/csv",
      buffer: Buffer.from("full_name,email,role\nBulk browser employee,bulk@example.com,employee\nInvalid User,invalid@example.com,hr\n") });
    await admin.getByRole("button", { name: "Preview import" }).click();
    await admin.getByText("1 valid, 1 invalid, 0 conflicts.").waitFor();
    await admin.getByRole("button", { name: "Confirm import of 1 accounts" }).click();
    await admin.getByText("1 created, 1 skipped.").waitFor();
    for (const label of ["Download error report", "Download activation codes", "Generate synthetic CSV"]) {
      const download = admin.waitForEvent("download");
      await admin.getByRole("button", { name: label, exact: true }).click();
      assert.match((await download).suggestedFilename(), /\.csv$/);
    }
  } finally {
    await browser.close();
  }
});
