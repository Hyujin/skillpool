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
      handoff: pending ? entry : null, account_status: "no_account" });
  });
  const user = userEvent.setup();
  render(<PersonnelOnboarding id="7" version={1} onIdentityChanged={() => {}} />);
  expect(await screen.findByRole("button", { name: "Submit account handoff" })).toBeDisabled();
  await user.type(screen.getByLabelText("Verified work email"), entry.work_email);
  await user.click(screen.getByRole("checkbox", { name: /I verified/ }));
  await user.click(screen.getByRole("button", { name: "Record verification" }));
  await screen.findByText("Verified", { exact: true });
  await user.click(screen.getByRole("button", { name: "Submit account handoff" }));
  expect(await screen.findByRole("button", { name: "Cancel handoff" })).toBeInTheDocument();
  expect(screen.queryByLabelText("Activation code")).not.toBeInTheDocument();
});

it("shows a scoped denial without exposing onboarding controls", async () => {
  fetchApi.mockImplementation(async () => response({ detail: "Record not found." }, 404));
  render(<PersonnelOnboarding id="7" version={1} onIdentityChanged={() => {}} />);
  expect(await screen.findByRole("alert")).toHaveTextContent("Record not found.");
  expect(screen.queryByRole("button", { name: "Record verification" })).not.toBeInTheDocument();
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
