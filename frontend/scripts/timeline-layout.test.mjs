import assert from "node:assert/strict";
import { join } from "node:path";
import { test } from "node:test";
import { chromium } from "playwright";
import { employee, project, catalog, skills, certifications, experience, recommendations } from "./screenshots/fixtures.mjs";

async function capture(page, name) {
  const directory = process.env.SKILLPOOL_THEME_CAPTURE_DIR;
  if (directory) await page.screenshot({ path: join(directory, `${name}.png`), fullPage: true });
}

async function checkAuthenticationFields(page, count) {
  const geometry = await page.locator(".login-card form").evaluate(form => {
    const rect = element => {
      const { top, bottom, left, right, width } = element.getBoundingClientRect();
      return { top, bottom, left, right, width };
    };
    const fields = Array.from(form.querySelectorAll("label"), label => {
      const text = Array.from(label.childNodes).find(node => node.nodeType === Node.TEXT_NODE && node.textContent.trim());
      const range = document.createRange();
      range.selectNodeContents(text);
      return { label: rect(range), input: rect(label.control) };
    });
    return { fields, form: rect(form), overflow: document.documentElement.scrollWidth > innerWidth };
  });
  assert.equal(geometry.fields.length, count);
  assert.equal(geometry.overflow, false);
  let previousBottom = geometry.form.top;
  for (const { label, input } of geometry.fields) {
    assert.ok(previousBottom <= label.top, "Fields must not overlap");
    assert.ok(label.bottom < input.top, "Each label must appear above its input");
    assert.ok(Math.abs(input.left - geometry.form.left) < 1 && Math.abs(input.right - geometry.form.right) < 1,
      "Inputs must share the full form width");
    previousBottom = input.bottom;
  }
}

test("Activation fields remain aligned and preserve validation and submission", async () => {
  const channel = process.env.SCREENSHOT_BROWSER_CHANNEL ?? "chrome";
  const browser = await chromium.launch(channel === "chromium" ? {} : { channel });
  try {
    const page = await browser.newPage({ viewport: { width: 1200, height: 900 } });
    const origin = "http://skillpool.test";
    const submissions = [];
    await page.route(origin + "/**", route => {
      const path = new URL(route.request().url()).pathname;
      return route.fulfill({ path: path.startsWith("/assets/") ? "./dist" + path : "./dist/index.html" });
    });
    await page.route("http://127.0.0.1:8000/auth/activate", route => {
      assert.equal(route.request().method(), "POST");
      const payload = route.request().postDataJSON();
      submissions.push(payload);
      return payload.token === "accepted-fixture" ? route.fulfill({ status: 204 })
        : route.fulfill({ status: 422, json: { detail: "Invalid activation code." } });
    });
    await page.goto(origin + "/activate");
    const card = page.getByRole("region", { name: "Activate account" });
    const theme = page.getByLabel("Color theme");
    for (const width of [1200, 390, 320]) {
      await page.setViewportSize({ width, height: 844 });
      for (const preference of ["light", "dark"]) {
        await theme.selectOption(preference);
        await checkAuthenticationFields(page, 3);
        const bounds = await card.boundingBox();
        assert.ok(Math.abs(bounds.x + bounds.width / 2 - width / 2) < 1);
        assert.equal(bounds.width, Math.min(width - 32, 490));
        await capture(page, `activate-${preference}-${width}`);
      }
    }
    await theme.focus();
    for (const name of ["Activation code", "New password", "Confirm password"]) {
      await page.keyboard.press("Tab");
      assert.ok(await page.getByLabel(name, { exact: true }).evaluate(node => node.matches(":focus-visible")));
    }
    const code = page.getByLabel("Activation code");
    const password = page.getByLabel("New password");
    const confirmation = page.getByLabel("Confirm password");
    const submit = page.getByRole("button", { name: "Set password" });
    assert.equal(await password.getAttribute("minlength"), "12");
    assert.equal(await password.getAttribute("maxlength"), "128");
    await code.fill("invalid-fixture");
    await password.fill("Fixture password 2026");
    await confirmation.fill("Different fixture password");
    await submit.click();
    await page.getByRole("alert").getByText("Passwords must match.").waitFor();
    assert.equal(submissions.length, 0);
    await confirmation.fill("Fixture password 2026");
    await submit.click();
    await page.getByRole("alert").getByText("Invalid activation code.").waitFor();
    await checkAuthenticationFields(page, 3);
    await code.fill("  accepted-fixture  ");
    await submit.click();
    await page.getByRole("status").getByText(/Password set/).waitFor();
    assert.deepEqual(submissions, [
      { token: "invalid-fixture", password: "Fixture password 2026" },
      { token: "accepted-fixture", password: "Fixture password 2026" },
    ]);
    assert.equal(await submit.count(), 0);
    await page.getByRole("link", { name: "Go to sign in" }).click();
    await page.waitForURL(origin + "/login");
    await checkAuthenticationFields(page, 2);
  } finally {
    await browser.close();
  }
});

test("Planning views keep sticky labels and stay within a narrow viewport", async () => {
  const channel = process.env.SCREENSHOT_BROWSER_CHANNEL ?? "chrome";
  const browser = await chromium.launch(channel === "chromium" ? {} : { channel });
  try {
    const context = await browser.newContext({ viewport: { width: 1200, height: 900 }, colorScheme: "dark" });
    const origin = "http://skillpool.test";
    await context.route(origin + "/**", route => {
      const path = decodeURIComponent(new URL(route.request().url()).pathname);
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
    await page.getByRole("button", { name: "Open navigation" }).click();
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
    await page.getByRole("button", { name: "Open navigation" }).click();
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
    await capture(page, "analytics-light-desktop");
    await page.getByLabel("Color theme").selectOption("dark");
    await page.setViewportSize({ width: 390, height: 844 });
    await capture(page, "analytics-dark-mobile");
  } finally {
    await browser.close();
  }
});

test("Blue navigation and orange accents remain readable across themes and widths", async () => {
  const channel = process.env.SCREENSHOT_BROWSER_CHANNEL ?? "chrome";
  const browser = await chromium.launch(channel === "chromium" ? {} : { channel });
  try {
    const context = await browser.newContext({ viewport: { width: 1200, height: 900 }, colorScheme: "light" });
    const origin = "http://skillpool.test";
    let signedIn = false;
    let role = "manager";
    let emptyProjects = false;
    await context.addInitScript(() => {
      if (location.pathname !== "/login") sessionStorage.setItem("skillpool_access_token", "theme-fixture-only");
    });
    await context.route(origin + "/**", route => {
      const path = decodeURIComponent(new URL(route.request().url()).pathname);
      return route.fulfill({ path: path.startsWith("/assets/") ? "./dist" + path : "./dist/index.html" });
    });
    await context.route("http://127.0.0.1:8000/**", route => {
      const path = new URL(route.request().url()).pathname;
      const fixtures = {
        "/auth/me": { ...employee, role },
        "/manager/projects": emptyProjects ? [] : [{
          ...project, name: `${project.name} — long cross-functional project title for responsive layout`,
        }],
        "/manager/projects/7/recommendations": recommendations(),
        "/skills": catalog, "/skills/me": skills, "/certifications/me": certifications, "/projects/me": experience,
      };
      return signedIn && path in fixtures ? route.fulfill({ json: fixtures[path] }) : route.fulfill({ status: signedIn ? 404 : 401 });
    });
    const page = await context.newPage();
    await page.goto(origin + "/login");
    await page.getByRole("heading", { name: "SkillPool" }).waitFor();
    const wordmark = page.getByRole("img", { name: "SkillPool. Where talent meets opportunity." });
    await wordmark.waitFor();
    await wordmark.evaluate(element => element.decode());
    assert.equal(await wordmark.evaluate(element => element.naturalWidth / element.naturalHeight), 3);
    assert.ok((await wordmark.boundingBox()).width >= 400);
    const favicon = await page.locator('link[rel="icon"]').evaluate(async element => {
      const response = await fetch(element.href);
      const svg = await response.text();
      return { type: response.headers.get("Content-Type"), svg };
    });
    assert.match(favicon.type, /image\/svg\+xml/i);
    assert.match(favicon.svg, /<title[^>]*>SkillPool icon<\/title>/);
    const footer = page.getByRole("contentinfo");
    assert.equal(await footer.textContent(), "© 2026 Eugene Cortes. All rights reserved.");
    async function checkFooter(viewportFit = false) {
      const layout = await footer.evaluate(element => ({
        top: element.getBoundingClientRect().top,
        bottom: element.getBoundingClientRect().bottom + scrollY,
        mainBottom: document.querySelector("main").getBoundingClientRect().bottom,
        pageHeight: document.documentElement.scrollHeight,
        viewportHeight: innerHeight,
      }));
      assert.ok(layout.top >= layout.mainBottom - 1);
      assert.ok(Math.abs(layout.bottom - layout.pageHeight) <= 1);
      if (viewportFit) assert.equal(layout.pageHeight, layout.viewportHeight);
    }
    async function checkLoginActions() {
      await checkAuthenticationFields(page, 2);
      const signIn = page.getByRole("button", { name: "Sign In", exact: true });
      const activate = page.getByRole("link", { name: "Activate your account" });
      const divider = page.getByText("New to SkillPool?", { exact: true });
      const caption = page.getByText("Accounts are created by your administrator.", { exact: true });
      const [primary, secondary, separator, note] = await Promise.all(
        [signIn, activate, divider, caption].map(item => item.boundingBox())
      );
      assert.ok(primary && secondary && separator && note);
      assert.equal(primary.x, secondary.x);
      assert.equal(primary.width, secondary.width);
      assert.equal(primary.height, secondary.height);
      assert.ok(primary.height >= 44);
      assert.ok(primary.y + primary.height <= separator.y);
      assert.ok(separator.y + separator.height <= secondary.y);
      assert.ok(secondary.y + secondary.height <= note.y);
      assert.equal(await activate.getAttribute("href"), "/activate");
      assert.equal(await page.getByText("Authorized employees only", { exact: true }).count(), 0);
    }
    await checkLoginActions();
    await checkFooter(true);
    await capture(page, "login-light-desktop");
    const theme = page.getByLabel("Color theme");
    await theme.selectOption("dark");
    await wordmark.evaluate(element => element.decode());
    assert.equal(await wordmark.isVisible(), true);
    await checkLoginActions();
    await capture(page, "login-dark-desktop");
    await page.setViewportSize({ width: 390, height: 844 });
    assert.equal(await wordmark.isVisible(), false);
    await page.waitForFunction(() => document.querySelector(".login-wordmark img").currentSrc.includes("svg"));
    await page.locator(".login-brand-compact img").evaluate(element => element.decode());
    assert.equal(await page.locator(".login-brand-compact img").isVisible(), true);
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth), 390);
    await checkFooter(true);
    await checkLoginActions();
    await capture(page, "login-dark-mobile");
    await theme.selectOption("light");
    await checkLoginActions();
    await capture(page, "login-light-mobile");
    const signIn = page.getByRole("button", { name: "Sign In", exact: true });
    const activation = page.getByRole("link", { name: "Activate your account" });
    await signIn.focus();
    await page.keyboard.press("Tab");
    assert.ok(await activation.evaluate(element => element.matches(":focus-visible")));
    await page.keyboard.press("Enter");
    await page.waitForURL(origin + "/activate");
    await page.getByRole("heading", { name: "Activate account", exact: true }).waitFor();
    await page.getByRole("link", { name: "Go to sign in" }).click();
    await page.waitForURL(origin + "/login");
    signedIn = true;
    for (const target of ["manager", "employee"]) {
      role = target;
      await page.goto(origin + (target === "manager" ? "/manager" : "/dashboard"));
      await page.setViewportSize({ width: 1200, height: 900 });
      const sidebar = page.locator(".workspace-sidebar");
      await sidebar.waitFor();
      const icon = sidebar.locator(".workspace-sidebar-brand img");
      await icon.evaluate(element => element.decode());
      assert.equal(await icon.evaluate(element => element.currentSrc),
        await page.locator('link[rel="icon"]').evaluate(element => element.href));
      const action = target === "manager" ? sidebar.getByRole("button", { name: "Projects" }) : sidebar.getByRole("button", { name: "Sign Out" });
      for (const value of ["light", "dark"]) {
        await theme.selectOption(value);
        for (const width of [1200, 768, 390]) {
          await page.setViewportSize({ width, height: 900 });
          assert.equal(await page.evaluate(() => document.documentElement.scrollWidth), width);
          await checkFooter();
          if (width < 980) await page.getByRole("button", { name: "Open navigation" }).click();
          const logo = await icon.boundingBox();
          assert.ok(logo && logo.width === 36 && logo.height === 36);
          if (target === "manager" && width === 390) {
            const search = await page.getByLabel("Search").boundingBox();
            const status = await page.getByLabel("Status").boundingBox();
            assert.ok(Math.abs(search.x - status.x) < 2 && Math.abs(search.width - status.width) < 2);
          }
          const computed = await sidebar.evaluate(element => ({
            bg: getComputedStyle(element).backgroundColor,
            foreground: getComputedStyle(element).color,
          }));
          const contrast = (a, b) => {
            const luminance = rgb => rgb.match(/\d+/g).slice(0, 3).map(Number).reduce((sum, channel, index) => {
              const unit = channel / 255;
              const linear = unit <= .04045 ? unit / 12.92 : ((unit + .055) / 1.055) ** 2.4;
              return sum + linear * [.2126, .7152, .0722][index];
            }, 0);
            const values = [luminance(a), luminance(b)].sort((x, y) => y - x);
            return (values[0] + .05) / (values[1] + .05);
          };
          assert.ok(contrast(computed.foreground, computed.bg) >= 4.5);
          if (width < 980) await page.getByRole("button", { name: "Close navigation" }).click();
        }
        if (value === "light") await page.setViewportSize({ width: 1200, height: 900 });
        else await page.getByRole("button", { name: "Open navigation" }).click();
        await action.blur();
        await page.keyboard.press("Tab");
        await action.focus();
        assert.notEqual(await action.evaluate(element => getComputedStyle(element).outlineStyle), "none");
        await action.hover();
        assert.notEqual(await action.evaluate(element => getComputedStyle(element).backgroundColor), "rgba(0, 0, 0, 0)");
        if (value === "dark") await page.getByRole("button", { name: "Close navigation" }).click();
        await capture(page, `${target}-${value}-${value === "light" ? "desktop" : "mobile"}`);
      }
      if (target === "manager") {
        await page.setViewportSize({ width: 1200, height: 900 });
        await page.getByRole("button", { name: "Open workspace" }).click();
        await page.getByRole("tab", { name: "Staffing", exact: true }).click();
        await page.getByRole("button", { name: "Find Suitable Employees" }).click();
        const invite = page.getByRole("button", { name: "Invite Demo Candidate 01", exact: true });
        await invite.waitFor();
        await checkFooter(true);
        await capture(page, "staffing-dark-desktop");
        await invite.click();
        const dialog = page.getByRole("dialog", { name: "Invite employee" });
        await dialog.waitFor();
        assert.ok(await dialog.getByRole("button", { name: "Send invitation" }).isVisible());
        await page.keyboard.press("Escape");
        await theme.selectOption("light");
        await page.setViewportSize({ width: 390, height: 900 });
        await invite.click();
        await capture(page, "invitation-light-mobile");
        assert.equal(await page.evaluate(() => document.documentElement.scrollWidth), 390);
        await page.keyboard.press("Escape");
        emptyProjects = true;
        await page.goto(origin + "/manager");
        await page.getByRole("heading", { name: "Plan your first project" }).waitFor();
        assert.equal(await page.evaluate(() => document.documentElement.scrollWidth), 390);
        await capture(page, "manager-empty-light-mobile");
      }
    }
  } finally {
    await browser.close();
  }
});
