import assert from "node:assert/strict";
import { test } from "node:test";
import { chromium } from "playwright";

const origin = process.env.SKILLPOOL_ACCEPTANCE_UI;
const backend = process.env.SKILLPOOL_ACCEPTANCE_API;
const api = "http://127.0.0.1:8000";
const day = 86_400_000;
const iso = milliseconds => new Date(milliseconds).toISOString().slice(0, 10);

test("Stage 7 analytics on actual FastAPI and isolated PostgreSQL", async () => {
  const password = process.env.SKILLPOOL_ACCEPTANCE_PASSWORD;
  assert.ok(password, "Set the disposable fixture login password");
  assert.match(origin ?? "", /^http:\/\/127\.0\.0\.1:\d+$/);
  assert.match(backend ?? "", /^http:\/\/127\.0\.0\.1:\d+$/);
  assert.notEqual(backend, api, "The acceptance server must use an isolated port");
  const channel = process.env.SCREENSHOT_BROWSER_CHANNEL ?? "chrome";
  const browser = await chromium.launch(channel === "chromium" ? {} : { channel });
  try {
    const page = await browser.newPage({ viewport: { width: 1200, height: 900 }, colorScheme: "dark" });
    // Forward the application's fixed API origin to the isolated live server.
    // The API supplies the actual status and body, including login and authorization.
    await page.route(api + "/**", async route => {
      const request = route.request();
      const response = await route.fetch({
        url: backend + request.url().slice(api.length),
        headers: { ...request.headers(), origin: "http://127.0.0.1:5173" },
      });
      await route.fulfill({ response, headers: { ...response.headers(), "access-control-allow-origin": origin } });
    });
    page.setDefaultTimeout(12_000);
    await page.goto(origin);
    await page.getByLabel("Email").fill("analytics-owner@example.com");
    await page.getByLabel("Password", { exact: true }).fill(password);
    await page.getByRole("button", { name: "Sign In" }).click();
    await page.getByRole("button", { name: "Analytics", exact: true }).click();
    const panel = page.getByRole("region", { name: "Workforce Analytics", exact: true });
    const summary = panel.getByLabel("Report summary");
    const project = panel.getByRole("combobox", { name: "Project" });
    const url = "**/manager/workforce-analytics?*";

    async function summaryValue(label, value) {
      const item = summary.locator("div").filter({ has: page.getByText(label, { exact: true }) });
      await item.getByText(value, { exact: true }).waitFor();
    }

    await summaryValue("Authorized roster", "4");
    assert.equal(await project.inputValue(), "");
    assert.equal(await project.getByRole("option", { name: /Confidential/ }).count(), 0);
    await panel.getByText("1 of 4", { exact: true }).waitFor();
    await panel.getByText(/1 project plan has incomplete demand data/).waitFor();
    assert.equal(await panel.getByRole("button", { name: "30 days" }).getAttribute("aria-pressed"), "true");
    for (const length of [7, 90, 30]) {
      const [response] = await Promise.all([
        page.waitForResponse(result => result.url().includes("/manager/workforce-analytics?")),
        panel.getByRole("button", { name: `${length} days` }).click(),
      ]);
      assert.equal(response.status(), 200);
      const dates = new URL(response.url()).searchParams;
      assert.equal((Date.parse(dates.get("end")) - Date.parse(dates.get("start"))) / day + 1, length);
    }
    const parts = Object.fromEntries(new Intl.DateTimeFormat("en", { timeZone: "Asia/Manila",
      year: "numeric", month: "2-digit", day: "2-digit" }).formatToParts(new Date()).map(part => [part.type, part.value]));
    const today = Date.parse(`${parts.year}-${parts.month}-${parts.day}`);
    const weekday = (new Date(today).getUTCDay() + 6) % 7;
    const monday = today + (7 - weekday) * day;
    const historical = today - (7 + weekday) * day;
    await panel.getByRole("button", { name: "Custom" }).click();
    const start = panel.getByLabel("Start date");
    const end = panel.getByLabel("End date");
    const apply = panel.getByRole("button", { name: "Apply dates" });
    await start.fill(iso(monday));
    await end.fill(iso(monday - day));
    await panel.getByText("End date must be on or after start date.").waitFor();
    assert.equal(await apply.isDisabled(), true);
    await end.fill(iso(monday + 92 * day));
    await panel.getByText("Choose a range of 92 days or fewer.").waitFor();
    assert.equal(await apply.isDisabled(), true);
    await end.fill(iso(monday + 4 * day));
    await apply.click();
    const demand = panel.getByRole("table", { name: "Skill demand and roster supply" });
    await demand.getByRole("row", { name: "SQL 4 1 0" }).waitFor();
    await summaryValue("Average utilization", "62.5%");
    await summaryValue("Average verified free capacity", "Unavailable");
    await panel.getByRole("table", { name: "Recorded skills" }).getByRole("row", { name: "Python 2" }).waitFor();
    await panel.getByRole("table", { name: "Recorded skills" }).getByRole("row", { name: "SQL 2" }).waitFor();

    // Hold a genuine request to check that the previous scope disappears while loading.
    let resume;
    const delayed = new Promise(resolve => { resume = resolve; });
    await page.route(url, async route => { await delayed; await route.fallback(); }, { times: 1 });
    await project.selectOption("2");
    await panel.getByText("Loading workforce analytics", { exact: false }).waitFor();
    assert.equal(await summary.count(), 0);
    resume();
    await summaryValue("Authorized roster", "2");
    await summaryValue("Average utilization", "55%");
    await summaryValue("Average verified free capacity", "41%");
    const weekly = panel.getByRole("table", { name: "Weekly utilization and capacity" });
    await weekly.getByText("55%", { exact: true }).waitFor();
    await weekly.getByText("41%", { exact: true }).waitFor();
    await weekly.locator("meter").waitFor({ state: "visible" });
    await demand.getByRole("row", { name: "SQL 1 1 0" }).waitFor();
    await project.selectOption("1");
    await summaryValue("Authorized roster", "3");
    await summaryValue("Average utilization", "66.67%");
    await summaryValue("Average verified free capacity", "Unavailable");
    await demand.getByRole("row", { name: "Python 2 0 0" }).waitFor();
    await project.selectOption("3");
    await panel.getByText(/Saved project plans can still show demand/).waitFor();
    await demand.getByRole("row", { name: "SQL 3 Unavailable Unavailable" }).waitFor();
    await project.selectOption("");
    await summaryValue("Authorized roster", "4");

    await project.selectOption("1");
    await start.fill(iso(historical));
    await end.fill(iso(historical + 4 * day));
    await apply.click();
    await summaryValue("Average utilization", "32%");
    await summaryValue("Average verified free capacity", "Unavailable");
    await panel.getByText("Historical staffing plans are unavailable.").waitFor();
    await start.fill(iso(monday + 5 * day));
    await end.fill(iso(monday + 6 * day));
    await apply.click();
    await panel.getByText("No applicable working days in this window.").waitFor();
    await summaryValue("Average utilization", "Unavailable");

    await page.route(url, route => route.abort("failed"), { times: 1 });
    await panel.getByRole("button", { name: "7 days" }).click();
    await panel.getByRole("alert").getByRole("button", { name: "Retry" }).click();
    await summaryValue("Authorized roster", "3");

    const privacy = await page.evaluate(async ({ api, start, end }) => {
      const headers = { Authorization: "Bearer " + sessionStorage.getItem("skillpool_access_token") };
      const params = new URLSearchParams({ start, end });
      const base = api + "/manager/workforce-analytics?" + params;
      const denied = await fetch(base + "&project_id=4", { headers });
      const scope = await fetch(base + "&project_id=1&employee_id=7&q=Private&cursor=999", { headers });
      return { denied: denied.status, code: scope.status, data: await scope.json() };
    }, { api, start: iso(monday), end: iso(monday + 4 * day) });
    assert.equal(privacy.denied, 404);
    assert.equal(privacy.code, 200);
    assert.equal(privacy.data.roster_count, 3);
    assert.deepEqual(privacy.data.certification, { within_recorded_dates: 1, uncertain: 1, no_records: 0 });
    assert.doesNotMatch(JSON.stringify(privacy.data), /Private Employee|Private Skill|Confidential|private leave|private-current|employee_id|project_id/);

    await panel.getByRole("button", { name: "Custom" }).click();
    for (const theme of ["dark", "light"]) {
      await page.getByLabel("Color theme").selectOption(theme);
      for (const width of [1200, 768, 390]) {
        await page.setViewportSize({ width, height: 900 });
        await project.focus();
        assert.ok(await project.evaluate(node => node === document.activeElement));
        await page.keyboard.press("Tab");
        assert.ok(await panel.getByRole("button", { name: "7 days" }).evaluate(node => node === document.activeElement));
        assert.equal(await page.evaluate(() => document.documentElement.scrollWidth), width);
        const delta = (await end.boundingBox()).y - (await start.boundingBox()).y;
        assert.ok(width === 390 ? delta > 0 : Math.abs(delta) < 2);
        const cards = summary.locator("div");
        const cardDelta = (await cards.nth(1).boundingBox()).y - (await cards.first().boundingBox()).y;
        assert.ok(width === 390 ? cardDelta > 0 : Math.abs(cardDelta) < 2);
      }
    }
  } finally {
    await browser.close();
  }
});
