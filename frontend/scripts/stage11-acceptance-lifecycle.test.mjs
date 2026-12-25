import assert from "node:assert/strict";
import { readFile, writeFile } from "node:fs/promises";
import { test } from "node:test";
import { chromium } from "playwright";

test("migration 033 intake progresses from handoff to episode-bound rehire access", async () => {
  const ui = process.env.SKILLPOOL_ACCEPTANCE_UI;
  const api = process.env.SKILLPOOL_ACCEPTANCE_API;
  const password = process.env.STAGE11_REPORTING_PASSWORD;
  const clock = process.env.STAGE11_REPORTING_LIFECYCLE_CLOCK;
  assert.equal(ui, "http://127.0.0.1:55175");
  assert.equal(api, "http://127.0.0.1:55185");
  assert.ok(password && clock, "Run with the disposable reporting browser fixture.");
  const today = (await readFile(clock, "utf8")).trim();
  function dayAfter(days) {
    const value = new Date(today + "T00:00:00Z");
    value.setUTCDate(value.getUTCDate() + days);
    return value.toISOString().slice(0, 10);
  }
  const start = dayAfter(-1);
  const end = today;
  const name = "Fictional Acceptance Hire";
  const email = "acceptance-hire@example.com";
  const browser = await chromium.launch({ channel: "chrome" });
  async function signIn(page, workEmail, target, code) {
    await page.goto(ui + "/login");
    await page.getByLabel("Work Email").fill(workEmail);
    await page.getByLabel("Password", { exact: true }).fill(password);
    const result = page.waitForResponse(response => response.url() === api + "/auth/login" &&
      response.request().method() === "POST");
    await page.getByRole("button", { name: "Sign In", exact: true }).click();
    const response = await result;
    if (code) {
      assert.equal(response.status(), 403);
      assert.equal((await response.json()).detail.code, code);
    } else {
      assert.equal(response.status(), 200);
      await page.waitForURL(ui + target);
    }
  }
  async function capture(page, key) {
    for (const [theme, width] of [["light", 1440], ["dark", 390]]) {
      await page.setViewportSize({ width, height: 950 });
      await page.getByLabel("Color theme").selectOption(theme);
      assert.equal(await page.evaluate(() => document.documentElement.dataset.theme), theme);
      assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
      await page.screenshot({ path: `screenshots/hr39/${key}-${theme}.png`, fullPage: true });
    }
  }
  try {
    // The rehire arrives on PostgreSQL's real Manila date so its database
    // authorization trigger and the browser fixture agree about the episode.
    await writeFile(clock, dayAfter(-2), "utf8");
    const hr = await browser.newPage();
    const admin = await browser.newPage();
    const employee = await browser.newPage();
    await signIn(hr, "reporting-hr@example.com", "/hr");
    await hr.goto(ui + "/hr?section=new");
    await hr.getByLabel("Full name").fill(name);
    await hr.getByRole("combobox", { name: /^Department/ }).selectOption({ label: "Reporting scoped" });
    await hr.getByRole("button", { name: "Create record", exact: true }).click();
    await hr.getByRole("heading", { name, exact: true }).waitFor();
    const profile = hr.url();
    await hr.getByRole("button", { name: "Official identity", exact: true }).click();
    await hr.getByText("Record legal name", { exact: true }).click();
    await hr.getByLabel("Full legal name").fill(name);
    hr.once("dialog", dialog => dialog.accept());
    await hr.getByRole("button", { name: "Save official identity" }).click();
    await hr.getByText(/Current legal name:/).waitFor();
    await hr.getByRole("button", { name: "Onboarding", exact: true }).click();
    await hr.getByText(/Verify the current official legal identity in Official identity/).waitFor();
    assert.equal(await hr.getByRole("button", { name: "Submit account handoff" }).isEnabled(), false);
    await capture(hr, "onboarding-blocked");
    await hr.getByRole("button", { name: "Official identity", exact: true }).click();
    await hr.getByText("Verify legal identity", { exact: true }).click();
    await hr.getByLabel("Verification outcome").selectOption("verified");
    hr.once("dialog", dialog => dialog.accept());
    await hr.getByRole("button", { name: "Record official verification" }).click();
    await hr.getByText("Official verification: Verified", { exact: true }).waitFor();
    await hr.getByRole("button", { name: "Onboarding", exact: true }).click();
    await hr.getByText("Verify work identity", { exact: true }).click();
    await hr.getByLabel("Verified work email").fill(email);
    await hr.getByRole("checkbox", { name: /I verified/ }).check();
    await hr.getByRole("button", { name: "Record verification" }).click();
    await hr.getByText("Verified", { exact: true }).waitFor();
    await hr.getByRole("button", { name: "Submit account handoff" }).click();
    await hr.getByRole("button", { name: "Send for review" }).click();
    await hr.getByText(/Administrator review is pending/).waitFor();

    await signIn(admin, "reporting-admin@example.com", "/administration");
    await admin.getByRole("tab", { name: "Account handoffs" }).click();
    await admin.getByRole("button", { name: /Review Fictional Acceptance Hire/ }).click();
    await admin.getByText("No account uses the verified work email.").waitFor();
    admin.once("dialog", dialog => dialog.accept());
    await admin.getByRole("button", { name: "Provision Employee account" }).click();
    const activation = await admin.getByLabel("Activation code").inputValue();
    assert.match(activation, /^sp_[A-Za-z0-9_-]{43}$/);
    await admin.getByRole("button", { name: "Hide activation code" }).click();
    await admin.getByLabel("Handoff view").selectOption("history");
    await admin.getByText(/Fictional Acceptance Hire.*linked/).waitFor();
    // Capture completed handoffs after hiding the activation code.
    await capture(admin, "administrator-handoff");
    await employee.goto(ui + "/activate");
    await employee.getByLabel("Activation code").fill(activation);
    await employee.getByLabel("New password").fill(password);
    await employee.getByLabel("Confirm password").fill(password);
    await employee.getByRole("button", { name: "Set password" }).click();
    await employee.getByText(/Password set\./).waitFor();
    await signIn(employee, email, null, "EMPLOYMENT_INELIGIBLE");

    async function placement(action, date, classification) {
      await hr.getByRole("button", { name: action, exact: true }).first().click();
      await hr.getByLabel("Effective date").fill(date);
      await hr.getByLabel("Employment department").selectOption({ label: "Reporting scoped" });
      await hr.getByLabel("Employment job title").selectOption({ label: "Reporting fixture title" });
      if (classification) await hr.locator('select[name="classification"]').selectOption(classification);
      hr.once("dialog", dialog => dialog.accept());
      await hr.getByRole("button", { name: action, exact: true }).last().click();
      await hr.getByText("Employment change saved.", { exact: true }).waitFor();
    }
    await hr.goto(profile);
    await hr.getByRole("link", { name: "Manage employment" }).click();
    await placement("Start employment", start, "REGULAR");
    const employment = hr.url();
    await hr.goto(profile);
    await hr.getByRole("button", { name: "Onboarding", exact: true }).click();
    await hr.getByText("Scheduled for " + start, { exact: true }).waitFor();
    await capture(hr, "onboarding-scheduled");
    await signIn(employee, email, null, "EMPLOYMENT_INELIGIBLE");
    await writeFile(clock, start, "utf8");
    await signIn(employee, email, "/dashboard");
    const originalToken = await employee.evaluate(() => sessionStorage.getItem("skillpool_access_token"));
    assert.ok(originalToken);

    await hr.goto(employment);
    await hr.getByRole("button", { name: "End employment", exact: true }).first().click();
    await hr.getByLabel("First day no longer employed").fill(end);
    await hr.getByLabel("Separation category").selectOption("resignation");
    await hr.getByRole("textbox", { name: "Justification", exact: true }).fill("Fictional acceptance separation.");
    hr.once("dialog", dialog => dialog.accept());
    await hr.getByRole("button", { name: "End employment", exact: true }).last().click();
    await hr.getByText("Separation scheduled", { exact: true }).waitFor();
    await writeFile(clock, end, "utf8");
    await hr.reload();
    await hr.getByText("Separated", { exact: true }).first().waitFor();
    const existingSession = await employee.request.get(api + "/auth/me", {
      headers: { Authorization: "Bearer " + originalToken },
    });
    assert.equal(existingSession.status(), 403);
    await placement("Rehire", end, "REGULAR");
    await signIn(await browser.newPage(), email, null, "REACTIVATION_REQUIRED");
    await admin.getByRole("tab", { name: "Accounts", exact: true }).click();
    await admin.getByLabel("Search accounts").fill(email);
    await admin.getByRole("button", { name: "Search", exact: true }).click();
    await admin.getByRole("row").filter({ hasText: email }).getByRole("button", { name: "Review employment access" }).click();
    await admin.getByLabel("Authorization reason").fill("Independently verified rehire episode.");
    admin.once("dialog", dialog => dialog.accept());
    await admin.getByRole("button", { name: "Authorize episode reactivation" }).click();
    await admin.getByText("Application access: Eligible").waitFor();
    await signIn(await browser.newPage(), email, "/dashboard");
    assert.equal((await employee.request.get(api + "/auth/me", {
      headers: { Authorization: "Bearer " + originalToken },
    })).status(), 403);
  } finally {
    await writeFile(clock, today, "utf8");
    await browser.close();
  }
});
