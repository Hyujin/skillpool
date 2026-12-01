import assert from "node:assert/strict";
import { mkdir } from "node:fs/promises";
import { resolve } from "node:path";
import { test } from "node:test";
import { chromium } from "playwright";
import { employee, catalog, project, skills, certifications, experience } from "./screenshots/fixtures.mjs";

const base = process.env.SKILLPOOL_WORKSPACE_PREVIEW_URL ?? "http://127.0.0.1:5191";
const api = "http://127.0.0.1:8000";
const before = process.env.SKILLPOOL_SHELL_BEFORE === "1";
const output = resolve("test-results/workspace-v2", before ? "before" : "after");
const views = [
  ["admin", "/administration", "Account administration"],
  ["manager", "/manager", "Your next team starts here."],
  ["employee", "/dashboard", "Welcome back, Demo Employee"],
];
const sizes = [[1920, 1080], [1440, 900], [1366, 768], [390, 844]];
const accounts = Array.from({ length: 27 }, (_, i) => ({
  id: i + 1, full_name: "Sample Employee " + String(i + 1).padStart(2, "0"),
  email: "staff." + String(i + 1).padStart(2, "0") + "@example.invalid",
  role: "employee", is_active: i % 5 !== 3, pending_activation: i % 5 === 3,
}));
const row = { row: 2, email: "import@example.invalid", full_name: "Sample Import", role: "employee", status: "valid", message: "Ready" };

async function open(browser, [role, path, title], [width, height], colorScheme) {
  const context = await browser.newContext({ viewport: { width, height }, colorScheme, serviceWorkers: "block" });
  context.setDefaultTimeout(8000);
  await context.addInitScript(() => {
    if (!sessionStorage.getItem("shell-fixture-initialized")) {
      sessionStorage.setItem("skillpool_access_token", "isolated-browser-fixture");
      sessionStorage.setItem("shell-fixture-initialized", "true");
    }
  });
  const requests = [];
  const profile = {
    full_name: "Demo " + ({ employee: "Employee", manager: "Manager", admin: "Administrator" })[role],
    work_email: employee.email, phone_number: null, city: "Manila", province: null,
    country: null, residential_address: null, professional_summary: null,
  };
  await context.route("**/*", route => {
    const request = route.request();
    const url = new URL(request.url());
    if (url.origin === base && request.method() === "GET") return route.continue();
    if (url.origin !== api) return route.abort();
    const send = (data, status = 200) => route.fulfill({ status, json: data });
    requests.push([request.method(), url.pathname, url.search]);
    if (url.pathname === "/auth/me") return send({ ...employee, full_name: profile.full_name, role });
    if (url.pathname === "/employees/me/profile") {
      if (request.method() === "PATCH") Object.assign(profile, request.postDataJSON());
      return send(profile);
    }
    if (url.pathname === "/manager/projects") return send([project]);
    if (url.pathname === "/skills") return send(catalog);
    if (url.pathname === "/skills/me") return send(skills);
    if (url.pathname === "/certifications/me") return send(certifications);
    if (url.pathname === "/projects/me") return send(experience);
    if (url.pathname === "/performance/options") return send({
      today: "2026-12-10", tracks: ["employee"], admin: role === "admin", projects: [],
      assignments: [], quarterly_assignments: [], employment_warning: null,
      periods: [{ key: "FY2026-Q3", calendar: "fiscal", year: 2026, quarter: 3, individual: true, individual_tracks: ["employee"], project_ids: [],
        closes_on: "2026-12-31", submission_deadline: "2026-12-01" }],
    });
    if (url.pathname === "/performance") return send([{
      id: 51, track: "employee", period_key: "FY2026-Q3", subject_name: "Demo Administrator", status: "SUBMITTED", mine: true, late: true,
    }]);
    if (url.pathname === "/performance/51") return send({
      id: 51, track: "employee", period_key: "FY2026-Q3", subject_name: "Demo Administrator", status: "SUBMITTED", mine: true,
      period_start: "2026-10-01", period_end: "2026-12-31", version: 2, can_review: false, criteria: [],
      reviewer_name: "Demo Manager", reviewer_authority: "reporting_manager", final_score: null, audit: [],
      today: "2026-12-10", schedule: { closure: ["2026-12-30", "2026-12-31"] },
      in_window_actions: ["begin_review"], submission: { late: true, original_deadline: "2026-12-01", submitted_at: "2026-12-10T04:00:00Z" },
    });
    if (url.pathname === "/administration/accounts" && request.method() === "GET") {
      const page = Number(url.searchParams.get("page") ?? 1);
      const limit = Number(url.searchParams.get("limit") ?? 10);
      const filtered = accounts.filter(account => account.full_name.toLowerCase().includes((url.searchParams.get("search") ?? url.searchParams.get("q") ?? "").toLowerCase()));
      return send({ accounts: filtered.slice((page - 1) * limit, page * limit), page, total: filtered.length, synthetic_enabled: true });
    }
    if (url.pathname === "/administration/accounts/import/preview") return send({ rows: [row], counts: { valid: 1, invalid: 0, conflict: 0 }, confirmation: "fixture-seal" });
    if (url.pathname === "/administration/accounts/import/confirm") return send({ rows: [{ ...row, status: "created" }], created: 1, skipped: 0, activations: [] });
    if (url.pathname === "/administration/accounts" && request.method() === "POST") return send({ id: 99, email: "create@example.invalid", activation_token: "fixture-activation-code" }, 201);
    return request.method() === "GET" ? send([]) : send({ detail: "Unexpected fixture request" }, 400);
  });
  const page = await context.newPage();
  const errors = [];
  page.on("pageerror", error => errors.push(error.message));
  await page.goto(base + path);
  await page.getByRole("heading", { name: title, exact: true }).waitFor();
  if (role === "admin") await page.getByText("Sample Employee 01").waitFor();
  return { page, context, requests, errors };
}

test("shared workspace responsive and navigation acceptance", { timeout: 180_000 }, async () => {
  const channel = process.env.SCREENSHOT_BROWSER_CHANNEL ?? "msedge";
  const browser = await chromium.launch(channel === "chromium" ? {} : { channel });
  try {
    await mkdir(output, { recursive: true });
    for (const view of views) for (const size of (before ? [sizes[1], sizes[3]] : sizes)) for (const theme of ["light", "dark"]) {
      const { page, context, errors } = await open(browser, view, size, theme);
      const [width, height] = size;
      if (!before) {
        assert.equal(await page.locator("html").getAttribute("data-theme"), theme);
        assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true, view[0] + " at width " + width);
        assert.deepEqual(errors, []);
      }
      await page.screenshot({ path: resolve(output, view[0] + "-" + width + "x" + height + "-" + theme + ".png"), animations: "disabled" });
      await context.close();
    }
    if (before) return;
    const { page, context, requests, errors } = await open(browser, views[0], sizes[1], "light");
    try {
      await page.getByRole("button", { name: "Collapse sidebar" }).click();
      await page.reload();
      await page.getByRole("button", { name: "Expand sidebar" }).click();
      await page.getByRole("button", { name: "Next", exact: true }).click();
      await page.getByRole("status").filter({ hasText: /of 27 accounts/ }).waitFor();
      await page.getByText("Sample Employee 11").waitFor();
      await page.getByLabel("Accounts per page").selectOption("25");
      await page.getByText("Sample Employee 01").waitFor();
      await page.getByText("Sample Employee 25").waitFor();
      const sidebar = page.locator(".workspace-sidebar");
      const sidebarTop = (await sidebar.boundingBox()).y;
      await page.evaluate(() => window.scrollTo(0, document.documentElement.scrollHeight));
      assert.ok(await page.evaluate(() => window.scrollY > 0));
      assert.equal((await sidebar.boundingBox()).y, sidebarTop);
      assert.ok(await sidebar.getByRole("button", { name: "Sign Out" }).evaluate(node =>
        node.getBoundingClientRect().bottom <= window.innerHeight));
      await page.getByLabel("Search accounts").fill("Employee 27");
      await page.getByRole("button", { name: "Search", exact: true }).click();
      await page.getByText("Sample Employee 27").waitFor();
      assert.equal(await page.getByRole("button", { name: "Next", exact: true }).isDisabled(), true);
      await page.getByRole("tab", { name: "Create account" }).click();
      await page.getByLabel("Full name").fill("Sample Created");
      await page.getByRole("tabpanel", { name: "Create account" }).getByLabel("Email").fill("create@example.invalid");
      await page.getByRole("tab", { name: "Bulk import" }).click();
      await page.getByLabel("Account file").setInputFiles({ name: "fixture.csv", mimeType: "text/csv", buffer: Buffer.from("fake fixture") });
      await page.getByRole("button", { name: "Preview import" }).click();
      await page.getByText("1 valid, 0 invalid, 0 conflicts.").waitFor();
      await page.getByRole("tab", { name: "Accounts" }).click();
      await page.getByRole("tab", { name: "Bulk import" }).click();
      await page.getByText("1 valid, 0 invalid, 0 conflicts.").waitFor();
      await page.screenshot({ path: resolve(output, "admin-bulk-preview.png"), animations: "disabled" });
      await page.getByRole("button", { name: /Confirm import of/ }).click();
      await page.getByRole("button", { name: "Download error report" }).waitFor();
      await page.getByRole("tab", { name: "Create account" }).click();
      assert.equal(await page.getByLabel("Full name").inputValue(), "Sample Created");
      assert.equal(await page.getByText("1 created, 0 skipped.").isVisible(), false);
      await page.screenshot({ path: resolve(output, "admin-create.png"), animations: "disabled" });
      await page.getByRole("button", { name: "Create account", exact: true }).click();
      const activation = page.getByLabel("Activation code for create@example.invalid");
      await activation.waitFor();
      assert.equal(await activation.inputValue(), "fixture-activation-code");
      await page.getByRole("tab", { name: "Accounts" }).click();
      assert.equal(await activation.count(), 0);
      assert.deepEqual(requests.filter(([method]) => method === "POST").map(([, path]) => path), [
        "/administration/accounts/import/preview", "/administration/accounts/import/confirm", "/administration/accounts",
      ]);
      assert.equal(await page.getByRole("link", { name: "Manager workspace" }).count(), 0);
      await page.goto(base + "/manager");
      await page.waitForURL(base + "/dashboard");
      await page.getByRole("heading", { name: "Welcome back, Demo Administrator" }).waitFor();
      assert.equal(requests.some(([, path]) => path === "/manager/projects"), false);
      await page.getByRole("link", { name: "Performance" }).click();
      await page.getByLabel("Review period").selectOption("FY2026-Q3");
      assert.ok(await page.getByRole("button", { name: "Start draft" }).isEnabled());
      await page.getByText(/in 21 days.*Submissions are recorded as late/).waitFor();
      await page.getByRole("button", { name: /Submitted late.*#51/ }).click();
      await page.getByText(/Original deadline 2026-12-01/).waitFor();
      await page.getByText("Next: Assigned reviewer assesses the submission.").waitFor();
      await page.getByText("Performance administration", { exact: true }).click();
      await page.getByRole("heading", { name: "Fiscal deadline exception" }).waitFor();
      await page.getByRole("link", { name: "Administration" }).click();
      await page.getByRole("heading", { name: views[0][2] }).waitFor();
      assert.deepEqual(errors, []);
    } finally { await context.close(); }

    const mobileAdmin = await open(browser, views[0], sizes[3], "dark");
    try {
      const { page } = mobileAdmin;
      for (const [tab, name] of [["Create account", "create"], ["Bulk import", "bulk"]]) {
        await page.getByRole("tab", { name: tab }).click();
        assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
        await page.screenshot({ path: resolve(output, "admin-" + name + "-mobile-dark.png"), animations: "disabled" });
      }
      assert.deepEqual(mobileAdmin.errors, []);
    } finally { await mobileAdmin.context.close(); }

    const manager = await open(browser, views[1], sizes[2], "light");
    try {
      const { page } = manager;
      const sidebar = page.getByRole("navigation", { name: "Workspace", exact: true });
      assert.equal(await sidebar.getByRole("link", { name: "Administration" }).count(), 0);
      assert.equal(await sidebar.getByRole("button", { name: "AI Analyst" }).count(), 0);
      await page.getByRole("button", { name: "Open workspace" }).click();
      await sidebar.getByRole("button", { name: "Employee Search" }).click();
      assert.equal(await page.getByRole("tab", { name: "Staffing", exact: true }).getAttribute("aria-selected"), "true");
      await page.waitForFunction(() => document.activeElement?.getAttribute("aria-label") === "Employee Search");
      await page.getByRole("button", { name: "Collapse staffing" }).click();
      await sidebar.getByRole("button", { name: "AI Analyst" }).click();
      await page.waitForFunction(() => document.activeElement?.classList.contains("staffing-analyst"));
      await sidebar.getByRole("button", { name: "Team Recommendations" }).click();
      await page.waitForFunction(() => document.activeElement?.classList.contains("recommendation-criteria"));
      assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
      assert.deepEqual(manager.errors, []);
    } finally { await manager.context.close(); }

    const mobile = await open(browser, views[2], sizes[3], "dark");
    try {
      const { page } = mobile;
      await page.getByRole("button", { name: "Open navigation" }).click();
      const drawer = page.getByRole("dialog", { name: "Workspace navigation menu" });
      await drawer.waitFor();
      assert.equal(await drawer.getByRole("button", { name: "Close navigation" }).evaluate(node => node === document.activeElement), true);
      await page.keyboard.press("Shift+Tab");
      assert.equal(await drawer.getByRole("link", { name: "SkillPool Employee workspace" }).evaluate(node => node === document.activeElement), true);
      await page.keyboard.press("Shift+Tab");
      assert.equal(await drawer.getByRole("button", { name: "Sign Out" }).evaluate(node => node === document.activeElement), true);
      await page.screenshot({ path: resolve(output, "employee-mobile-drawer.png"), animations: "disabled" });
      await page.keyboard.press("Escape");
      await drawer.waitFor({ state: "hidden" });
      await page.waitForFunction(() => document.activeElement?.getAttribute("aria-label") === "Open navigation");
      await page.getByRole("button", { name: "Open navigation" }).click();
      await drawer.getByRole("link", { name: "My Profile" }).click();
      await drawer.waitFor({ state: "hidden" });
      const details = page.getByRole("region", { name: "Personal details" });
      await details.getByText("Manila").waitFor();
      const edit = details.getByRole("button", { name: "Edit personal details" });
      await edit.focus();
      await page.keyboard.press("Enter");
      const name = details.getByRole("textbox", { name: "Full name" });
      await name.waitFor();
      assert.equal(await name.evaluate(node => node === document.activeElement), true);
      await name.fill("Renée Profile");
      await details.getByRole("textbox", { name: "Professional summary" }).fill("A profile summary\nwith two lines.");
      for (const [width, height] of [sizes[1], sizes[3]]) {
        await page.setViewportSize({ width, height });
        for (const theme of ["dark", "light"]) {
          await page.getByLabel("Color theme").selectOption(theme);
          assert.equal(await page.locator("html").getAttribute("data-theme"), theme);
          assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
          await page.screenshot({ path: resolve(output, "profile-" + width + "x" + height + "-" + theme + ".png"),
            animations: "disabled" });
        }
      }
      await details.getByRole("button", { name: "Save personal details" }).click();
      await details.getByText("Personal details saved.").waitFor();
      await page.getByRole("heading", { name: "Renée Profile", exact: true }).waitFor();
      await page.reload();
      await page.getByRole("heading", { name: "My Profile", exact: true, level: 1 }).waitFor();
      await page.getByRole("heading", { name: "Renée Profile", exact: true }).waitFor();
      await details.getByText(/A profile summary\s+with two lines/).waitFor();
      await page.goto(base + "/administration");
      await page.waitForURL(base + "/dashboard");
      assert.equal(mobile.requests.some(([, path]) => path === "/administration/accounts"), false);
      await page.getByRole("button", { name: "Open navigation" }).click();
      await drawer.getByRole("button", { name: "Sign Out" }).click();
      await page.waitForURL(base + "/login");
      assert.deepEqual(mobile.errors, []);
    } finally { await mobile.context.close(); }
  } finally { await browser.close(); }
});
