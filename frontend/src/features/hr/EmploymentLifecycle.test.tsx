import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, it, vi } from "vitest";
import { authFetch } from "../../api/authFetch";
import EmploymentLifecycle from "./EmploymentLifecycle";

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
      status: commenced ? "active" : "pre_employment", ...(commenced ? { employee_number: "EMP-000014" } : {}) });
  });
  const user = userEvent.setup();
  render(<EmploymentLifecycle id="9" departments={departments} titles={titles} />);
  await user.click(await screen.findByRole("button", { name: "Commence employment" }));
  expect(screen.queryByText(/employee number/i)).not.toBeInTheDocument();
  await user.type(screen.getByLabelText("Effective date"), asOf);
  await user.selectOptions(screen.getByLabelText("Employment department"), "1");
  await user.selectOptions(screen.getByLabelText("Employment job title"), "2");
  await user.selectOptions(screen.getByLabelText("Classification"), "REGULAR");
  await user.click(screen.getAllByRole("button", { name: "Commence employment" }).at(-1)!);
  expect(await screen.findByText("EMP-000014")).toBeInTheDocument();
});

it("labels the last employed day and the exclusive end of a placement", async () => {
  fetchApi.mockImplementation(async path => {
    if (path.includes("kind=episodes")) return json({
      records: [{ id: 1, starts_on: "2026-01-01", ends_before: "2026-04-01" }], next_cursor: null,
    });
    if (path.includes("kind=placements")) return json({
      records: [{ id: 2, department_name: "Engineering", job_title: "Engineer",
        effective_on: "2026-03-01", ends_before: "2026-04-01" }], next_cursor: null,
    });
    return json({ as_of: asOf, version: "current-version", status: "separated",
      episode: { id: 1, starts_on: "2026-01-01", ends_before: "2026-04-01" }, placement: null });
  });
  render(<EmploymentLifecycle id="9" departments={departments} titles={titles} />);
  expect(await screen.findByText(/Last employed day 2026-03-31/)).toBeInTheDocument();
  expect(screen.getByText(/First day no longer employed 2026-04-01/)).toBeInTheDocument();
  await userEvent.selectOptions(screen.getByLabelText("History view"), "placements");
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
  expect(screen.queryByRole("button", { name: "Separate employment" })).not.toBeInTheDocument();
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
    return json({ as_of: asOf, version: "initial-version", status: "pre_employment", episode: null, placement: null });
  });
  const user = userEvent.setup();
  render(<EmploymentLifecycle id="9" departments={departments} titles={titles} />);
  await user.click(await screen.findByRole("button", { name: "Commence employment" }));
  const submit = screen.getAllByRole("button", { name: "Commence employment" }).at(-1)!;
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

it("does not expose employment actions for a scoped denial", async () => {
  fetchApi.mockImplementation(async () => json({ detail: "Record not found." }, 404));
  render(<EmploymentLifecycle id="9" departments={departments} titles={titles} />);
  expect(await screen.findByRole("alert")).toHaveTextContent("Record not found.");
  expect(screen.queryByRole("button", { name: "Commence employment" })).not.toBeInTheDocument();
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
  await user.type(screen.getByLabelText("Corrected commencement date"), "2026-11-29");
  await user.selectOptions(screen.getByLabelText("Placement department"), "1");
  await user.selectOptions(screen.getByLabelText("Placement job title"), "2");
  await user.type(screen.getByLabelText("Initial placement effective date"), "2026-11-29");
  await user.type(screen.getByLabelText("Correction reason"), "Verified source record.");
  await user.click(screen.getByRole("button", { name: "Save historical correction" }));
  expect(fetchApi.mock.calls.some(([, options]) => options?.method === "POST")).toBe(false);
  await user.click(screen.getByLabelText("I verified the initial organizational placement."));
  await user.click(screen.getByRole("button", { name: "Save historical correction" }));
  expect(await screen.findByText("Historical correction saved.")).toBeInTheDocument();
});

it("confirms the versioned employment cutover separately from linking", async () => {
  vi.spyOn(window, "confirm").mockReturnValueOnce(false).mockReturnValueOnce(true);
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
  expect(reconciled).toBe(false);
  await user.click(action);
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
  await user.click(await screen.findByRole("button", { name: "Change placement" }));
  await screen.findByRole("option", { name: "Platform" });
  expect(screen.getByLabelText("Employment unit")).toHaveValue("7");
  await user.type(screen.getByLabelText("Effective date"), asOf);
  await user.selectOptions(screen.getByLabelText("Employment job title"), "3");
  await user.click(screen.getAllByRole("button", { name: "Change placement" }).at(-1)!);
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
