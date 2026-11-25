import assert from "node:assert/strict";
import { test } from "node:test";
import { chromium } from "playwright";
import { employee, project, catalog } from "./screenshots/fixtures.mjs";

test("Timeline scrolls with sticky labels and uses the narrow-screen assignment list", async () => {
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
  } finally {
    await browser.close();
  }
});
