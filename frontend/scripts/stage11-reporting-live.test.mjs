import assert from "node:assert/strict";
import { test } from "node:test";
import { chromium } from "playwright";

test("scoped HR assigns prospective managers and a manager cannot read reporting history", async () => {
  const ui = process.env.SKILLPOOL_ACCEPTANCE_UI;
  const api = process.env.SKILLPOOL_ACCEPTANCE_API;
  const password = process.env.STAGE11_REPORTING_PASSWORD;
  assert.equal(ui, "http://127.0.0.1:55175");
  assert.equal(api, "http://127.0.0.1:55185");
  assert.ok(password, "Use the disposable reporting browser fixture.");
  const channel = process.env.SCREENSHOT_BROWSER_CHANNEL ?? "chrome";
  const browser = await chromium.launch(channel === "chromium" ? {} : { channel });
  async function captureReporting(view, name) {
    if (process.env.STAGE11_REPORTING_SCREENSHOTS !== "1") return;
    for (const [theme, width] of [["light", 1440], ["dark", 390]]) {
      await view.setViewportSize({width, height: width === 390 ? 844 : 960});
      await view.evaluate(value => localStorage.setItem("skillpool-theme", value), theme);
      await view.reload({waitUntil: "networkidle"});
      assert.equal(await view.evaluate(() => document.documentElement.dataset.theme), theme);
      assert.ok(await view.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
      await view.screenshot({path: `screenshots/hr37/fixture-${name}-${theme}.png`, fullPage: true});
    }
  }
  async function login(page, role, destination) {
    await page.goto(ui + "/login");
    await page.getByLabel("Work Email").fill(`reporting-${role}@example.com`);
    await page.getByLabel("Password", { exact: true }).fill(password);
    await page.getByRole("button", { name: "Sign In", exact: true }).click();
    await page.waitForURL(ui + destination);
  }
  try {
    const page = await browser.newPage();
    await login(page, "hr", "/hr");
    if (process.env.STAGE11_PLACEMENT_ACCEPTANCE === "1") {
      await page.getByRole("link", { name: "Personnel", exact: true }).click();
      await page.getByRole("link", { name: "Placement Subject", exact: true }).click();
      await page.getByRole("link", { name: "Manage employment" }).click();
      await page.getByRole("button", { name: "Repair missing initial placement" }).click();
      assert.equal(await page.getByLabel("Corrected placement date").isEditable(), false);
      await page.getByLabel("Placement department").selectOption({ label: "Reporting scoped" });
      await page.getByLabel("Placement job title").selectOption({ label: "Reporting fixture title" });
      await page.getByLabel("Correction reason").fill("Verified fictional original appointment");
      page.once("dialog", dialog => dialog.accept());
      await page.getByRole("button", { name: "Save historical correction" }).click();
      await page.getByText("Historical correction saved.", { exact: true }).waitFor();
      await page.goto(ui + "/hr");
    }
    await page.getByRole("link", { name: "Personnel", exact: true }).click();
    await page.getByRole("link", { name: "Reporting Subject", exact: true }).click();
    await page.getByRole("link", { name: "Manage employment" }).click();
    if (process.env.STAGE11_CLASSIFICATION_ACCEPTANCE === "1") {
      await page.getByText("Change employment classification", {exact:true}).click();
      await page.getByLabel("New classification").selectOption("CONTRACTUAL");
      const effective = page.getByLabel("Classification effective date");
      await effective.fill(await effective.getAttribute("min"));
      await page.getByLabel("Classification change reason").fill("Fictional reviewed terms");
      page.once("dialog", dialog => dialog.accept());
      await page.getByRole("button", { name: "Submit classification change" }).click();
      await page.getByText("Waiting for a different scoped HR reviewer.").waitFor();
      assert.equal(await page.getByRole("button", { name: "Approve classification change" }).count(), 0);
      const reviewer = await browser.newPage();
      await login(reviewer, "review", "/hr");
      await reviewer.getByRole("link", { name: "Requests & Approvals", exact:true }).first().click();
      await reviewer.getByRole("link", { name:"Classification", exact:true }).click();
      await reviewer.getByLabel("Responsibility").selectOption("review");
      await reviewer.getByRole("link", {name:"Reporting Subject",exact:true}).click();
      reviewer.once("dialog", dialog => dialog.accept());
      await reviewer.getByRole("button", { name: "Review classification change" }).click();
      await reviewer.getByRole("button", { name: "Approve classification change" }).click();
      await reviewer.getByText("Classification change approved.").waitFor();
      await page.reload();
      const current = page.getByRole("region", { name: "Employment classifications" })
        .getByRole("listitem").filter({ hasText: "Current" });
      assert.match(await current.innerText(), /\bContractual\b/);
    }
    const panel = page.locator("section.hr-panel").filter({ has: page.getByRole("heading", { name: "Reporting hierarchy" }) });
    const managerChoice = panel.getByRole("combobox", { name: /^Reporting manager/ });
    await panel.getByText("Change reporting manager", {exact:true}).click();
    await managerChoice.selectOption({ label: "Reporting Manager A" });
    assert.equal(await panel.getByRole("option", { name: "Restricted Manager" }).count(), 0);
    await panel.getByLabel("Reporting justification").fill("Verified initial fictional reporting assignment.");
    const response = page.waitForResponse(r => r.request().method() === "POST" && r.url().endsWith("/reporting"));
    page.once("dialog", dialog => dialog.accept());
    await panel.getByRole("button", { name: "Save reporting assignment" }).click();
    const recorded = await response;
    assert.equal(recorded.status(), 201);
    await page.getByText("Reporting assignment saved.", { exact: true }).waitFor();
    await panel.getByText("Verified initial fictional reporting assignment.", { exact: true }).waitFor();
    await panel.getByText("Change reporting manager", {exact:true}).click();
    await managerChoice.selectOption({ label: "Reporting Manager B" });
    await panel.getByLabel("Reporting justification").fill("Verified future fictional reporting assignment.");
    page.once("dialog", dialog => dialog.accept());
    await panel.getByRole("button", { name: "Save reporting assignment" }).click();
    await panel.getByText("Verified future fictional reporting assignment.", { exact: true }).waitFor();
    await page.reload();
    await panel.getByText("Verified initial fictional reporting assignment.", { exact: true }).waitFor();
    await panel.getByText("Verified future fictional reporting assignment.", { exact: true }).waitFor();
    assert.match(await panel.getByText("Current reporting manager:", { exact: false }).textContent(), /Reporting Manager A/);
    const manager = await browser.newPage();
    await login(manager, "a", "/manager");
    const denied = await manager.evaluate(async path => {
      const token = sessionStorage.getItem("skillpool_access_token");
      return (await fetch(path, { headers: { Authorization: `Bearer ${token}` } })).status;
    }, recorded.url());
    assert.equal(denied, 403);
    if (process.env.STAGE11_PLACEMENT_ACCEPTANCE === "1") {
      const matches = await manager.evaluate(async url => {
        const token = sessionStorage.getItem("skillpool_access_token");
        return (await fetch(url, { headers: { Authorization: `Bearer ${token}` } })).json();
      }, api + "/manager/employees?q=Placement");
      assert.equal(matches[0].job_title, "Reporting fixture title");
    }
    if (process.env.STAGE11_ACCESS_ACCEPTANCE === "1") {
      const blocked = await page.request.post(api + "/auth/login", {
        data: { email: "reporting-c@example.com", password },
      });
      assert.equal(blocked.status(), 403);
      assert.equal((await blocked.json()).detail.code, "REACTIVATION_REQUIRED");
      const admin = await browser.newPage();
      await login(admin, "admin", "/administration");
      const search = admin.getByLabel("Search accounts");
      await search.fill("reporting-c@example.com");
      await search.press("Enter");
      await admin.getByRole("row").filter({ hasText: "reporting-c@example.com" })
        .getByRole("button", { name: "Review employment access" }).click();
      await admin.getByText("Application access: Reactivation required").waitFor();
      await admin.getByLabel("Authorization reason").fill("Verified current fictional rehire");
      admin.once("dialog", dialog => dialog.accept());
      await admin.getByRole("button", { name: "Authorize episode reactivation" }).click();
      await admin.getByText("Application access: Eligible").waitFor();
      await admin.goto(ui + "/reporting-history");
      await admin.getByRole("heading", { name: "My reporting history" }).waitFor();
      assert.equal(await admin.getByRole("navigation", { name: "HR sections" }).count(), 0);
      await captureReporting(admin, "administrator");
      await login(await browser.newPage(), "c", "/manager");
    }
    if (process.env.STAGE11_CORRECTION_ACCEPTANCE === "1") {
      const employee = await browser.newPage();
      await login(employee, "subject", "/dashboard");
      await employee.getByRole("link", { name: "Reporting corrections", exact: true }).click();
      const original = employee.getByRole("article").filter({ hasText: "Reporting Manager A" });
      await original.getByText("Request a reporting correction").click();
      await original.getByLabel("Proposed manager work email").fill("reporting-b@example.com");
      const first = original.getByLabel("First affected day");
      const day = await first.getAttribute("min");
      await first.fill(day);
      await original.getByLabel("Last affected day").fill(day);
      await original.getByLabel("Reason for correction").fill("Private fictional history");
      await original.getByLabel(/Evidence reference/).fill("Fictional reference");
      employee.once("dialog", dialog => dialog.accept());
      await original.getByRole("button", { name: "Submit correction" }).click();
      await employee.getByRole("button", { name: "Withdraw request" }).waitFor();
      await captureReporting(employee, "employee");
      const recordId = new URL(page.url()).searchParams.get("id");
      assert.ok(recordId);
      await page.getByRole("link", { name: "Review historical reporting corrections" }).click();
      await page.getByRole("navigation", { name: "Personnel profile" }).waitFor();
      await page.getByText(/Private fictional history/).waitFor();
      await captureReporting(page, "profile");
      await page.goBack();
      await page.getByRole("link", { name: "Review historical reporting corrections" }).waitFor();
      await page.goForward();
      await page.getByText(/Private fictional history/).waitFor();
      await page.goto(ui + "/reporting-history?record_id=" + recordId);
      await page.getByRole("heading", { name: "Reporting Subject", exact: true }).waitFor();
      await page.getByText(/Private fictional history/).waitFor();
      assert.equal(new URL(page.url()).searchParams.get("view"), "reporting");
      await page.goto(ui + "/reporting-history");
      await page.getByRole("heading", { name: "Requests & Approvals" }).waitFor();
      await page.getByText(/Private fictional history/).waitFor();
      await captureReporting(page, "queue");
      await page.getByRole("button", { name: "Review reporting correction" }).click();
      await page.getByLabel("Decision note").fill("Independent review complete");
      page.once("dialog", dialog => dialog.accept());
      await page.getByRole("button", { name: "Approve correction" }).click();
      await page.getByRole("heading", { name: /Reporting Subject · approved/ }).waitFor();
      await manager.goto(ui + "/reporting-history?record_id=" + recordId);
      await manager.getByRole("navigation", { name: "Workspace", exact: true }).waitFor();
      assert.equal(await manager.getByRole("navigation", { name: "HR sections" }).count(), 0);
      await manager.getByRole("heading", { name: /Reporting Subject · approved/ }).waitFor();
      await captureReporting(manager, "manager");
      assert.doesNotMatch(await manager.locator("main").innerText(), /Private fictional history|Fictional reference|Independent review complete/);
    }
  } finally {
    await browser.close();
  }
});
