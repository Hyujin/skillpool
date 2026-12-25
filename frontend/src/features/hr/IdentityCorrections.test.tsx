import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, it, vi } from "vitest";
import { authFetch } from "../../api/authFetch";
import { EmployeeOfficialRecord, HRCorrectionQueue } from "./IdentityCorrections";

vi.mock("../../api/authFetch", () => ({ authFetch: vi.fn() }));
const fetchApi = vi.mocked(authFetch);
const self = "/employees/me/official-record";
const queue = "/hr/identity-corrections";
const oldName = { full_legal_name: "Synthetic Old Name", given_name: null, middle_name: null, family_name: null, suffix: null };
const proposed = { ...oldName, full_legal_name: "Synthetic Corrected Name" };
const record = { legal_identity: oldName, revision_id: 1, verification_status: "verified", employee_number: null,
  personnel_reference: "HR-TEST-01", employment_status: "pre_employment", as_of: "2026-12-08" };
const correction = { id: 2, revision_id: 1, proposed, state: "pending", stale: false,
  submitted_at: "2026-12-08T02:00:00Z", decided_at: null };
function json(value: unknown, status = 200) {
  return new Response(JSON.stringify(value), { status });
}
afterEach(() => { vi.restoreAllMocks(); fetchApi.mockReset(); });

it("distinguishes previous, current and scheduled classifications at the business date", async () => {
  fetchApi.mockResolvedValue(json({ record: { ...record, employment_status: "active", classification_periods: [
    { classification: "INTERN", starts_on: "2026-05-01", ends_before: "2026-12-08" },
    { classification: "PROBATIONARY", starts_on: "2026-12-08", ends_before: "2027-01-01" },
    { classification: "REGULAR", starts_on: "2027-01-01", ends_before: null },
  ] }, requests: [], next_cursor: null }));
  render(<EmployeeOfficialRecord />);
  const history = await screen.findByRole("region", { name: "Employment classifications" });
  const periods = history.querySelectorAll("li");
  expect(periods).toHaveLength(3);
  expect(periods[0]).toHaveTextContent(/^Previous · Intern · From May 1, 2026 through Dec 7, 2026$/);
  expect(periods[1]).toHaveTextContent(/^Current · Probationary · From Dec 8, 2026 through Dec 31, 2026$/);
  expect(periods[2]).toHaveTextContent(/^Scheduled · Regular · From Jan 1, 2027$/);
});

it("presents the legacy absence state without a correction or onboarding action", async () => {
  fetchApi.mockResolvedValue(json({ record: null, requests: [], next_cursor: null }));
  render(<EmployeeOfficialRecord />);
  expect(await screen.findByText(/No official HR record is linked/)).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: /request a legal-name correction/i })).not.toBeInTheDocument();
});

it("submits only the reviewed revision and name fields and shows a pending decision", async () => {
  let submitted = false;
  fetchApi.mockImplementation(async (path, options) => {
    if (path === self + "/corrections") {
      expect(JSON.parse(String(options?.body))).toEqual({ revision_id: 1, proposed });
      submitted = true;
      return json(correction, 201);
    }
    return json({ record, requests: submitted ? [correction] : [], next_cursor: null });
  });
  const user = userEvent.setup();
  render(<EmployeeOfficialRecord />);
  await user.click(await screen.findByRole("button", { name: "Request a legal-name correction" }));
  await user.clear(screen.getByLabelText("Full legal name"));
  await user.type(screen.getByLabelText("Full legal name"), proposed.full_legal_name);
  await user.click(screen.getByRole("button", { name: "Submit correction request" }));
  expect(await screen.findByText(/Pending.*Submitted/)).toBeInTheDocument();
  expect(screen.getByText(oldName.full_legal_name)).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: /request a legal-name correction/i })).not.toBeInTheDocument();
});

it("does not approve stale requests and refreshes the queue after a version conflict", async () => {
  vi.spyOn(window, "confirm").mockReturnValue(true);
  let conflicted = false;
  fetchApi.mockImplementation(async (path, options) => {
    if (path === queue + "/2/decision") {
      expect(JSON.parse(String(options?.body))).toEqual({ decision: "approved", personnel_version: 4 });
      conflicted = true;
      return json({ detail: "Record changed. Reload and try again." }, 409);
    }
    return json({ records: [{ ...correction, display_name: "Synthetic Subject", current: oldName,
      current_revision_id: conflicted ? 3 : 1, personnel_version: conflicted ? 5 : 4, stale: conflicted }], next_cursor: null });
  });
  const user = userEvent.setup();
  render(<HRCorrectionQueue />);
  await user.click(await screen.findByText(/Synthetic Subject/));
  await user.click(screen.getByRole("button", { name: "Approve correction" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("Record changed");
  await user.click(await screen.findByText(/Synthetic Subject/));
  expect(screen.getByRole("button", { name: "Approve correction" })).toBeDisabled();
  expect(screen.getByRole("button", { name: "Reject correction" })).toBeEnabled();
  expect(fetchApi.mock.calls.filter(([, options]) => options?.method === "POST")).toHaveLength(1);
});
