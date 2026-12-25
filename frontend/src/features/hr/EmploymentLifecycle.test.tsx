import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, it, vi } from "vitest";
import { authFetch } from "../../api/authFetch";
import EmploymentLifecycle from "./EmploymentLifecycle";
import { MemoryRouter } from "react-router-dom";

vi.mock("../../api/authFetch", () => ({ authFetch: vi.fn() }));
const fetchApi = vi.mocked(authFetch);
const departments = [{ id: 1, name: "Engineering" }];
const titles = [{ id: 2, name: "Engineer" }];
const endpoint = "/hr/personnel/9/employment";
const asOf = "2026-12-04";
function json(value: unknown, status = 200) {
  return new Response(JSON.stringify(value), { status });
}
afterEach(() => { vi.restoreAllMocks(); fetchApi.mockReset(); });

it("blocks separation with reporting dependencies and links to the authorized employee",async()=>{
  const user=userEvent.setup();
  fetchApi.mockImplementation(async path=>{
    if(path.includes("separation-dependencies")) return json({blocked:true,restricted_dependencies:true,dependencies:[{
      assignment_id:7,episode_id:8,personnel_id:12,employee_name:"Dependent Person",effective_on:"2026-12-01",ends_before:null,
    }]});
    if(path.includes("/history?")) return json({records:[],next_cursor:null});
    return json({as_of:asOf,version:"reviewed",status:"active",employment_access_available:true,
      episode:{id:4,starts_on:"2026-12-01",ends_before:null}});
  });
  render(<MemoryRouter><EmploymentLifecycle id="9" departments={departments} titles={titles}/></MemoryRouter>);
  await user.click(await screen.findByRole("button",{name:"End employment"}));
  await user.type(screen.getByLabelText("First day no longer employed"),"2026-12-05");
  expect(await screen.findByRole("link",{name:"Dependent Person"})).toHaveAttribute("href","/hr?section=employment&id=12");
  expect(screen.getByText("Additional dependencies require another scoped HR actor.")).toBeInTheDocument();
  expect(screen.getAllByRole("button",{name:"End employment"}).at(-1)).toBeDisabled();
});

function reportingPage(canAssign = true) {
  return {
    version: "reporting-version", as_of: asOf, earliest_effective_on: asOf, ends_before: null,
    can_assign: canAssign, current: { id: 1, reporting_manager_id: 6, manager_name: "Previous manager",
      effective_on: "2026-12-01", ends_before: null, recorded_by: 10, recorded_at: "2026-12-01T00:00:00Z",
      reason: "Verified reporting relationship" },
    records: [{ id: 1, reporting_manager_id: 6, manager_name: "Previous manager",
      effective_on: "2026-12-01", ends_before: null, recorded_by: 10, recorded_at: "2026-12-01T00:00:00Z",
      reason: "Verified reporting relationship" }],
    managers: [{ id: 7, name: "Eligible manager" }], next_cursor: null, next_manager_cursor: null,
  };
}

it("renders reporting history and submits a prospective assignment with its reviewed version", async () => {
  const user = userEvent.setup();
  vi.spyOn(window, "confirm").mockReturnValue(true);
  fetchApi.mockImplementation(async (path, options) => {
    if (options?.method === "POST") {
      expect(path).toBe(endpoint + "/4/reporting");
      expect(JSON.parse(String(options.body))).toEqual({
        version: "reporting-version", effective_on: asOf, reporting_manager_id: 7, reason: "Verified manager change",
      });
      return json({ episode_id: 4, version: "next" }, 201);
    }
    if (path.includes("/reporting?")) return json(reportingPage());
    if (path.includes("/history?")) return json({ records: [], next_cursor: null });
    return json({ as_of: asOf, version: "reviewed", status: "active", reporting_available: true,
      episode: { id: 4, starts_on: "2026-12-01", ends_before: null, classification: "REGULAR" } });
  });
  render(<EmploymentLifecycle id="9" departments={departments} titles={titles} />);
  expect(await screen.findByText("Verified reporting relationship")).toBeInTheDocument();
  await user.click(screen.getByText("Change reporting manager"));
  expect(screen.getByLabelText("Reporting effective date")).toHaveAttribute("min", asOf);
  await user.selectOptions(screen.getByLabelText("Reporting manager", { exact: true }), "7");
  await user.type(screen.getByLabelText("Reporting justification"), "Verified manager change");
  await user.click(screen.getByRole("button", { name: "Save reporting assignment" }));
  expect(await screen.findByText("Reporting assignment saved.")).toBeInTheDocument();
});

it("displays invalid manager errors and clears stale reporting selections after conflict", async () => {
  const user = userEvent.setup();
  vi.spyOn(window, "confirm").mockReturnValue(true);
  let attempt = 0;
  fetchApi.mockImplementation(async (path, options) => {
    if (options?.method === "POST") {
      return ++attempt === 1 ? json({ detail: { message: "Manager is no longer eligible." } }, 422)
        : json({ detail: { message: "Reporting record changed." } }, 409);
    }
    if (path.includes("/reporting?")) return json(reportingPage());
    if (path.includes("/history?")) return json({ records: [], next_cursor: null });
    return json({ as_of: asOf, version: "reviewed", status: "active", reporting_available: true,
      episode: { id: 4, starts_on: "2026-12-01", ends_before: null } });
  });
  render(<EmploymentLifecycle id="9" departments={departments} titles={titles} />);
  await user.click(await screen.findByText("Change reporting manager"));
  await user.selectOptions(await screen.findByLabelText("Reporting manager", { exact: true }), "7");
  await user.type(screen.getByLabelText("Reporting justification"), "Verified change");
  await user.click(screen.getByRole("button", { name: "Save reporting assignment" }));
  expect(await screen.findByText("Manager is no longer eligible.")).toBeInTheDocument();
  await user.click(screen.getByRole("button", { name: "Save reporting assignment" }));
  expect(await screen.findByText(/Reporting record changed/)).toBeInTheDocument();
  await user.click(await screen.findByText("Change reporting manager"));
  expect(await screen.findByLabelText("Reporting manager", { exact: true })).toHaveValue("");
});

it("keeps historical reporting records read-only when assignment is unauthorized", async () => {
  fetchApi.mockImplementation(async path => {
    if (path.includes("/reporting?")) return json(reportingPage(false));
    if (path.includes("/history?")) return json({ records: [], next_cursor: null });
    return json({ as_of: asOf, version: "reviewed", status: "separated", reporting_available: true,
      episode: { id: 4, starts_on: "2026-12-01", ends_before: asOf } });
  });
  render(<EmploymentLifecycle id="9" departments={departments} titles={titles} />);
  expect(await screen.findByText("Verified reporting relationship")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Save reporting assignment" })).not.toBeInTheDocument();
});

it("binds a classification correction to the reviewed episode and reloads after a conflict", async () => {
  vi.spyOn(window, "confirm").mockReturnValue(true);
  const entry = { id: 4, starts_on: "2026-12-01", classification: "REGULAR" };
  let version = "reviewed-version";
  fetchApi.mockImplementation(async (path, options) => {
    if (options?.method === "POST") {
      expect(path).toBe(endpoint + "/4/classification-correction");
      expect(JSON.parse(String(options.body))).toEqual({
        version: "reviewed-version", classification: "CONTRACTUAL", reason: "Verified contract.",
      });
      version = "new-version";
      return json({ detail: "Personnel record changed." }, 409);
    }
    if (path.includes("/history")) return json({ records: [entry], next_cursor: null });
    return json({ as_of: asOf, version, status: "active", classification_corrections_available: true });
  });
  const user = userEvent.setup();
  render(<EmploymentLifecycle id="9" />);
  await user.click(await screen.findByRole("button", { name: "Correct classification" }));
  expect(screen.getByRole("heading", { name: "Correct classification" })).toHaveFocus();
  await user.selectOptions(screen.getByLabelText("Corrected classification"), "CONTRACTUAL");
  await user.type(screen.getByLabelText("Correction reason"), "Verified contract.");
  await user.click(screen.getByRole("button", { name: "Save historical correction" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("Review the current record");
  expect(screen.queryByLabelText("Corrected classification")).not.toBeInTheDocument();
  await user.click(await screen.findByRole("button", { name: "Correct classification" }));
  expect(screen.getByLabelText("Corrected classification")).toHaveValue("");
  expect(fetchApi.mock.calls.filter(([, options]) => options?.method === "POST")).toHaveLength(1);
});

it("shows the employee number after commencement reloads the employment summary", async () => {
  vi.spyOn(window, "confirm").mockReturnValue(true);
  let commenced = false;
  fetchApi.mockImplementation(async (path, options) => {
    if (options?.method === "POST") {
      commenced = true;
      return json({ episode_id: 1 }, 201);
    }
    if (path.includes("/history") || path.includes("/units")) return json({ records: [], next_cursor: null });
    return json({ as_of: asOf, version: commenced ? "commenced" : "intake",
      status: commenced ? "active" : "pre_employment", identity_verification_status: "verified",
      ...(commenced ? { employee_number: "EMP-000014" } : {}) });
  });
  const user = userEvent.setup();
  render(<EmploymentLifecycle id="9" departments={departments} titles={titles} />);
  await user.click(await screen.findByRole("button", { name: "Start employment" }));
  expect(screen.queryByText(/employee number/i)).not.toBeInTheDocument();
  await user.type(screen.getByLabelText("Effective date"), asOf);
  await user.selectOptions(screen.getByLabelText("Employment department"), "1");
  await user.selectOptions(screen.getByLabelText("Employment job title"), "2");
  await user.selectOptions(screen.getByLabelText("Classification"), "REGULAR");
  await user.click(screen.getAllByRole("button", { name: "Start employment" }).at(-1)!);
  expect(await screen.findByText("EMP-000014")).toBeInTheDocument();
});

it("labels the last employed day and the exclusive end of a placement", async () => {
  fetchApi.mockImplementation(async path => {
    if (path.includes("kind=episodes")) return json({
      records: [{ id: 1, starts_on: "2026-01-01", ends_before: "2026-04-01" }], next_cursor: null,
    });
    if (path.includes("kind=placements")) return json({
      records: [{ id: 3, department_name: "Engineering", job_title: "Senior Engineer",
        effective_on: "2027-01-01", ends_before: null },
      { id: 2, department_name: "Engineering", job_title: "Engineer",
        effective_on: "2026-03-01", ends_before: "2026-04-01" }], next_cursor: null,
    });
    return json({ as_of: asOf, version: "current-version", status: "separated",
      episode: { id: 1, starts_on: "2026-01-01", ends_before: "2026-04-01" }, placement: null });
  });
  render(<EmploymentLifecycle id="9" departments={departments} titles={titles} />);
  expect(await screen.findByText(/Last employed day 2026-03-31/)).toBeInTheDocument();
  expect(screen.getByText(/First day no longer employed 2026-04-01/)).toBeInTheDocument();
  await userEvent.selectOptions(screen.getByLabelText("History view"), "placements");
  expect(await screen.findByText("Scheduled for 2027-01-01")).toBeInTheDocument();
  expect(await screen.findByText("Effective from 2026-03-01 · Ends before 2026-04-01")).toBeInTheDocument();
});

it("shows scheduled employment separately and reads paginated history", async () => {
  fetchApi.mockImplementation(async path => {
    if (path.includes("before=4")) return json({ records: [], next_cursor: null });
    if (path.includes("/history")) return json({
      records: [{ id: 4, starts_on: "2027-01-02", ends_before: null, classification: "REGULAR" }], next_cursor: 4,
    });
    return json({ as_of: asOf, version: "current-version", status: "scheduled", episode: null, placement: null });
  });
  render(<EmploymentLifecycle id="9" departments={departments} titles={titles} />);
  expect(await screen.findByText("Scheduled commencement")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "End employment" })).not.toBeInTheDocument();
  await userEvent.click(await screen.findByRole("button", { name: "Next" }));
  expect(await screen.findByText("No episodes to display.")).toBeInTheDocument();
  expect(fetchApi).toHaveBeenCalledWith(endpoint + "/history?kind=episodes&before=4", expect.anything());
});

it("requires confirmation and keeps a stale commencement failure visible", async () => {
  const confirm = vi.spyOn(window, "confirm").mockReturnValueOnce(false).mockReturnValueOnce(true);
  fetchApi.mockImplementation(async (path, options) => {
    if (options?.method === "POST") {
      expect(JSON.parse(String(options.body))).toEqual({
        version: "initial-version", effective_on: asOf, department_id: 1, job_title_id: 2, unit_id: null, classification: "REGULAR",
      });
      return json({ detail: "Personnel record changed. Reload before trying again." }, 409);
    }
    if (path.includes("/history") || path.includes("/units")) return json({ records: [], next_cursor: null });
    return json({ as_of: asOf, version: "initial-version", status: "pre_employment",
      identity_verification_status: "verified", episode: null, placement: null });
  });
  const user = userEvent.setup();
  render(<EmploymentLifecycle id="9" departments={departments} titles={titles} />);
  await user.click(await screen.findByRole("button", { name: "Start employment" }));
  const submit = screen.getAllByRole("button", { name: "Start employment" }).at(-1)!;
  await user.click(submit);
  expect(confirm).not.toHaveBeenCalled();
  await user.type(screen.getByLabelText("Effective date"), asOf);
  await user.selectOptions(screen.getByLabelText("Employment department"), "1");
  await user.selectOptions(screen.getByLabelText("Employment job title"), "2");
  await user.selectOptions(screen.getByLabelText("Classification"), "REGULAR");
  await user.click(submit);
  expect(fetchApi.mock.calls.some(([, options]) => options?.method === "POST")).toBe(false);
  await user.click(submit);
  expect(await screen.findByRole("alert")).toHaveTextContent("Personnel record changed");
  expect(screen.queryByText("Employment change saved.")).not.toBeInTheDocument();
});

it.each([
  ["pre_employment", "Start employment", "unrecorded", "Record the official legal identity"],
  ["pre_employment", "Start employment", "unverified", "Verify the current legal identity revision"],
  ["pre_employment", "Start employment", "rejected", "verification was rejected"],
  ["pre_employment", "Start employment", "unavailable", "Contact an administrator"],
  ["pre_employment", "Start employment", undefined, "Contact an administrator"],
  ["separated", "Rehire", "unverified", "Verify the current legal identity revision"],
  ["separated", "Rehire", "rejected", "verification was rejected"],
])("blocks %s with %s when verification is %s", async (status, action, verification, guidance) => {
  fetchApi.mockImplementation(async path => path.includes("/history")
    ? json({ records: [], next_cursor: null })
    : json({ as_of: asOf, version: "current", status, identity_verification_status: verification }));
  const user = userEvent.setup();
  render(<EmploymentLifecycle id="9" departments={departments} titles={titles} />);
  const startButton = await screen.findByRole("button", { name: action });
  expect(startButton).toBeDisabled();
  expect(screen.getByText(/requires verified official legal identity/)).toHaveTextContent(guidance);
  expect(startButton).toHaveAccessibleDescription(expect.stringContaining(guidance));
  await user.click(startButton);
  expect(screen.queryByLabelText("Effective date")).not.toBeInTheDocument();
  expect(fetchApi.mock.calls.some(([, options]) => options?.method === "POST")).toBe(false);
});

it("allows rehire once a refresh confirms the current revision has been verified", async () => {
  let verified = false;
  vi.spyOn(window, "confirm").mockReturnValue(true);
  fetchApi.mockImplementation(async (path, options) => {
    if (options?.method === "POST") {
      expect(path).toBe(endpoint + "/rehire");
      expect(JSON.parse(String(options.body))).toMatchObject({ version: "current", classification: "REGULAR" });
      return json({}, 201);
    }
    if (path.includes("/history") || path.includes("/units")) return json({ records: [], next_cursor: null });
    return json({ as_of: asOf, version: "current", status: "separated",
      identity_verification_status: verified ? "verified" : "unverified",
      episode: { id: 4, ends_before: asOf }, placement: null });
  });
  const user = userEvent.setup();
  render(<EmploymentLifecycle id="9" departments={departments} titles={titles} />);
  expect(await screen.findByRole("button", { name: "Rehire" })).toBeDisabled();
  verified = true;
  await user.click(screen.getByRole("button", { name: "Refresh employment" }));
  await user.click(await screen.findByRole("button", { name: "Rehire" }));
  await user.type(screen.getByLabelText("Effective date"), asOf);
  await user.selectOptions(screen.getByLabelText("Employment department"), "1");
  await user.selectOptions(screen.getByLabelText("Employment job title"), "2");
  await user.selectOptions(screen.getByLabelText("Classification"), "REGULAR");
  await user.click(screen.getAllByRole("button", { name: "Rehire" }).at(-1)!);
  expect(await screen.findByText("Employment change saved.")).toBeInTheDocument();
});

it("shows the structured requirement error and blocks a retry after verification changes concurrently", async () => {
  vi.spyOn(window, "confirm").mockReturnValue(true);
  let verified = true;
  fetchApi.mockImplementation(async (path, options) => {
    if (options?.method === "POST") {
      verified = false;
      return json({ detail: {
        code: "official_identity_verification_required",
        message: "Verify the current official legal identity before commencing employment.",
      } }, 409);
    }
    if (path.includes("/history") || path.includes("/units")) return json({ records: [], next_cursor: null });
    return json({ as_of: asOf, version: "current", status: "pre_employment",
      identity_verification_status: verified ? "verified" : "unverified", episode: null, placement: null });
  });
  const user = userEvent.setup();
  render(<EmploymentLifecycle id="9" departments={departments} titles={titles} />);
  await user.click(await screen.findByRole("button", { name: "Start employment" }));
  await user.type(screen.getByLabelText("Effective date"), asOf);
  await user.selectOptions(screen.getByLabelText("Employment department"), "1");
  await user.selectOptions(screen.getByLabelText("Employment job title"), "2");
  await user.selectOptions(screen.getByLabelText("Classification"), "REGULAR");
  await user.click(screen.getAllByRole("button", { name: "Start employment" }).at(-1)!);
  expect(await screen.findByRole("alert")).toHaveTextContent("Verify the current official legal identity before commencing employment.");
  expect(await screen.findByRole("button", { name: "Start employment" })).toBeDisabled();
  expect(screen.queryByLabelText("Effective date")).not.toBeInTheDocument();
  expect(fetchApi.mock.calls.filter(([, options]) => options?.method === "POST")).toHaveLength(1);
});

it("does not expose employment actions for a scoped denial", async () => {
  fetchApi.mockImplementation(async () => json({ detail: "Record not found." }, 404));
  render(<EmploymentLifecycle id="9" departments={departments} titles={titles} />);
  expect(await screen.findByRole("alert")).toHaveTextContent("Record not found.");
  expect(screen.queryByRole("button", { name: "Start employment" })).not.toBeInTheDocument();
});

it("repairs a missing initial placement without editing the employment date", async () => {
  vi.spyOn(window, "confirm").mockReturnValue(true);
  fetchApi.mockImplementation(async (path, options) => {
    if (path.endsWith("/4/initial-placement-correction")) {
      expect(JSON.parse(String(options?.body))).toEqual({
        version: "current-version", reason: "Original placement verified.", effective_on: "2026-12-01",
        department_id: 1, unit_id: null, job_title_id: 2,
      });
      return json({ episode_id: 4, version: "next-version" }, 201);
    }
    if (path.includes("/history")) return json({
      records: [{ id: 4, starts_on: "2026-12-01", initial_placement_missing: true }], next_cursor: null,
    });
    if (path.includes("/units")) return json({ records: [], next_cursor: null });
    return json({ as_of: asOf, version: "current-version", status: "active", historical_corrections_available: true });
  });
  const user = userEvent.setup();
  render(<EmploymentLifecycle id="9" departments={departments} titles={titles} />);
  await user.click(await screen.findByRole("button", { name: "Repair missing initial placement" }));
  expect(screen.getByLabelText("Corrected placement date")).toHaveAttribute("readonly");
  await user.selectOptions(screen.getByLabelText("Placement department"), "1");
  await user.selectOptions(screen.getByLabelText("Placement job title"), "2");
  await user.type(screen.getByLabelText("Correction reason"), "Original placement verified.");
  await user.click(screen.getByRole("button", { name: "Save historical correction" }));
  expect(await screen.findByText("Historical correction saved.")).toBeInTheDocument();
});

it("requires explicit initial placement confirmation when correcting commencement", async () => {
  vi.spyOn(window, "confirm").mockReturnValue(true);
  fetchApi.mockImplementation(async (path, options) => {
    if (path.endsWith("/commencement-correction")) {
      expect(JSON.parse(String(options?.body))).toEqual({
        version: "current-version", reason: "Verified source record.", effective_on: "2026-11-29",
        department_id: 1, unit_id: null, job_title_id: 2, placement_effective_on: "2026-11-29",
        placement_confirmed: true,
      });
      return json({ episode_id: 4, version: "next-version" }, 201);
    }
    if (path.includes("/history")) return json({
      records: [{ id: 4, starts_on: "2026-12-01", ends_before: null, classification: "REGULAR" }], next_cursor: null,
    });
    if (path.includes("/units")) return json({ records: [], next_cursor: null });
    return json({ as_of: asOf, version: "current-version", status: "active", historical_corrections_available: true });
  });
  const user = userEvent.setup();
  render(<EmploymentLifecycle id="9" departments={departments} titles={titles} />);
  await user.click(await screen.findByRole("button", { name: "Correct commencement" }));
  await user.clear(await screen.findByLabelText("Corrected commencement date"));
  await user.type(screen.getByLabelText("Corrected commencement date"), "2026-11-29");
  await user.selectOptions(screen.getByLabelText("Placement department"), "1");
  await user.selectOptions(screen.getByLabelText("Placement job title"), "2");
  await user.clear(screen.getByLabelText("Initial placement effective date"));
  await user.type(screen.getByLabelText("Initial placement effective date"), "2026-11-29");
  await user.type(screen.getByLabelText("Correction reason"), "Verified source record.");
  await user.click(screen.getByRole("button", { name: "Save historical correction" }));
  expect(fetchApi.mock.calls.some(([, options]) => options?.method === "POST")).toBe(false);
  await user.click(screen.getByLabelText("I verified the initial organizational placement."));
  await user.click(screen.getByRole("button", { name: "Save historical correction" }));
  expect(await screen.findByText("Historical correction saved.")).toBeInTheDocument();
});

it("confirms the versioned employment cutover separately from linking", async () => {
  let reconciled = false;
  fetchApi.mockImplementation(async (path, options) => {
    if (path.endsWith("/reconcile")) {
      expect(options?.method).toBe("POST");
      expect(JSON.parse(String(options?.body))).toEqual({ version: "current-version" });
      reconciled = true;
      return json({ episode_id: 4, version: "next-version" }, 201);
    }
    if (path.includes("/history")) return json({ records: [], next_cursor: null });
    return json({ as_of: asOf, version: "current-version", status: "active",
      employment_authority: reconciled ? "hr" : "legacy", can_reconcile: !reconciled });
  });
  const user = userEvent.setup();
  render(<EmploymentLifecycle id="9" departments={departments} titles={titles} />);
  const action = await screen.findByRole("button", { name: "Confirm HR employment authority" });
  expect(screen.getByText(/Legacy employment record/)).toBeInTheDocument();
  await user.click(action);
  await user.click(screen.getByRole("button", { name: "Cancel" }));
  expect(reconciled).toBe(false);
  await user.click(action);
  await user.click(screen.getByRole("button", { name: "Use verified HR employment" }));
  expect(await screen.findByText(/Verified HR employment/)).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Confirm HR employment authority" })).not.toBeInTheDocument();
});


it("retains the current unit when changing only a job title", async () => {
  vi.spyOn(window, "confirm").mockReturnValue(true);
  fetchApi.mockImplementation(async (path, options) => {
    if (options?.method === "POST") return json({ episode_id: 4, version: "next-version" }, 201);
    if (path.includes("/units")) return json({ records: [{ id: 7, name: "Platform", is_active: true }], next_cursor: null });
    if (path.includes("/history")) return json({ records: [], next_cursor: null });
    return json({ as_of: asOf, version: "current-version", status: "active",
      episode: { id: 4, starts_on: "2026-12-01", ends_before: null },
      placement: { department_id: 1, department_name: "Engineering", unit_id: 7, unit_name: "Platform",
        job_title_id: 2, job_title: "Engineer" } });
  });
  const user = userEvent.setup();
  render(<EmploymentLifecycle id="9" departments={departments} titles={[...titles, { id: 3, name: "Engineer II" }]} />);
  await user.click(await screen.findByRole("button", { name: "Change department or position" }));
  await screen.findByRole("option", { name: "Platform" });
  expect(screen.getByLabelText("Employment unit")).toHaveValue("7");
  await user.type(screen.getByLabelText("Effective date"), asOf);
  await user.selectOptions(screen.getByLabelText("Employment job title"), "3");
  await user.click(screen.getAllByRole("button", { name: "Change department or position" }).at(-1)!);
  const post = fetchApi.mock.calls.find(([, options]) => options?.method === "POST");
  expect(JSON.parse(String(post?.[1]?.body))).toMatchObject({ department_id: 1, unit_id: 7, job_title_id: 3 });
});

it("invalidates a selected correction on refresh and restores keyboard focus on cancel", async () => {
  const consoleError = vi.spyOn(console, "error");
  let version = "reviewed";
  fetchApi.mockImplementation(async path => path.includes("/history")
    ? json({ records: [{ id: 1, starts_on: "2026-01-01",
      ends_before: version === "reviewed" ? "2026-04-01" : "2026-05-01" }], next_cursor: null })
    : json({ version, as_of: asOf, status: "separated", date_corrections_available: true }));
  const user = userEvent.setup();
  render(<EmploymentLifecycle id="9" departments={departments} titles={titles} />);
  const correction = await screen.findByRole("button", { name: "Correct separation date" });
  correction.focus();
  await user.keyboard("{Enter}");
  expect(screen.getByRole("heading", { name: "Correct separation date" })).toHaveFocus();
  await user.click(screen.getByRole("button", { name: "Cancel" }));
  expect(correction).toHaveFocus();
  await user.keyboard("{Enter}");
  await user.type(screen.getByLabelText("Correction reason"), "Previous draft");
  version = "current";
  await user.click(screen.getByRole("button", { name: "Refresh employment" }));
  expect(await screen.findByText(/Last employed day 2026-04-30/)).toBeInTheDocument();
  expect(screen.queryByLabelText("Correction reason")).not.toBeInTheDocument();
  await user.click(screen.getByRole("button", { name: "Correct separation date" }));
  expect(screen.getByLabelText("Correction reason")).toHaveValue("");
  expect(consoleError.mock.calls.flat()).not.toContain(expect.stringContaining("same key"));
  expect(fetchApi.mock.calls.some(([, options]) => options?.method === "POST")).toBe(false);
});

it("reloads after a concurrent correction and submits the new version only after renewed confirmation", async () => {
  const confirm = vi.spyOn(window, "confirm").mockReturnValue(true);
  let version = "reviewed";
  const submitted: string[] = [];
  fetchApi.mockImplementation(async (path, options) => {
    if (options?.method === "POST") {
      submitted.push(JSON.parse(String(options.body)).version);
      if (version === "reviewed") {
        version = "current";
        return json({ detail: "Personnel record changed." }, 409);
      }
      return json({}, 201);
    }
    if (path.includes("/history")) return json({ records: [{ id: 8, episode_id: 1, operation: "separated",
      actor_id: 3, separation_category: version === "reviewed" ? "resignation" : "redundancy" }], next_cursor: null });
    return json({ version, as_of: asOf, status: "separated", historical_corrections_available: true });
  });
  const user = userEvent.setup();
  render(<EmploymentLifecycle id="9" departments={departments} titles={titles} />);
  async function correct() {
    await user.click(await screen.findByRole("button", { name: "Correct separation category" }));
    await user.selectOptions(screen.getByLabelText("Corrected separation category"), "retirement");
    await user.type(screen.getByLabelText("Correction reason"), "Verified reason");
    await user.click(screen.getByRole("button", { name: "Save historical correction" }));
  }
  await user.selectOptions(await screen.findByLabelText("History view"), "events");
  await correct();
  expect(await screen.findByRole("alert")).toHaveTextContent(/review the current record/i);
  expect(screen.queryByLabelText("Correction reason")).not.toBeInTheDocument();
  expect(submitted).toEqual(["reviewed"]);
  await user.selectOptions(await screen.findByLabelText("History view"), "events");
  expect(await screen.findByText(/redundancy/)).toBeInTheDocument();
  await correct();
  expect(await screen.findByText("Historical correction saved.")).toBeInTheDocument();
  expect(submitted).toEqual(["reviewed", "current"]);
  expect(confirm).toHaveBeenCalledTimes(2);
});
