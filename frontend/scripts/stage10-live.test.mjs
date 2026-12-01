import assert from "node:assert/strict";
import { test } from "node:test";
import { chromium } from "playwright";

const origin = process.env.SKILLPOOL_ACCEPTANCE_UI;
const backend = process.env.SKILLPOOL_ACCEPTANCE_API;
const api = "http://127.0.0.1:8000";

test("employee, line manager, and area head complete performance reviews against live PostgreSQL", async () => {
  assert.match(origin ?? "", /^http:\/\/127\.0\.0\.1:\d+$/);
  assert.match(backend ?? "", /^http:\/\/127\.0\.0\.1:\d+$/);
  assert.notEqual(backend, api);
  const password = process.env.SKILLPOOL_ACCEPTANCE_PASSWORD;
  assert.ok(password, "A disposable fixture password is required");
  const channel = process.env.SCREENSHOT_BROWSER_CHANNEL ?? "chrome";
  const browser = await chromium.launch(channel === "chromium" ? {} : { channel });
  const year = Number(new Intl.DateTimeFormat("en", { year: "numeric", timeZone: "Asia/Manila" }).format(new Date())) - 1;

  async function performance(page, manager) {
    await page.getByRole(manager ? "button" : "link", { name: "Performance", exact: true }).click();
    await page.getByRole("button", { name: "Start draft" }).waitFor();
    return page.getByRole("region", { name: "Performance evaluations" });
  }

  async function login(account, manager) {
    const context = await browser.newContext({ viewport: { width: 1200, height: 900 } });
    await context.route(api + "/**", async route => {
      const request = route.request();
      try {
        const response = await route.fetch({
          url: backend + request.url().slice(api.length),
          headers: { ...request.headers(), origin: "http://127.0.0.1:5173" },
          maxRetries: request.method() === "GET" ? 1 : 0,
        });
        await route.fulfill({ response, headers: { ...response.headers(), "access-control-allow-origin": origin } });
      } catch {
        // A failed request still surfaces through the browser's UI assertions.
        // Avoid logging Playwright's raw error, which includes fixture credentials.
        await route.abort().catch(() => {});
      }
    });
    const page = await context.newPage();
    page.setDefaultTimeout(12_000);
    await page.goto(origin);
    await page.getByLabel("Email").fill(`analytics-${account}@example.com`);
    await page.getByLabel("Password", { exact: true }).fill(password);
    await page.getByRole("button", { name: "Sign In" }).click();
    if (account === "admin") {
      await page.waitForURL(origin + "/administration");
      await page.goto(origin + "/dashboard?section=performance");
    }
    return { page, panel: await performance(page, manager), manager };
  }

  async function reopen(session, name) {
    await session.page.reload();
    session.panel = await performance(session.page, session.manager);
    await session.panel.getByRole("button", { name }).click();
    return session.panel.locator(".performance-detail");
  }

  async function draft(session, track, post = false) {
    const { panel } = session;
    await panel.getByLabel("Evaluation track").selectOption(track);
    if (post) {
      await panel.getByLabel("Review type").selectOption("post");
      await panel.getByLabel("Project", { exact: true }).selectOption("9");
    } else {
      await panel.getByLabel("Review period").selectOption(`${year}-Q4`);
    }
    await panel.getByRole("button", { name: "Start draft" }).click();
    const detail = panel.locator(".performance-detail");
    await detail.getByRole("button", { name: "Submit assessment" }).waitFor();
    for (const rating of await detail.getByLabel("Self-rating").all()) await rating.selectOption("3");
    for (const evidence of await detail.getByLabel("Evidence, accomplishments, or N/A justification").all()) {
      await evidence.fill("Recorded contribution from the eligible period.");
    }
    await detail.getByLabel("Overall comments").fill("Evidence was considered across the entire eligible period.");
    await detail.getByRole("button", { name: "Submit assessment" }).click();
    await detail.getByText(/· Submitted$/).waitFor();
    return detail;
  }

  async function begin(detail) {
    await detail.getByRole("button", { name: "Begin review" }).click();
    await detail.getByRole("button", { name: "Submit reviewer ratings" }).waitFor();
  }

  async function submitReview(detail, adjust = false) {
    if (adjust) {
      await detail.getByLabel("Reviewer rating").first().selectOption("4");
      await detail.getByLabel("Adjustment justification").fill("A verified contribution exceeded the expected result.");
    }
    await detail.getByLabel("Overall comments").fill("Reviewed the supporting evidence.");
    const submitted = detail.page().waitForRequest(request =>
      request.method() === "POST" && /\/performance\/\d+\/actions$/.test(request.url()));
    const updated = detail.page().waitForResponse(response =>
      response.request().method() === "GET" && /\/performance\/\d+$/.test(response.url()));
    await detail.getByRole("button", { name: "Submit reviewer ratings" }).click();
    const submittedRatings = (await submitted).postDataJSON().review.ratings;
    const result = await (await updated).json();
    assert.equal(result.status, adjust ? "ADJUSTMENT_PENDING_RESPONSE" : "FINAL_REVIEW",
      JSON.stringify({ submittedRatings, original: Object.fromEntries(Object.entries(result.self_assessment.criteria).map(
        ([key, value]) => [key, value.rating])), review: result.review?.ratings }));
    await detail.getByText(adjust ? /· Adjustment pending response$/ : /· Final review$/).waitFor();
  }

  async function finalize(detail, expected) {
    await detail.getByLabel("Comments for the next action").fill("Final decision recorded after reviewing the evidence.");
    await detail.getByRole("button", { name: "Finalize and lock" }).click();
    await detail.getByText(expected, { exact: true }).waitFor();
  }

  try {
    const employee = await login("shared", false);
    const missingEmployment = await login("unknown", false);
    const manager = await login("owner", true);
    const line = await login("other", true);
    const area = await login("private", true);
    const admin = await login("admin", false);
    const adminPanel = admin.panel;
    assert.equal(await employee.panel.getByLabel("Review period").locator("option").evaluateAll(
      (items, key) => items.some(item => item.value === key), year + "-Q4"), false);
    await missingEmployment.panel.getByText(/employment record is missing a hire date/).waitFor();
    assert.equal(await missingEmployment.panel.getByRole("button", { name: "Start draft" }).isDisabled(), true);
    await adminPanel.getByText("Performance administration", { exact: true }).click();
    await adminPanel.getByLabel("Cycle year").fill(String(year));
    await adminPanel.getByLabel("Cycle quarter").selectOption("4");
    await adminPanel.getByLabel("Cycle change reason").fill("Authorized historical review window for acceptance.");
    await adminPanel.getByRole("button", { name: "Open cycle" }).click();
    await adminPanel.getByText("Review cycle opened.", { exact: true }).waitFor();
    await employee.page.reload();
    employee.panel = await performance(employee.page, employee.manager);
    await manager.page.reload();
    manager.panel = await performance(manager.page, manager.manager);
    const employeeDraft = await draft(employee, "employee");
    await employeeDraft.getByText("Reporting manager · Analytics Owner", { exact: true }).waitFor();
    let detail = await reopen(manager, /Shared Employee.*Submitted/);
    await begin(detail);
    await detail.getByLabel("Discussion type").selectOption({ label: "No one-on-one meeting required" });
    await detail.getByLabel("Waiver reason").fill("Employee and reviewer covered the evidence in writing.");
    await detail.getByRole("button", { name: "Record discussion" }).click();
    await detail.getByText("No one-on-one meeting required · Employee and reviewer covered the evidence in writing.", { exact: true }).waitFor();
    await submitReview(detail, true);
    detail = await reopen(employee, /Shared Employee.*Adjustment pending response/);
    await detail.getByText("No one-on-one meeting required · Employee and reviewer covered the evidence in writing.", { exact: true }).waitFor();
    await detail.getByText("Review history", { exact: true }).click();
    await detail.getByText(/^One-on-one waived · .*Employee and reviewer covered the evidence in writing\.$/).waitFor();
    await detail.getByLabel("Comments for the next action").fill("I acknowledge the adjustment and reviewed the evidence.");
    await detail.getByRole("button", { name: "Respond to adjustments" }).click();
    await detail.getByText(/· Final review$/).waitFor();
    detail = await reopen(manager, /Shared Employee.*Final review/);
    await finalize(detail, "Final score 3.25 / 5");
    detail = await reopen(employee, /Shared Employee.*Finalized locked/);
    await detail.getByText("Final score 3.25 / 5", { exact: true }).waitFor();
    assert.equal(await detail.getByRole("button", { name: "Save draft" }).count(), 0);

    const managerDraft = await draft(manager, "manager");
    await managerDraft.getByText("Line manager · Other Manager", { exact: true }).waitFor();
    detail = await reopen(line, /Analytics Owner.*Submitted/);
    await begin(detail);
    await submitReview(detail);
    await finalize(detail, "Final score 3 / 5");
    detail = await reopen(manager, /Analytics Owner.*Finalized locked/);
    await detail.getByText("Final score 3 / 5", { exact: true }).waitFor();

    await adminPanel.getByLabel("Cycle type").selectOption("project");
    await adminPanel.getByLabel("Cycle project ID").fill("9");
    await adminPanel.getByLabel("Cycle change reason").fill("Recorded project completion window.");
    await adminPanel.getByRole("button", { name: "Open cycle" }).click();
    await adminPanel.getByText("Review cycle opened.", { exact: true }).waitFor();
    await manager.page.reload();
    manager.panel = await performance(manager.page, manager.manager);
    const projectDraft = await draft(manager, "project", true);
    await projectDraft.getByText("Area Head of Delivery · Private Employee", { exact: true }).waitFor();
    detail = await reopen(area, /PPR review project.*Submitted/);
    await begin(detail);
    await detail.getByLabel("Completed", { exact: true }).check();
    await detail.getByLabel("Discussion notes").fill("Consulted the relevant Line Manager.");
    await detail.getByRole("button", { name: "Record discussion" }).click();
    await detail.getByText(/^Discussion · Consultation · Completed · Consulted the relevant Line Manager/).waitFor();
    await submitReview(detail);
    await finalize(detail, "Final score 3 / 5");
    await reopen(manager, /PPR review project.*Finalized locked/);

    await adminPanel.getByLabel("Cycle type").selectOption("recurring");
    await adminPanel.getByLabel("Cycle change reason").fill("The authorized catch-up window has ended.");
    await adminPanel.getByRole("button", { name: "Close cycle" }).click();
    await adminPanel.getByText("Review cycle closed.", { exact: true }).waitFor();
    await reopen(employee, /Shared Employee.*Finalized locked/);
    assert.equal(await employee.panel.getByRole("button", { name: "Start draft" }).isDisabled(), true);

    for (const theme of ["light", "dark"]) {
      await manager.page.getByLabel("Color theme").selectOption(theme);
      for (const width of [1200, 768, 390]) {
        await manager.page.setViewportSize({ width, height: 900 });
        assert.equal(await manager.page.evaluate(() => document.documentElement.scrollWidth), width);
      }
    }
  } finally {
    await browser.close();
  }
});
