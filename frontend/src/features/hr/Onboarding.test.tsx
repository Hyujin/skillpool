import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, it, vi } from "vitest";
import { authFetch } from "../../api/authFetch";
import { AccountHandoffReview, PersonnelOnboarding } from "./Onboarding";

vi.mock("../../api/authFetch", () => ({ authFetch: vi.fn() }));
const fetchApi = vi.mocked(authFetch);
const root = "/hr/personnel/7/onboarding";
const admin = "/administration/account-handoffs";
const entry = { id: 9, state: "pending", version: 1, prospect_name: "Fictional Hire", department: "Operations",
  intake_reference: "ONBOARD-1", work_email: "fixture@example.com", verification_current: true };
const pendingHandoff = { id: 9, state: "pending", version: 1, verification_id: 2 };
const supersededWarning = "This handoff uses a superseded verification. Return or cancel it before resubmitting.";
function response(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), { status });
}
afterEach(() => { vi.restoreAllMocks(); fetchApi.mockReset(); });

it("requires verification before submission and updates pending status", async () => {
  let verified = false;
  let pending = false;
  fetchApi.mockImplementation(async (path, init) => {
    if (path === root + "/history") return response({ records: [], next_cursor: null });
    if (path === root + "/verification") {
      expect(JSON.parse(String(init?.body))).toMatchObject({ identity_confirmed: true, work_email: entry.work_email });
      verified = true;
      return response({ id: 2 }, 201);
    }
    if (path === root + "/handoffs") {
      expect(JSON.parse(String(init?.body))).toEqual({ version: 1, verification_id: 2 });
      pending = true;
      return response({ id: 9 }, 201);
    }
    return response({ version: 1, prospect_name: entry.prospect_name, verified,
      verification: verified ? { id: 2, work_email: entry.work_email } : null,
      handoff: pending ? pendingHandoff : null, account_status: "no_account" });
  });
  const user = userEvent.setup();
  render(<PersonnelOnboarding id="7" version={1} onIdentityChanged={() => {}} />);
  expect(await screen.findByRole("button", { name: "Submit account handoff" })).toBeDisabled();
  await user.click(screen.getByText("Verify work identity"));
  await user.type(screen.getByLabelText("Verified work email"), entry.work_email);
  await user.click(screen.getByRole("checkbox", { name: /I verified/ }));
  await user.click(screen.getByRole("button", { name: "Record verification" }));
  await screen.findByText("Verified", { exact: true });
  await user.click(screen.getByRole("button", { name: "Submit account handoff" }));
  await user.click(screen.getByRole("button", { name: "Send for review" }));
  expect(await screen.findByRole("button", { name: "Cancel handoff" })).toBeInTheDocument();
  expect(screen.queryByLabelText("Activation code")).not.toBeInTheDocument();
});

it.each([
  { scenario: "current pending handoff", verified: true, handoff: pendingHandoff, warning: false },
  { scenario: "superseded pending handoff", verified: true,
    handoff: { ...pendingHandoff, verification_id: 1 }, warning: true },
  { scenario: "no verification", verified: false, handoff: null, warning: false },
  { scenario: "no pending handoff", verified: true, handoff: null, warning: false },
  { scenario: "returned handoff", verified: true,
    handoff: { ...pendingHandoff, state: "returned", verification_id: 1 }, warning: false },
  { scenario: "cancelled handoff", verified: true,
    handoff: { ...pendingHandoff, state: "cancelled", verification_id: 1 }, warning: false },
])("renders $scenario without mutating it", async ({ verified, handoff, warning }) => {
  fetchApi.mockImplementation(async path => path === root + "/history"
    ? response({ records: [], next_cursor: null })
    : response({ version: 1, prospect_name: entry.prospect_name, verified,
      verification: verified ? { id: 2, work_email: entry.work_email } : null,
      handoff, account_status: "no_account" }));
  render(<PersonnelOnboarding id="7" version={1} onIdentityChanged={() => {}} />);
  expect(await screen.findByText(verified ? "Verified" : "Verification required", { exact: true })).toBeInTheDocument();
  if (warning) {
    expect(screen.getByText(supersededWarning)).toHaveAttribute("role", "status");
    expect(screen.getByText("Pending", { exact: true })).toBeInTheDocument();
    expect(screen.getByText("Cannot be approved")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Cancel handoff" })).toBeEnabled();
    expect(screen.queryByRole("button", { name: "Resubmit handoff" })).not.toBeInTheDocument();
  } else {
    expect(screen.queryByText(supersededWarning)).not.toBeInTheDocument();
    expect(screen.queryByText("Cannot be approved")).not.toBeInTheDocument();
  }
  expect(fetchApi.mock.calls.every(([, options]) => !options?.method || options.method === "GET")).toBe(true);
});

it("removes the warning after explicit cancellation and resubmission with the current verification", async () => {
  vi.spyOn(window, "confirm").mockReturnValue(true);
  let handoff = { ...pendingHandoff, verification_id: 1 };
  fetchApi.mockImplementation(async (path, options) => {
    if (path === root + "/history") return response({ records: [], next_cursor: null });
    if (options?.method === "POST") {
      if (path === root + "/handoffs/9/cancel") {
        expect(JSON.parse(String(options.body))).toEqual({ version: 1 });
        handoff = { ...handoff, state: "cancelled", version: 2 };
        return response({ state: "cancelled" });
      }
      expect(path).toBe(root + "/handoffs");
      expect(JSON.parse(String(options.body))).toEqual({ version: 1, verification_id: 2 });
      handoff = { ...pendingHandoff, id: 10 };
      return response({ id: 10 }, 201);
    }
    return response({ version: 1, prospect_name: entry.prospect_name, verified: true,
      verification: { id: 2, work_email: entry.work_email }, handoff, account_status: "no_account" });
  });
  const user = userEvent.setup();
  render(<PersonnelOnboarding id="7" version={1} onIdentityChanged={() => {}} />);
  expect(await screen.findByText(supersededWarning)).toBeInTheDocument();
  await user.click(screen.getByRole("button", { name: "Cancel handoff" }));
  await user.click(screen.getByRole("button", { name: "Confirm cancellation" }));
  await user.click(await screen.findByRole("button", { name: "Resubmit handoff" }));
  await user.click(screen.getByRole("button", { name: "Send for review" }));
  expect(await screen.findByText("Awaiting decision")).toBeInTheDocument();
  expect(screen.getByText("Verified", { exact: true })).toBeInTheDocument();
  expect(screen.getByText("Pending", { exact: true })).toBeInTheDocument();
  expect(screen.queryByText(supersededWarning)).not.toBeInTheDocument();
  expect(fetchApi.mock.calls.filter(([, options]) => options?.method === "POST").map(([path]) => path)).toEqual([
    root + "/handoffs/9/cancel", root + "/handoffs",
  ]);
});

it("shows a scoped denial without exposing onboarding controls", async () => {
  fetchApi.mockImplementation(async () => response({ detail: "Record not found." }, 404));
  render(<PersonnelOnboarding id="7" version={1} onIdentityChanged={() => {}} />);
  expect(await screen.findByRole("alert")).toHaveTextContent("Record not found.");
  expect(screen.queryByRole("button", { name: "Record verification" })).not.toBeInTheDocument();
});

it("shows that a pending handoff cannot be approved after the identity version changes", async () => {
  fetchApi.mockImplementation(async path => path === root + "/history"
    ? response({ records: [], next_cursor: null })
    : response({ version: 2, prospect_name: entry.prospect_name, verified: false,
      verification: { id: 2, work_email: entry.work_email }, handoff: pendingHandoff, account_status: "no_account" }));
  render(<PersonnelOnboarding id="7" version={2} onIdentityChanged={() => {}} />);
  expect(await screen.findByText("Cannot be approved")).toBeInTheDocument();
  expect(screen.getByText(/requires renewed identity verification/)).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Cancel handoff" })).toBeEnabled();
  expect(fetchApi.mock.calls.every(([, options]) => !options?.method || options.method === "GET")).toBe(true);
});

it("requires confirmation before provisioning and keeps the issued code in the admin view", async () => {
  const confirm = vi.spyOn(window, "confirm").mockReturnValueOnce(false).mockReturnValueOnce(true);
  let processed = false;
  fetchApi.mockImplementation(async (path, init) => {
    if (path === admin + "/9/provision") {
      expect(JSON.parse(String(init?.body))).toEqual({ version: 1 });
      processed = true;
      return response({ state: "linked", activation_token: "fictional-fixture-only" }, 201);
    }
    if (path === admin + "/9") return response({ ...entry, match: "none" });
    return response({ records: processed ? [] : [entry], next_cursor: null });
  });
  const user = userEvent.setup();
  render(<AccountHandoffReview />);
  await user.click(await screen.findByRole("button", { name: /Review Fictional Hire/ }));
  const provision = await screen.findByRole("button", { name: "Provision Employee account" });
  await user.click(provision);
  expect(processed).toBe(false);
  await user.click(provision);
  expect(await screen.findByLabelText("Activation code")).toHaveValue("fictional-fixture-only");
  expect(confirm).toHaveBeenCalledTimes(2);
  await user.click(screen.getByRole("button", { name: "Hide activation code" }));
  expect(screen.queryByLabelText("Activation code")).not.toBeInTheDocument();
});

it.each([
  ["active", "REACTIVATION_REQUIRED", null, "Administrator reactivation required", "attention"],
  ["active", "EMPLOYMENT_INELIGIBLE", "ELIGIBLE", "Scheduled for 2027-01-01", "info"],
  ["active", "ELIGIBLE", null, "Eligible", "success"],
  ["inactive", "ACCOUNT_INACTIVE", null, "Account disabled", "neutral"],
  ["pending_activation", "EMPLOYMENT_INELIGIBLE", "ELIGIBLE", "Activation required", "attention"],
] as const)("keeps %s separate from access %s (%s)", async (account, code, scheduled, label, tone) => {
  fetchApi.mockImplementation(async path => response(path === root ? {
    account_status: account, version: 1, verified: true, access_code: code,
    scheduled_access_code: scheduled, commencement_on: scheduled ? "2027-01-01" : null,
    handoff: { ...pendingHandoff, state: "linked" },
  } : { records: [], next_cursor: null }));
  render(<PersonnelOnboarding id="7" version={1} onIdentityChanged={() => {}} />);
  const access = await screen.findByText(label);
  expect(access.closest("[data-tone]")).toHaveAttribute("data-tone", tone);
  if (account === "active") {
    expect(screen.getByText("Active account").closest("[data-tone]")).toHaveAttribute("data-tone", "success");
  }
});
