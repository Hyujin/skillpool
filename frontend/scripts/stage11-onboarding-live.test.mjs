import assert from "node:assert/strict";
import { test } from "node:test";
import { chromium } from "playwright";

test("verified intake becomes an activated Employee account through administrator handoff", async () => {
  const ui = process.env.SKILLPOOL_ACCEPTANCE_UI;
  const api = process.env.SKILLPOOL_ACCEPTANCE_API;
  const password = process.env.STAGE11_BROWSER_PASSWORD;
  assert.equal(ui, "http://127.0.0.1:55171");
  assert.equal(api, "http://127.0.0.1:55180");
  assert.ok(password, "Disposable test credentials required.");
  const channel = process.env.SCREENSHOT_BROWSER_CHANNEL ?? "chrome";
  const browser = await chromium.launch(channel === "chromium" ? {} : { channel });
  const stamp = Date.now();
  const email = `onboarding-${stamp}@example.com`;
  const name = `Fictional Hire ${stamp}`;

  async function login(page, email, destination) {
    await page.goto(ui + "/login");
    await page.getByLabel("Work Email").fill(email);
    await page.getByLabel("Password", { exact: true }).fill(password);
    await page.getByRole("button", { name: "Sign In", exact: true }).click();
    await page.waitForURL(ui + destination);
  }

  async function createHandoff(page) {
    await page.goto(ui + "/hr?section=new");
    await page.getByLabel("Full name").fill(name);
    await page.getByLabel("Department").selectOption({ label: "Browser Department" });
    await page.getByRole("button", { name: "Create record", exact: true }).click();
    await page.getByText("No account linked", { exact: true }).waitFor();
    const reference = await page.getByText(/^HR-\d{4}-\d{6,}$/).textContent();
    const record = new URL(page.url());
    await page.getByRole("button", { name: "Onboarding", exact: true }).click();
    await page.getByText("Verify work identity", {exact:true}).click();
    await page.getByLabel("Verified work email").fill(email);
    await page.getByRole("checkbox", { name: /I verified/ }).check();
    await page.getByRole("button", { name: "Record verification" }).click();
    await page.getByText("Verified", { exact: true }).waitFor();
    await page.getByRole("button", { name: "Submit account handoff" }).click();
    await page.getByRole("button", { name: "Send for review" }).click();
    await page.getByRole("button", { name: "Cancel handoff" }).waitFor();
    return { record, reference };
  }

  try {
    const hr = await browser.newPage();
    await login(hr, "stage11-hr@example.com", "/hr");
    const { record, reference } = await createHandoff(hr);
    const admin = await browser.newPage();
    await login(admin, "stage11-admin@example.com", "/administration");
    await admin.getByRole("tab", { name: "Account handoffs" }).click();
    await admin.getByRole("button", { name: new RegExp(`Review ${name}`) }).click();
    await admin.getByText("No account uses the verified work email.").waitFor();
    admin.once("dialog", dialog => dialog.accept());
    await admin.getByRole("button", { name: "Provision Employee account" }).click();
    const code = await admin.getByLabel("Activation code").inputValue();
    assert.match(code, /^sp_[A-Za-z0-9_-]{43}$/);
    await admin.getByRole("tab", { name: "Accounts", exact: true }).click();
    assert.equal(await admin.getByLabel("Activation code", { exact: true }).count(), 0);

    await hr.reload();
    await hr.getByText(reference, { exact: true }).waitFor();
    await hr.getByRole("button", { name: "Onboarding", exact: true }).click();
    await hr.getByText("Pending activation", { exact: true }).waitFor();
    assert.equal(await hr.getByLabel("Activation code").count(), 0);

    const employee = await browser.newPage();
    await employee.goto(ui + "/activate");
    await employee.getByLabel("Activation code").fill(code);
    await employee.getByLabel("New password").fill(password);
    await employee.getByLabel("Confirm password").fill(password);
    await employee.getByRole("button", { name: "Set password" }).click();
    await employee.getByText("Password set.", { exact: false }).waitFor();
    await login(employee, email, "/dashboard");
    const apiStatus = (page, path) => page.evaluate(async ({ api, path }) => {
      const token = sessionStorage.getItem("skillpool_access_token");
      return (await fetch(api + path, { headers: { Authorization: `Bearer ${token}` } })).status;
    }, { api, path });
    assert.equal(await apiStatus(employee, "/administration/account-handoffs"), 403);

    const other = await browser.newPage();
    await login(other, "stage11-other@example.com", "/hr");
    assert.equal(await apiStatus(other, `/hr/personnel/${record.searchParams.get("id")}/onboarding`), 404);
    await hr.reload();
    await hr.getByRole("button", { name: "Onboarding", exact: true }).click();
    await hr.getByText("Active account", { exact: true }).waitFor();
    const second = await createHandoff(hr);
    assert.notEqual(second.reference, reference);
    await admin.getByRole("tab", { name: "Account handoffs" }).click();
    await admin.getByRole("button", { name: new RegExp(`Review ${name}`) }).click();
    await admin.getByText("Account or identity conflict. Return for correction.").waitFor();
    assert.equal(await admin.getByRole("button", { name: "Confirm identity and link account" }).count(), 0);
    admin.once("dialog", dialog => dialog.accept());
    await admin.getByRole("button", { name: "Return for correction" }).click();
    await admin.getByText("Handoff returned.", { exact: true }).waitFor();
  } finally {
    await browser.close();
  }
});
