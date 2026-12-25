import assert from "node:assert/strict";
import { test } from "node:test";
import { chromium } from "playwright";

test("HR records notice and correction while the project manager records handover", async () => {
  const ui = process.env.SKILLPOOL_ACCEPTANCE_UI;
  const password = process.env.M4_FIXTURE_PASSWORD;
  assert.equal(ui, "http://127.0.0.1:55174");
  assert.ok(password, "Use the isolated offboarding browser fixture.");
  const browser = await chromium.launch(process.env.CI ? {} : { channel: "chrome" });
  async function signIn(role, workspace) {
    const page = await browser.newPage();
    await page.goto(ui + "/login");
    await page.getByLabel("Work Email").fill(`offboarding-${role}@example.com`);
    await page.getByLabel("Password", { exact: true }).fill(password);
    await page.getByRole("button", { name: "Sign In", exact: true }).click();
    await page.waitForURL(ui + workspace);
    return page;
  }
  try {
    const hr = await signIn("hr", "/hr");
    await hr.getByRole("link", { name: "Personnel", exact: true }).click();
    await hr.getByRole("link", { name: "Fictional offboarding employee", exact: true }).click();
    await hr.getByRole("link", { name: "Manage employment" }).click();
    await hr.getByRole("button", { name: "Confirm HR employment authority" }).click();
    await hr.getByRole("button", { name: "Use verified HR employment" }).click();
    await hr.getByText(/Verified HR employment/).waitFor();
    await hr.getByRole("button", { name: "Record resignation notice" }).click();
    const day = await hr.getByLabel("Notice received on").getAttribute("max");
    assert.ok(day);
    const relativeDay = (offset) => new Date(Date.parse(day) + offset * 86400000).toISOString().slice(0, 10);
    await hr.getByLabel("Notice received on").fill(day);
    await hr.getByLabel("First day no longer employed", { exact: true }).fill(relativeDay(3));
    await hr.getByLabel("Justification", {exact:true}).fill("Private fictional offboarding reason.");
    hr.once("dialog", dialog => dialog.accept());
    await hr.getByRole("button", { name: "Record resignation notice", exact: true }).last().click();
    await hr.getByText(`Resignation notice received ${day}.`).waitFor();

    const manager = await signIn("manager", "/manager");
    await manager.getByRole("button", { name: "Open workspace" }).click();
    await manager.getByRole("tab", { name: "Staffing Progress" }).click();
    await manager.getByText(`First day no longer employed ${relativeDay(3)}`).waitFor();
    await manager.getByRole("button", { name: "Start handover" }).click();
    await manager.getByText(/In progress · Assignment active/).waitFor();
    manager.once("dialog", dialog => dialog.accept());
    await manager.getByRole("button", { name: "Complete handover" }).click();
    await manager.getByText(/Complete · Assignment active/).waitFor();
    assert.equal(await manager.getByText("Private fictional offboarding reason.").count(), 0);

    await hr.getByRole("button", { name: "Correct separation date" }).click();
    await hr.getByLabel("Correct first day no longer employed").fill(relativeDay(4));
    await hr.getByLabel("Correction reason").fill("Fictional correction.");
    hr.once("dialog", dialog => dialog.accept());
    await hr.getByRole("button", { name: "Save correction" }).click();
    await hr.getByText("Separation date corrected.").waitFor();
    await hr.getByLabel("History view").selectOption("corrections");
    await hr.getByText("Fictional correction.", { exact: true }).waitFor();

    await manager.getByRole("tab", { name: "Overview" }).click();
    await manager.getByRole("tab", { name: "Staffing Progress" }).click();
    await manager.getByText(/Employment end date was corrected/).waitFor();
    await manager.locator("summary").filter({ hasText: "Confirmed Assignments" }).click();
    await manager.getByRole("button", { name: "Complete assignment for Fictional offboarding employee" }).click();
    await manager.getByRole("button", { name: "Confirm complete" }).click();
    await manager.getByText(/Engineer.*30% allocation.*COMPLETED/).waitFor();
    await manager.getByText(/Complete · Assignment completed/).waitFor();

    await hr.getByLabel("History view").selectOption("episodes");
    await hr.getByRole("button", { name: "Correct commencement", exact: true }).click();
    const commencement = relativeDay(-12);
    await hr.getByLabel("Corrected commencement date").fill(commencement);
    await hr.getByLabel("Placement department").selectOption({ label: "Fictional offboarding department" });
    await hr.getByLabel("Placement job title").selectOption({ label: "Fictional Engineer" });
    await hr.getByLabel("Initial placement effective date").fill(commencement);
    await hr.getByLabel("I verified the initial organizational placement.").check();
    await hr.getByLabel("Correction reason").fill("Verified commencement and first placement.");
    hr.once("dialog", dialog => dialog.accept());
    await hr.getByRole("button", { name: "Save historical correction" }).click();
    await hr.getByText("Historical correction saved.").waitFor();
    await hr.getByLabel("History view").selectOption("placements");
    await hr.getByRole("button", { name: "Correct placement", exact: true }).click();
    await hr.getByLabel("Placement job title").selectOption({ label: "Fictional Lead" });
    await hr.getByLabel("Correction reason").fill("Verified initial job title.");
    hr.once("dialog", dialog => dialog.accept());
    await hr.getByRole("button", { name: "Save historical correction" }).click();
    await hr.getByRole("heading", { name: "Correct placement", exact: true }).waitFor({ state: "hidden" });
    await hr.getByLabel("History view").selectOption("events");
    await hr.getByRole("button", { name: "Correct separation category", exact: true }).click();
    await hr.getByLabel("Corrected separation category").selectOption("retirement");
    await hr.getByLabel("Correction reason").fill("Verified recorded separation category.");
    hr.once("dialog", dialog => dialog.accept());
    await hr.getByRole("button", { name: "Save historical correction" }).click();
    await hr.getByRole("heading", { name: "Correct separation category", exact: true }).waitFor({ state: "hidden" });
    await hr.getByLabel("History view").selectOption("historical_corrections");
    await hr.getByText("Verified recorded separation category.", { exact: true }).waitFor();
    await hr.getByRole("link", { name: "Requests & Approvals", exact:true }).first().click();
    await hr.getByRole("link", { name: "Reconciliation exceptions" }).click();
    const exception = hr.getByRole("listitem").filter({ hasText: "Historical correction needs review" });
    await exception.getByRole("button", { name: "Record review" }).click();
    await hr.getByLabel("Review note").fill("Compared the verified historical evidence.");
    await hr.getByRole("button", { name: "Save review" }).click();
    await exception.getByText(/Review recorded/).waitFor();
  } finally {
    await browser.close();
  }
});
