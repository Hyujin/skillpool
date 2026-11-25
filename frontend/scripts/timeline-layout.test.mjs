import assert from "node:assert/strict";
import { test } from "node:test";
import { chromium } from "playwright";
import { employee, project, catalog } from "./screenshots/fixtures.mjs";

test("Planning views keep sticky labels and stay within a narrow viewport", async () => {
  const channel = process.env.SCREENSHOT_BROWSER_CHANNEL ?? "chrome";
  const browser = await chromium.launch(channel === "chromium" ? {} : { channel });
  try {
    const context = await browser.newContext({ viewport: { width: 1200, height: 900 }, colorScheme: "dark" });
    const origin = "http://skillpool.test";
    await context.route(origin + "/**", route => {
      const path = new URL(route.request().url()).pathname;
      return route.fulfill({ path: path.startsWith("/assets/") ? "./dist" + path : "./dist/index.html" });
    });
    await context.route("http://127.0.0.1:8000/**", route => {
      const url = new URL(route.request().url());
      if (url.pathname === "/auth/me") return route.fulfill({ json: employee });
      if (url.pathname === "/manager/projects") return route.fulfill({ json: [project] });
      if (url.pathname === "/skills") return route.fulfill({ json: catalog });
      if (url.pathname === "/manager/workforce-analytics") {
        const start = url.searchParams.get("start");
        const end = url.searchParams.get("end");
        return route.fulfill({ json: {
          start, end, timezone: "Asia/Manila", roster_count: 2, without_recorded_skills: 0,
          skills: [{ skill: "Python", employees: 2 }], certification: { within_recorded_dates: 1, uncertain: 0, no_records: 1 },
          summary: { working_days: 40, average_committed: 40, average_remaining: 60 },
          capacity: [{ start, end, working_days: 40, unknown_days: 0, average_committed: 40,
            average_remaining: 60, minimum_remaining: 60 }],
          demand_available: true, supply_available: true, incomplete_plans: 0,
          demand: [{ skill: "Python", planned_positions: 2, available_holders: 1, unverified_holders: 0 }],
        } });
      }
      if (url.pathname === "/manager/workforce-calendar") {
        const buckets = Array.from({ length: 5 }, (_, index) => ({
          start: `2026-12-${String(1 + index * 6).padStart(2, "0")}`,
          end: `2026-12-${String(6 + index * 6).padStart(2, "0")}`,
          working_days: 5, average_committed: 40, average_remaining: 60, minimum_remaining: 60,
        }));
        return route.fulfill({ json: {
          employees: [{ employee_id: 2, employee_name: "Fixture Engineer", buckets }],
          page_buckets: buckets, next_cursor: null,
        } });
      }
      if (url.pathname.endsWith("/staffing-calendar")) {
        const start = url.searchParams.get("start");
        const end = url.searchParams.get("end");
        return route.fulfill({ json: {
          project_id: project.id, project_start: project.start_date, project_end: project.end_date,
          start, end, timezone: "Asia/Manila", as_of: "2026-11-25T02:00:00Z", assignments: [{
            assignment_id: 1, employee_name: "Fixture Engineer", role: "Engineer", allocation_percent: 40,
            status: "ACTIVE", scheduled_start: start, scheduled_end: end, effective_end: null,
            visible_start: start, visible_end: end, interval_note: null,
          }],
        } });
      }
      return route.fulfill({ status: 404, json: { detail: "Unexpected test request" } });
    });
    await context.addInitScript(() => sessionStorage.setItem("skillpool_access_token", "calendar-fixture-only"));
    const page = await context.newPage();
    page.setDefaultTimeout(7000);
    await page.goto(origin + "/manager");
    await page.getByRole("button", { name: "Open workspace" }).click();
    await page.getByRole("tab", { name: "Timeline" }).click();
    const graph = page.getByRole("region", { name: "Scrollable assignment timeline" });
    await graph.waitFor();
    const label = graph.locator(".project-timeline-person").first();
    const before = (await label.boundingBox()).x;
    const scroll = await graph.evaluate(element => {
      element.scrollLeft = 250;
      return element.scrollLeft;
    });
    assert.ok(scroll > 0);
    assert.ok(Math.abs(before - (await label.boundingBox()).x) < 2);

    await page.setViewportSize({ width: 390, height: 844 });
    assert.equal(await graph.isVisible(), false);
    await page.getByRole("list", { name: "Assignment date details" }).getByText("Fixture Engineer").waitFor();
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth), 390);
    await page.getByRole("button", { name: "Workforce Capacity" }).click();
    const grid = page.getByRole("region", { name: "Scrollable workforce capacity grid" });
    const employeeLabel = grid.getByRole("button", { name: "Fixture Engineer" });
    await employeeLabel.waitFor();
    await grid.focus();
    const labelPosition = (await employeeLabel.boundingBox()).x;
    assert.ok(await grid.evaluate(element => {
      element.scrollLeft = 200;
      return element.scrollLeft;
    }) > 0);
    assert.ok(Math.abs(labelPosition - (await employeeLabel.boundingBox()).x) < 2);
    assert.equal(await page.evaluate(() => document.activeElement?.getAttribute("aria-label")), "Scrollable workforce capacity grid");
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth), 390);
    await page.getByRole("button", { name: "Analytics" }).click();
    const analyticsTable = page.getByRole("table", { name: "Weekly utilization and capacity" });
    await analyticsTable.getByText("40%", { exact: true }).waitFor();
    const analyticsScroll = page.getByRole("region", { name: "Weekly utilization and capacity" });
    await analyticsScroll.focus();
    assert.equal(await analyticsScroll.evaluate(node => document.activeElement === node), true);
    assert.ok(await analyticsScroll.evaluate(node => node.scrollWidth > node.clientWidth));
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth), 390);
    const scope = page.getByRole("combobox", { name: "Project" });
    await scope.focus();
    assert.equal(await scope.evaluate(node => document.activeElement === node), true);
    await scope.selectOption(String(project.id));
    await page.getByText(/Supply is limited to the selected project/).waitFor();
    await page.getByRole("button", { name: "Custom" }).click();
    const startDate = page.getByLabel("Start date");
    const endDate = page.getByLabel("End date");
    assert.ok((await endDate.boundingBox()).y > (await startDate.boundingBox()).y);
    for (const width of [768, 1200]) {
      await page.setViewportSize({ width, height: 900 });
      assert.ok(Math.abs((await endDate.boundingBox()).y - (await startDate.boundingBox()).y) < 2);
      assert.equal(await page.evaluate(() => document.documentElement.scrollWidth), width);
    }
    await page.getByLabel("Color theme").selectOption("light");
    assert.equal(await analyticsTable.isVisible(), true);
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth), 1200);
  } finally {
    await browser.close();
  }
});
