import { act, fireEvent, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { authFetch } from "../../api/authFetch";
import ManagerDashboard from "../../pages/ManagerDashboard";

vi.mock("../../api/authFetch", () => ({ authFetch: vi.fn() }));
const request = vi.mocked(authFetch);
const employee = { id: 1, full_name: "Manager", email: "manager@example.com", role: "manager", is_active: true };
const projectA = { id: 7, version: 1, created_by: 1, name: "Portal A", client_name: "Client", description: "Summary A",
  start_date: "2026-12-01", end_date: "2027-03-01", status: "Planning", work_arrangement: "Remote", location: null,
  skills: [{ skill_id: 5, priority: "mandatory", proficiency: "Intermediate" }],
  staffing: [{ role: "Engineer", seniority: "Senior", headcount: 1 }], critical_periods: [] };
const projectB = { ...projectA, id: 8, name: "Portal B", description: "Summary B" };
const json = (value: unknown, status = 200) => new Response(JSON.stringify(value), { status, headers: { "Content-Type": "application/json" } });
function results(id: number) {
  return { project_id: id, project_version: 1, generated_at: "2026-11-17T12:00:00Z", staffing_role: "Engineer",
    workforce_fingerprint: "a".repeat(64), criteria_fingerprint: "b".repeat(64), effective_weights: { skills: 1 }, warnings: [],
    eligible_count: 1, near_match_count: 0, near_matches: [], candidates: [{ employee_id: id * 10, display_name: `Candidate ${id}`,
      score: 90, job_title: "Engineer", office: "Taguig", seniority: "Senior", score_components: { skills: 90 },
      matched_skills: [], missing_requirements: [], scheduling_warnings: [], data_quality_flags: [],
      availability: { minimum_percent: 100, average_percent: 100, working_days: 10, approved_leave_days: 0, pending_leave_days: 0, critical_conflict_days: 0 } }] };
}
function analysis(id: number, clientTurnId?: string) {
  return { project_id: id, project_version: 1, workforce_fingerprint: "a".repeat(64), criteria_fingerprint: "b".repeat(64),
    status: "answered", client_turn_id: clientTurnId, conversation_id: `thread-${id}`,
    message_id: clientTurnId, summary: `Assessment ${id}`, details: [], suggested_next_steps: [] };
}
beforeEach(() => {
  request.mockReset();
  request.mockImplementation(async (path, options) => {
    if (path === "/manager/projects") return json([projectA, projectB]);
    if (path.endsWith("/staffing-progress")) return json({
      needed: 0, accepted: 0, pending: 0, declined: 0, remaining: 0, assignments: 0, roles: [],
    });
    if (path.endsWith("/read")) return new Response(null, { status: 204 });
    if (path === "/skills") return json([{ id: 5, name: "Python" }]);
    if (path === "/manager/projects/7/recommendations") return json(results(7));
    if (path === "/manager/projects/8/recommendations") return json(results(8));
    if (path.endsWith("/analyst/turns")) {
      const body = JSON.parse(String(options?.body));
      const id = path.includes("/7/") ? 7 : 8;
      const response = analysis(id, body.client_turn_id);
      return json(body.automatic ? { ...response, summary: `Automatic overview ${id}` } : response);
    }
    throw new Error(`Unexpected path: ${path}`);
  });
  vi.spyOn(window, "confirm").mockReturnValue(true);
});
afterEach(() => { vi.restoreAllMocks(); });
async function open() {
  render(<MemoryRouter><ManagerDashboard employee={employee} onLogout={vi.fn()} /></MemoryRouter>);
  const heading = await screen.findByRole("heading", { name: "Portal A" });
  await userEvent.click(within(heading.closest("article")!).getByRole("button", { name: "Open workspace" }));
}
const selectTab = (name: string) => userEvent.click(screen.getByRole("tab", { name }));

it("navigates scoped capacity pages, filters, and opens a daily employee timeline", async () => {
  const fallback = request.getMockImplementation()!;
  const queries: URLSearchParams[] = [];
  const openCapacity = () => userEvent.click(screen.getByRole("button", { name: "Workforce Capacity" }));
  const bucket = { start: "2026-12-01", end: "2026-12-01", working_days: 1, unknown_days: 1,
    average_remaining: null, minimum_remaining: null, average_committed: 60, average_other_committed: 20,
    approved_days: 1, pending_days: 1 };
  request.mockImplementation(async (path, options) => {
    const url = new URL(path, "http://fixture");
    if (url.pathname !== "/manager/workforce-calendar") return fallback(path, options);
    const params = url.searchParams;
    queries.push(params);
    if (params.get("role") === "Invalid") return json({ detail: "Capacity unavailable" }, 503);
    const detail = params.has("employee_id");
    const second = params.get("cursor") === "2";
    return json({
      employees: params.get("q") ? [] : [{ employee_id: second ? 3 : 2,
        employee_name: second ? "Second Employee" : "Roster Employee", job_title: "Engineer", buckets: [bucket],
        ...(detail && { assignments: [{ project_name: "Owned Project", role: "Engineer", allocation: 40,
          start: bucket.start, end: bucket.end }], warnings: ["Pending unavailability"] }) }],
      page_buckets: [bucket], next_cursor: second || detail || params.get("q") ? null : 2,
    });
  });
  await open();
  await openCapacity();
  const grid = await screen.findByRole("region", { name: "Scrollable workforce capacity grid" });
  expect(grid.tabIndex).toBe(0);
  expect(within(grid).getAllByText("Approved unavailable")).toHaveLength(2);
  expect(within(grid).getAllByText("Pending leave")).toHaveLength(2);
  expect(within(grid).getAllByText("Uncertain availability")).toHaveLength(2);
  expect(queries.at(-1)?.get("granularity")).toBe("week");
  await userEvent.click(screen.getByRole("button", { name: "Next page" }));
  await screen.findByRole("button", { name: "Second Employee" });
  await userEvent.click(screen.getByRole("button", { name: "Previous page" }));
  await userEvent.click(await screen.findByRole("button", { name: "Roster Employee" }));
  const detail = await screen.findByRole("region", { name: "Employee workload" });
  expect(queries.at(-1)?.get("employee_id")).toBe("2");
  expect(queries.at(-1)?.get("granularity")).toBe("day");
  expect(within(detail).getByText(/Owned Project/)).toBeTruthy();
  expect(within(detail).getByText("Other project commitments")).toBeTruthy();
  expect(within(detail).getByText("20%")).toBeTruthy();
  await userEvent.click(within(detail).getByRole("button", { name: "Back to workforce" }));
  await userEvent.selectOptions(screen.getByLabelText("Grouping"), "month");
  const initialStart = queries.at(-1)?.get("start");
  await userEvent.click(screen.getByRole("button", { name: "Next window" }));
  expect(queries.at(-1)?.get("granularity")).toBe("month");
  expect(queries.at(-1)?.get("start")).not.toBe(initialStart);
  await userEvent.type(screen.getByRole("searchbox", { name: "Employee name" }), "Outside");
  await userEvent.type(screen.getByLabelText("Job title"), "Engineer");
  await userEvent.click(screen.getByRole("button", { name: "Search" }));
  await screen.findByText("No roster employees match this window and search.");
  expect(queries.at(-1)?.get("q")).toBe("Outside");
  expect(queries.at(-1)?.get("role")).toBe("Engineer");
  fireEvent.change(screen.getByLabelText("Job title"), { target: { value: "Invalid" } });
  fireEvent.click(screen.getByRole("button", { name: "Search" }));
  expect(screen.getByRole("status").textContent).toContain("Loading workforce capacity");
  expect((await screen.findByRole("alert")).textContent).toContain("Capacity unavailable");
});

it("clears stale free capacity while switching to unknown and non-working periods", async () => {
  const fallback = request.getMockImplementation()!;
  const known = { start: "2026-12-01", end: "2026-12-01", working_days: 1, unknown_days: 0,
    average_remaining: 75, minimum_remaining: 75, average_committed: 25, average_other_committed: 0,
    approved_days: 0, pending_days: 0 };
  const unknown = { ...known, start: "2026-12-02", end: "2026-12-02", unknown_days: 1,
    average_remaining: null, minimum_remaining: null };
  const weekend = { ...unknown, start: "2026-12-05", end: "2026-12-05", working_days: 0, unknown_days: 0,
    average_committed: null, average_other_committed: null };
  const calendar = (buckets: unknown[]) => json({ employees: [{ employee_id: 2,
    employee_name: "Roster Employee", buckets }], page_buckets: buckets, next_cursor: null });
  let firstWindow = true;
  let finishNextWindow!: (response: Response) => void;
  const nextWindow = new Promise<Response>(resolve => { finishNextWindow = resolve; });
  request.mockImplementation(async (path, options) => {
    if (!path.startsWith("/manager/workforce-calendar?")) return fallback(path, options);
    if (!firstWindow) return nextWindow;
    firstWindow = false;
    return calendar([known]);
  });
  await open();
  await userEvent.click(screen.getByRole("button", { name: "Workforce Capacity" }));
  expect(await screen.findAllByText("75%")).toHaveLength(4);
  await userEvent.click(screen.getByRole("button", { name: "Next window" }));
  expect(screen.getByRole("status")).toHaveTextContent("Loading workforce capacity");
  expect(screen.queryByText("75%")).toBeNull();
  await act(async () => finishNextWindow(calendar([unknown, weekend])));
  const grid = await screen.findByRole("region", { name: "Scrollable workforce capacity grid" });
  expect(within(grid).getAllByText("Unavailable")).toHaveLength(4);
  expect(within(grid).getAllByText("No working days")).toHaveLength(2);
  expect(within(grid).queryAllByText(/^\d+(?:\.\d+)?%$/).map(value => value.textContent)).toEqual(["25%", "25%"]);
});

it("shows aggregate workforce reports and refreshes them when the date window changes", async () => {
  const fallback = request.getMockImplementation()!;
  const start = "2027-03-01";
  const end = "2027-03-05";
  const report = {
    start, end, timezone: "Asia/Manila", roster_count: 3, without_recorded_skills: 1,
    skills: [{ skill: "Python", employees: 2 }], certification: { within_recorded_dates: 1, uncertain: 1, no_records: 1 },
    summary: { working_days: 15, average_committed: 45, average_remaining: null },
    capacity: [{ start, end, working_days: 15, average_committed: 45, average_remaining: null,
      minimum_remaining: null, unknown_days: 5 }],
    incomplete_plans: 1, demand_available: true, supply_available: true,
    demand: [{ skill: "Python", planned_positions: 4, available_holders: 1, unverified_holders: 1 }],
  };
  let attempts = 0;
  request.mockImplementation(async (path, options) => {
    if (!path.startsWith("/manager/workforce-analytics?")) return fallback(path, options);
    if (++attempts === 1) return json(report);
    const params = new URL(path, "http://fixture").searchParams;
    expect(params.get("start")).toBe(start);
    if (attempts === 2) return json({ detail: "Analytics unavailable" }, 503);
    if (params.has("project_id")) return json({ ...report, roster_count: 0, skills: [],
      demand: [{ ...report.demand[0], available_holders: null, unverified_holders: null }],
      summary: { working_days: 0, average_committed: null, average_remaining: null } });
    return json({ ...report, roster_count: 0, skills: [], demand: [], demand_available: false, incomplete_plans: 0 });
  });
  await open();
  await userEvent.click(screen.getByRole("button", { name: "Analytics" }));
  const panel = within(screen.getByRole("region", { name: "Workforce Analytics" }));
  const capacity = await panel.findByRole("table", { name: "Weekly utilization and capacity" });
  expect(within(capacity).getByText("45%")).toBeVisible();
  expect(within(capacity).getAllByText("Unavailable")).toHaveLength(2);
  expect(panel.getByRole("table", { name: "Recorded skills" })).toHaveTextContent("Python");
  expect(panel.getByRole("table", { name: "Skill demand and roster supply" })).toHaveTextContent("Python");
  expect(panel.getByText("1 of 3")).toBeVisible();
  expect(panel.getByRole("combobox", { name: "Project" })).toHaveValue("");
  expect(panel.getByRole("option", { name: /Portal A/ })).toHaveValue("7");
  expect(panel.getByRole("button", { name: "30 days" })).toHaveAttribute("aria-pressed", "true");
  await userEvent.click(panel.getByRole("button", { name: "Custom" }));
  fireEvent.change(panel.getByLabelText("Start date"), { target: { value: start } });
  fireEvent.change(panel.getByLabelText("End date"), { target: { value: "2027-02-28" } });
  expect(panel.getByText("End date must be on or after start date.")).toBeVisible();
  fireEvent.change(panel.getByLabelText("End date"), { target: { value: "2027-07-01" } });
  expect(panel.getByText("Choose a range of 92 days or fewer.")).toBeVisible();
  expect(panel.getByRole("button", { name: "Apply dates" })).toBeDisabled();
  expect(attempts).toBe(1);
  fireEvent.change(panel.getByLabelText("End date"), { target: { value: end } });
  fireEvent.click(panel.getByRole("button", { name: "Apply dates" }));
  expect(panel.getByRole("status")).toHaveTextContent("Loading workforce analytics");
  expect(panel.queryAllByText("45%")).toHaveLength(0);
  expect(await panel.findByRole("alert")).toHaveTextContent("Analytics unavailable");
  await userEvent.click(panel.getByRole("button", { name: "Retry" }));
  expect(await panel.findByText("No active owned-project roster overlaps this window.")).toBeVisible();
  expect(panel.getByText("Historical staffing plans are unavailable.")).toBeVisible();
  expect(panel.getByText("Certification coverage is unavailable for an empty roster.")).toBeVisible();
  await userEvent.selectOptions(panel.getByRole("combobox", { name: "Project" }), "7");
  expect(request.mock.calls.at(-1)?.[0]).toContain("project_id=7");
  expect(await panel.findByText(/Saved project plans can still show demand/)).toBeVisible();
  expect(within(panel.getByRole("table", { name: "Skill demand and roster supply" })).getAllByText("Unavailable")).toHaveLength(2);
});

const mutations = () => request.mock.calls.filter(([, options]) => (options?.method === "POST" || options?.method === "PUT")
  && !JSON.parse(String(options.body ?? "{}")).automatic);
async function ask(question = "Who is the closest match?") {
  fireEvent.change(screen.getByLabelText("Ask about staffing"), { target: { value: question } });
  await userEvent.click(screen.getByRole("button", { name: "Send" }));
}

it("opens a selected-project workspace without disconnected panels or new GET endpoints", async () => {
  await open();
  expect(screen.getByRole("region", { name: "Project workspace" })).toBeInTheDocument();
  expect(screen.getByRole("heading", { name: "Portal A" })).toBeInTheDocument();
  expect(screen.queryByRole("heading", { name: "Portal B" })).not.toBeInTheDocument();
  expect(screen.getByRole("tab", { name: "Overview" })).toHaveAttribute("aria-selected", "true");
  await selectTab("Requirements");
  expect(screen.getByRole("heading", { name: "Saved requirements" })).toBeInTheDocument();
  expect(screen.queryByRole("tab", { name: "AI Analyst" })).not.toBeInTheDocument();
  await selectTab("Staffing");
  expect(screen.getByText(/Generate staffing recommendations first/)).toBeVisible();
  expect(screen.getByRole("button", { name: "Find Suitable Employees" })).toBeEnabled();
  expect(mutations()).toHaveLength(0);
  expect(request.mock.calls.map(([path]) => path)).toEqual(["/manager/projects", "/skills"]);
});

it("preserves recommendation and Gemma results across every section", async () => {
  await open(); await selectTab("Staffing");
  await userEvent.click(screen.getByRole("button", { name: "Find Suitable Employees" }));
  expect(await screen.findByRole("heading", { name: /Candidate 7/ })).toBeInTheDocument();
  await selectTab("Overview"); await selectTab("Requirements"); await selectTab("Staffing");
  expect(screen.getByRole("heading", { name: /Candidate 7/ })).toBeInTheDocument();
  expect(mutations()).toHaveLength(1);
  expect(mutations()).toHaveLength(1);
  await ask();
  expect(await screen.findByText("Assessment 7")).toBeVisible();
  await selectTab("Overview"); await selectTab("Staffing");
  expect(screen.getByText("Assessment 7")).toBeVisible();
  expect(mutations()).toHaveLength(2);
  const first = JSON.parse(String(mutations()[1][1]?.body));
  screen.getByRole("button", { name: "Reply" }).focus();
  await userEvent.keyboard("{Enter}");
  expect(screen.getByLabelText("Ask about staffing")).toHaveFocus();
  await ask("What skills are missing?");
  expect(await screen.findAllByText("Assessment 7")).toHaveLength(2);
  const timeline = screen.getByRole("log", { name: "Staffing conversation" });
  expect(timeline).toHaveAttribute("tabindex", "0");
  expect(within(timeline).getAllByRole("article").map(article => article.querySelector("p")?.textContent)).toEqual([
    "Who is the closest match?", "Assessment 7", "What skills are missing?", "Assessment 7",
  ]);
  expect(screen.queryByText(/Conversation history/)).not.toBeInTheDocument();
  expect(screen.getByLabelText("Ask about staffing")).toBeVisible();
  expect(JSON.parse(String(mutations()[2][1]?.body))).toMatchObject({
    conversation_id: "thread-7", reply_to_message_id: first.client_turn_id,
  });
});

it("preserves scroll position and messages through a failed send and retry", async () => {
  await open(); await selectTab("Staffing");
  await userEvent.click(screen.getByRole("button", { name: "Find Suitable Employees" }));
  await screen.findByRole("heading", { name: /Candidate 7/ });
  await ask("First question");
  const timeline = await screen.findByRole("log", { name: "Staffing conversation" });
  Object.defineProperties(timeline, {
    scrollHeight: { value: 500, configurable: true },
    clientHeight: { value: 200, configurable: true },
  });
  timeline.scrollTop = 60;
  fireEvent.scroll(timeline);
  const respond = request.getMockImplementation()!;
  request.mockImplementationOnce(async () => { throw new Error("Offline"); });
  await ask("Retry this question");
  expect(await screen.findByRole("alert")).toHaveTextContent("Could not send");
  expect(within(timeline).getByText("First question")).toBeVisible();
  await userEvent.click(screen.getByRole("button", { name: "Send" }));
  await within(timeline).findByText("Retry this question");
  expect(timeline.scrollTop).toBe(60);
  const turns = mutations().filter(([path]) => path.endsWith("/analyst/turns"));
  expect(JSON.parse(String(turns.at(-1)?.[1]?.body)).client_turn_id).toBe(
    JSON.parse(String(turns.at(-2)?.[1]?.body)).client_turn_id);
  request.mockImplementation(respond);
  timeline.scrollTop = 290;
  fireEvent.scroll(timeline);
  await ask("Newest question");
  await within(timeline).findByText("Newest question");
  expect(timeline.scrollTop).toBe(500);
  expect(timeline.querySelectorAll(".analyst-transcript, .analyst-latest-message")).toHaveLength(0);
});

it("continues the same draft and disables replies to the previous segment", async () => {
  const respond = request.getMockImplementation()!;
  request.mockImplementation(async (path, options) => {
    const body = JSON.parse(String(options?.body ?? "{}"));
    if (path.endsWith("/analyst/turns") && body.question === "Continue the comparison") {
      if (!body.continue_at_limit) return json({ detail: { code: "conversation_limit_reached", message: "Limit reached" } }, 410);
      return json({ ...analysis(7, body.client_turn_id), conversation_id: "successor",
        continued_from_conversation_id: "thread-7", summary: "Continued result" });
    }
    if (path.endsWith("/analyst/turns") && body.conversation_id === "successor") {
      return json({ ...analysis(7, body.client_turn_id), conversation_id: "successor", summary: "Successor reply" });
    }
    return respond(path, options);
  });
  await open(); await selectTab("Staffing");
  await userEvent.click(screen.getByRole("button", { name: "Find Suitable Employees" }));
  await screen.findByRole("heading", { name: /Candidate 7/ });
  await ask();
  await screen.findByText("Assessment 7");
  await userEvent.click(screen.getByRole("button", { name: "Reply" }));
  await ask("Continue the comparison");
  expect(await screen.findByRole("button", { name: "Continue with context" })).toBeEnabled();
  expect(screen.getByLabelText("Ask about staffing")).toHaveValue("Continue the comparison");
  await userEvent.click(screen.getByRole("button", { name: "Continue with context" }));
  await screen.findByText("Continued result");
  expect(screen.getByRole("separator", { name: "Conversation continued with context" })).toBeVisible();
  const [oldReply, newReply] = screen.getAllByRole("button", { name: "Reply" });
  expect(oldReply).toBeDisabled();
  expect(screen.getAllByRole("button", { name: "Copy" })[0]).toBeEnabled();
  const turns = mutations().filter(([path]) => path.endsWith("/analyst/turns"));
  const rejected = JSON.parse(String(turns[1][1]?.body));
  const continued = JSON.parse(String(turns[2][1]?.body));
  expect(continued).toEqual({ ...rejected, continue_at_limit: true });
  await userEvent.click(newReply);
  await ask("What about the second candidate?");
  await screen.findByText("Successor reply");
  expect(JSON.parse(String(mutations().at(-1)?.[1]?.body))).toMatchObject({
    conversation_id: "successor", reply_to_message_id: continued.client_turn_id,
  });
});

it("retains the draft when the source expires during continuation", async () => {
  const respond = request.getMockImplementation()!;
  request.mockImplementation(async (path, options) => {
    const body = JSON.parse(String(options?.body ?? "{}"));
    if (path.endsWith("/analyst/turns") && body.question === "Keep my draft" && body.conversation_id) {
      return json({ detail: { code: body.continue_at_limit ? "conversation_expired" : "conversation_limit_reached",
        message: body.continue_at_limit ? "Source expired" : "Limit reached" } }, 410);
    }
    return respond(path, options);
  });
  await open(); await selectTab("Staffing");
  await userEvent.click(screen.getByRole("button", { name: "Find Suitable Employees" }));
  await screen.findByRole("heading", { name: /Candidate 7/ });
  await ask();
  await screen.findByText("Assessment 7");
  await ask("Keep my draft");
  await userEvent.click(await screen.findByRole("button", { name: "Continue with context" }));
  await screen.findByText("Source expired");
  expect(screen.queryByRole("button", { name: "Continue with context" })).not.toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Start fresh" }));
  expect(screen.getByLabelText("Ask about staffing")).toHaveValue("Keep my draft");
  expect(screen.getByRole("button", { name: "Send" })).toBeEnabled();
  expect(screen.getByRole("button", { name: "Reply" })).toBeDisabled();
});

it.each([false, true])("retries a durable storage outage with the same draft and client turn (continuation: %s)", async (continuing) => {
  const respond = request.getMockImplementation()!;
  const attempts: Record<string, unknown>[] = [];
  request.mockImplementation(async (path, options) => {
    const body = JSON.parse(String(options?.body ?? "{}"));
    if (!path.endsWith("/analyst/turns") || body.question !== "Keep this question") return respond(path, options);
    if (continuing && !body.continue_at_limit) {
      return json({ detail: { code: "conversation_limit_reached", message: "Limit reached" } }, 410);
    }
    attempts.push(body);
    if (attempts.length === 1) {
      return json({ detail: { code: "conversation_store_unavailable", message: "Storage unavailable" } }, 503);
    }
    return json({ ...analysis(7, body.client_turn_id), summary: "Recovered answer",
      ...(continuing ? { conversation_id: "successor", continued_from_conversation_id: "thread-7" } : {}),
    });
  });
  await open(); await selectTab("Staffing");
  await userEvent.click(screen.getByRole("button", { name: "Find Suitable Employees" }));
  await screen.findByRole("heading", { name: /Candidate 7/ });
  await ask();
  await screen.findByText("Assessment 7");
  await ask("Keep this question");
  if (continuing) await userEvent.click(await screen.findByRole("button", { name: "Continue with context" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("Your draft is still here");
  expect(screen.getByLabelText("Ask about staffing")).toHaveValue("Keep this question");
  expect(screen.getByText("Assessment 7")).toBeVisible();
  await userEvent.click(screen.getByRole("button", { name: "Retry question" }));
  expect(await screen.findByText("Recovered answer")).toBeVisible();
  expect(attempts).toHaveLength(2);
  expect(attempts[1]).toEqual(attempts[0]);
  expect(screen.getByLabelText("Ask about staffing")).toHaveValue("");
});

it("ignores a late continuation after switching projects", async () => {
  const respond = request.getMockImplementation()!;
  let finish!: () => void;
  request.mockImplementation(async (path, options) => {
    const body = JSON.parse(String(options?.body ?? "{}"));
    if (path.endsWith("/analyst/turns") && body.question === "Roll this over") {
      if (!body.continue_at_limit) return json({ detail: { code: "conversation_limit_reached", message: "Limit reached" } }, 410);
      return new Promise(resolve => { finish = () => resolve(json({
        ...analysis(7, body.client_turn_id), conversation_id: "late-successor",
        continued_from_conversation_id: "thread-7", summary: "Late continuation from project 7",
      })); });
    }
    return respond(path, options);
  });
  await open(); await selectTab("Staffing");
  await userEvent.click(screen.getByRole("button", { name: "Find Suitable Employees" }));
  await screen.findByRole("heading", { name: /Candidate 7/ });
  await ask();
  await screen.findByText("Assessment 7");
  await ask("Roll this over");
  await userEvent.click(await screen.findByRole("button", { name: "Continue with context" }));
  const signal = request.mock.calls.at(-1)?.[1]?.signal;
  await userEvent.selectOptions(screen.getByLabelText("Selected project"), "8");
  expect(signal?.aborted).toBe(true);
  await selectTab("Staffing"); await userEvent.click(screen.getByRole("button", { name: "Find Suitable Employees" }));
  await screen.findByRole("heading", { name: /Candidate 8/ });
  await act(async () => finish());
  expect(screen.queryByText("Late continuation from project 7")).not.toBeInTheDocument();
  expect(screen.queryByRole("separator", { name: "Conversation continued with context" })).not.toBeInTheDocument();
});

it("preserves a dirty draft on tab changes and declining project selection", async () => {
  await open(); await userEvent.click(screen.getByRole("button", { name: "View & edit" }));
  await userEvent.type(screen.getByLabelText("Project name"), " revised");
  await selectTab("Overview"); await selectTab("Requirements");
  expect(screen.getByLabelText("Project name")).toHaveValue("Portal A revised");
  expect(window.confirm).not.toHaveBeenCalled();
  vi.mocked(window.confirm).mockReturnValue(false);
  await userEvent.selectOptions(screen.getByLabelText("Selected project"), "8");
  expect(screen.getByLabelText("Selected project")).toHaveValue("7");
  expect(screen.getByLabelText("Project name")).toHaveValue("Portal A revised");
  expect(mutations()).toHaveLength(0);
  vi.mocked(window.confirm).mockReturnValue(true);
  await userEvent.selectOptions(screen.getByLabelText("Selected project"), "8");
  await userEvent.click(screen.getByRole("button", { name: "View & edit" }));
  expect(screen.getByLabelText("Project name")).toHaveValue("Portal B");
  expect(screen.getByRole("tab", { name: "Requirements" })).toHaveAttribute("aria-selected", "true");
});

it("keeps historical answers visible and disables replies after staffing evidence changes", async () => {
  await open(); await selectTab("Staffing");
  await userEvent.click(screen.getByRole("button", { name: "Find Suitable Employees" }));
  await screen.findByRole("heading", { name: /Candidate 7/ });
  await ask();
  await screen.findByText("Assessment 7");
  await selectTab("Staffing");
  fireEvent.change(screen.getByLabelText("Required allocation (%)"), { target: { value: "50" } });
  expect(screen.getByText("Assessment 7")).toBeVisible();
  expect(screen.getByText("Outdated evidence")).toBeVisible();
  expect(screen.getByRole("button", { name: "Reply" })).toBeDisabled();
});

it("confirms leaving a draft and never submits it on workspace navigation", async () => {
  await open(); await userEvent.click(screen.getByRole("button", { name: "View & edit" }));
  await userEvent.type(screen.getByLabelText("Project name"), " draft");
  vi.mocked(window.confirm).mockReturnValue(false);
  await userEvent.click(screen.getByRole("button", { name: "Back to projects" }));
  expect(screen.getByLabelText("Project name")).toHaveValue("Portal A draft");
  vi.mocked(window.confirm).mockReturnValue(true);
  await userEvent.click(screen.getByRole("button", { name: "Back to projects" }));
  expect(screen.queryByRole("region", { name: "Project workspace" })).not.toBeInTheDocument();
  expect(screen.getByRole("heading", { name: "Portal B" })).toBeInTheDocument();
  expect(mutations()).toHaveLength(0);
});

it("ignores a late recommendation after changing projects", async () => {
  await open(); await selectTab("Staffing");
  let finish!: (response: Response) => void;
  request.mockImplementationOnce(() => new Promise(resolve => { finish = resolve; }));
  await userEvent.click(screen.getByRole("button", { name: "Find Suitable Employees" }));
  const signal = request.mock.calls.at(-1)?.[1]?.signal;
  await userEvent.selectOptions(screen.getByLabelText("Selected project"), "8");
  expect(signal?.aborted).toBe(true);
  await selectTab("Staffing"); await userEvent.click(screen.getByRole("button", { name: "Find Suitable Employees" }));
  await screen.findByRole("heading", { name: /Candidate 8/ });
  await act(async () => finish(json(results(7))));
  expect(screen.getByRole("heading", { name: /Candidate 8/ })).toBeInTheDocument();
  expect(screen.queryByRole("heading", { name: /Candidate 7/ })).not.toBeInTheDocument();
});

it("ignores late Gemma analysis from a different project", async () => {
  await open(); await selectTab("Staffing");
  await userEvent.click(screen.getByRole("button", { name: "Find Suitable Employees" }));
  await screen.findByRole("heading", { name: /Candidate 7/ });
  await screen.findByText("Automatic overview 7");
  let finish!: (response: Response) => void;
  request.mockImplementationOnce(() => new Promise(resolve => { finish = resolve; }));
  await ask();
  const signal = request.mock.calls.at(-1)?.[1]?.signal;
  await userEvent.selectOptions(screen.getByLabelText("Selected project"), "8");
  expect(signal?.aborted).toBe(true);
  await selectTab("Staffing"); await userEvent.click(screen.getByRole("button", { name: "Find Suitable Employees" }));
  await screen.findByRole("heading", { name: /Candidate 8/ });
  await ask();
  await screen.findByText("Assessment 8");
  await act(async () => finish(json(analysis(7))));
  expect(screen.getByText("Assessment 8")).toBeVisible();
  expect(screen.queryByText("Assessment 7")).not.toBeInTheDocument();
});

it("keeps confirmed reload results from crossing into a newly selected project", async () => {
  await open(); await userEvent.click(screen.getByRole("button", { name: "View & edit" }));
  request.mockResolvedValueOnce(json({},409));
  await userEvent.click(screen.getByRole("button", { name: "Save project" }));
  await screen.findByRole("button", { name: "Reload latest project" });
  let finish!: (response: Response) => void;
  request.mockImplementationOnce(() => new Promise(resolve => { finish = resolve; }));
  await userEvent.click(screen.getByRole("button", { name: "Reload latest project" }));
  await userEvent.selectOptions(screen.getByLabelText("Selected project"), "8");
  await userEvent.click(screen.getByRole("button", { name: "View & edit" }));
  await act(async () => finish(json([{ ...projectA, version: 99, name: "Late project" }])));
  expect(screen.getByLabelText("Project name")).toHaveValue("Portal B");
  expect(screen.queryByRole("alert")).not.toBeInTheDocument();
});

it("supports keyboard navigation through all project tabs without mutating data", async () => {
  await open();
  const overview = screen.getByRole("tab", { name: "Overview" }); overview.focus();
  fireEvent.keyDown(overview, { key: "ArrowRight" });
  expect(screen.getByRole("tab", { name: "Requirements" })).toHaveFocus();
  fireEvent.keyDown(screen.getByRole("tab", { name: "Requirements" }), { key: "End" });
  expect(screen.getByRole("tab", { name: "Timeline" })).toHaveFocus();
  expect(mutations()).toHaveLength(0);
});

it("retains the project-list search when returning from a workspace", async () => {
  render(<MemoryRouter><ManagerDashboard employee={employee} onLogout={vi.fn()} /></MemoryRouter>);
  await screen.findByRole("heading", { name: "Portal A" });
  await userEvent.type(screen.getByLabelText("Search"), "Portal A");
  await userEvent.click(screen.getByRole("button", { name: "Open workspace" }));
  await userEvent.click(screen.getByRole("button", { name: "Back to projects" }));
  expect(screen.getByLabelText("Search")).toHaveValue("Portal A");
  expect(screen.queryByRole("heading", { name: "Portal B" })).not.toBeInTheDocument();
});

it("prevents starting an edit while a collection refresh could replace the saved baseline", async () => {
  await open(); await selectTab("Staffing");
  request.mockResolvedValueOnce(json({},409));
  await userEvent.click(screen.getByRole("button", { name: "Find Suitable Employees" }));
  await screen.findByRole("button", { name: "Reload saved project" });
  let finish!: (response: Response) => void;
  request.mockImplementationOnce(() => new Promise(resolve => { finish = resolve; }));
  await userEvent.click(screen.getByRole("button", { name: "Reload saved project" }));
  expect(screen.getByRole("button", { name: "View & edit" })).toBeDisabled();
  expect(screen.getByLabelText("Selected project")).toBeDisabled();
  await act(async () => finish(json([{ ...projectA, version: 2 },projectB])));
  expect(screen.getByRole("button", { name: "View & edit" })).toBeEnabled();
  await userEvent.click(screen.getByRole("button", { name: "View & edit" }));
  request.mockImplementationOnce(async (_path, options) => {
    expect(JSON.parse(options?.body as string).version).toBe(2);
    return json({ ...projectA, version: 3 });
  });
  await userEvent.click(screen.getByRole("button", { name: "Save project" }));
  await screen.findByText("Portal A saved successfully.");
});

it("invites a selected directory employee using an owned project, role, allocation, and message", async () => {
  const respond = request.getMockImplementation()!;
  request.mockImplementation(async (path, options) => {
    if (path === "/manager/projects") return json([projectA, {
      ...projectB, staffing: [{ role: "Reviewer", seniority: "Mid-level", headcount: 1 }],
    }]);
    if (path === "/manager/employees?q=Sam+Rivera") return json([
      { employee_id: 51, display_name: "Sam Rivera", job_title: "Engineer", seniority: "MID" },
      { employee_id: 52, display_name: "Sam Rivera", job_title: "QA Engineer", seniority: "SENIOR" },
    ]);
    if (path === "/manager/projects/8/invitations") return json({ id: 1, status: "PENDING", invited_at: "2026-11-24T10:00:00Z" }, 201);
    return respond(path, options);
  });
  const user = userEvent.setup();
  await open();
  await selectTab("Staffing");
  const search = screen.getByRole("region", { name: "Employee Search" });
  const criteria = screen.getByLabelText("Recommendation criteria");
  expect(criteria.previousElementSibling).toBe(search);
  expect(screen.queryByRole("button", { name: "Search Employees" })).not.toBeInTheDocument();
  fireEvent.change(screen.getByLabelText("Required allocation (%)"), { target: { value: "45" } });
  await user.type(within(search).getByLabelText("Employee name"), "  Sam Rivera  ");
  await user.click(within(search).getByRole("button", { name: "Search" }));
  const matches = await within(search).findAllByRole("button", { name: /Invite Sam Rivera.*Employee #/ });
  expect(matches).toHaveLength(2);
  expect(within(search).getByText(/QA Engineer.*SENIOR/)).toBeVisible();
  await user.click(matches[1]);
  const modal = within(screen.getByRole("dialog", { name: "Invite employee" }));
  const send = modal.getByRole("button", { name: "Send invitation" });
  expect(modal.getByLabelText("Project", { exact: true })).toHaveValue("7");
  expect(modal.getByLabelText("Project role")).toHaveValue("0");
  expect(modal.getByLabelText("Allocation (%)")).toHaveValue(45);
  await user.selectOptions(modal.getByLabelText("Project", { exact: true }), "8");
  expect(send).toBeDisabled();
  expect(modal.queryByRole("option", { name: "Engineer (Senior)" })).not.toBeInTheDocument();
  await user.selectOptions(modal.getByLabelText("Project role"), "0");
  const allocation = modal.getByLabelText("Allocation (%)");
  await user.clear(allocation);
  await user.type(allocation, "65");
  await user.type(modal.getByLabelText("Message (optional)"), "Join the delivery team.");
  await user.click(send);
  expect(await modal.findByRole("status")).toHaveTextContent("A pending invitation was created for Sam Rivera");
  const [, options] = request.mock.calls.find(([path]) => path === "/manager/projects/8/invitations")!;
  expect(JSON.parse(String(options?.body))).toEqual({
    employee_id: 52, project_version: 1, staffing_index: 0, role: "Reviewer", allocation: 65, message: "Join the delivery team.",
  });
});

it("handles Enter, loading, empty, errors, and stale inline searches", async () => {
  const respond = request.getMockImplementation()!;
  let finishOld!: (value: Response) => void;
  request.mockImplementation(async (path, options) => {
    if (path === "/manager/employees?q=Slow") return new Promise(resolve => { finishOld = resolve; });
    if (path === "/manager/employees?q=Empty") return json([]);
    if (path === "/manager/employees?q=Error") return json({ detail: "Directory unavailable for this test" }, 503);
    return respond(path, options);
  });
  const user = userEvent.setup();
  await open(); await selectTab("Staffing");
  const search = within(screen.getByRole("region", { name: "Employee Search" }));
  const input = search.getByPlaceholderText("Search employees by name...");
  await user.type(input, "Slow{Enter}");
  expect(search.getByRole("status")).toHaveTextContent("Searching employees");
  await user.clear(input);
  await user.type(input, "Empty{Enter}");
  expect(await search.findByText("No employees found.")).toBeVisible();
  await act(async () => finishOld(json([{ employee_id: 999, display_name: "Stale result" }])));
  expect(search.queryByText("Stale result")).not.toBeInTheDocument();
  await user.clear(input);
  await user.type(input, "Error{Enter}");
  expect(await search.findByRole("alert")).toHaveTextContent("Directory unavailable for this test");
  await user.click(search.getByRole("button", { name: "Clear" }));
  expect(input).toHaveValue("");
  expect(search.queryByRole("alert")).not.toBeInTheDocument();
});

it("shows sent invitations for the selected project and reloads a finalized conversation", async () => {
  const respond = request.getMockImplementation()!;
  let status = "PENDING";
  request.mockImplementation(async (path, options) => {
    if (path === "/manager/projects/7/invitations") return json([{
      id: 71, employee_name: "Fictional Invitee", role_name: "Engineer", allocation_percent: 45,
      status, invited_at: "2026-11-25T02:00:00Z", latest_message: "Could we discuss dates?",
    }]);
    if (path === "/projects/invitations/71/messages") return json({ status, messages: [{
      id: 1, sender_name: "Fictional Invitee", outgoing: false, body: "Could we discuss dates?", created_at: "2026-11-25T02:02:00Z",
    }] });
    return respond(path, options);
  });
  const user = userEvent.setup();
  await open(); await selectTab("Staffing");
  await user.click(screen.getByText("Sent Invitations", { exact: true }));
  expect(await screen.findByText("Fictional Invitee")).toBeVisible();
  expect(screen.getByText(/Engineer.*45% allocation.*Pending/)).toBeVisible();
  status = "ACCEPTED";
  await user.click(screen.getByRole("button", { name: "Refresh invitations" }));
  expect(await screen.findByText(/Engineer.*Accepted/)).toBeVisible();
  await user.click(screen.getByRole("button", { name: "View conversation" }));
  expect(within(await screen.findByRole("list", { name: "Conversation messages" })).getByText("Could we discuss dates?")).toBeVisible();
  expect(screen.getByText(/Conversation is read-only/)).toBeVisible();
  expect(screen.queryByRole("textbox", { name: "Message" })).not.toBeInTheDocument();
});

it("opens a manager-wide inbox and clears the unread badge after the thread loads", async () => {
  const respond = request.getMockImplementation()!;
  request.mockImplementation(async (path, options) => {
    if (path.startsWith("/manager/invitations?")) return json({ has_more: false, unread_count: 1, items: [
      { id: 81, employee_name: "Employee One", project_name: "Portal A", role_name: "Engineer",
        allocation_percent: 50, status: "PENDING", latest_message: "A reply", unread: true, last_activity: "2026-11-25T02:00:00Z" },
      { id: 82, employee_name: "Employee Two", project_name: "Portal B", role_name: "Reviewer",
        allocation_percent: 20, status: "ACCEPTED", latest_message: null, unread: false, last_activity: "2026-11-25T01:00:00Z" },
    ] });
    if (path === "/projects/invitations/81/messages") return json({ status: "PENDING", messages: [
      { id: 91, sender_name: "Employee One", outgoing: false, body: "A reply", created_at: "2026-11-25T02:00:00Z" },
    ] });
    return respond(path, options);
  });
  const user = userEvent.setup();
  await open();
  await user.click(screen.getByRole("button", { name: "Invitations / Inbox" }));
  const inbox = within(screen.getByRole("region", { name: "Invitations / Inbox" }));
  expect(await inbox.findByText("Portal A")).toBeVisible();
  expect(inbox.getByText("Portal B")).toBeVisible();
  expect(screen.getByLabelText("1 unread conversations")).toBeVisible();
  await user.click(inbox.getByRole("button", { name: "Reply" }));
  expect(await inbox.findByRole("list", { name: "Conversation messages" })).toBeVisible();
  expect(screen.queryByLabelText("1 unread conversations")).not.toBeInTheDocument();
  expect(request).toHaveBeenCalledWith("/manager/invitations/81/read", expect.objectContaining({
    method: "POST", body: JSON.stringify({ message_id: 91 }),
  }));
  await user.click(screen.getByRole("button", { name: /^Projects$/ }));
  expect(screen.getByRole("heading", { name: "Portal A" })).toBeVisible();
});

it("shows role progress and selects the existing recommendation role", async () => {
  const respond = request.getMockImplementation()!;
  request.mockImplementation(async (path, options) => {
    if (path === "/manager/projects") return json([{ ...projectA, staffing: [
      ...projectA.staffing, { role: "Reviewer", headcount: 2, seniority: "Mid-level" },
    ] }, projectB]);
    if (path === "/manager/projects/7/invitations") return json([{
      id: 504, employee_name: "Invited Reviewer", role_name: "Reviewer", allocation_percent: 50,
      status: "PENDING", invited_at: "2026-11-25T02:00:00Z", latest_message: null,
    }]);
    if (path.endsWith("/staffing-progress")) return json({
      needed: 3, accepted: 1, pending: 3, declined: 1, remaining: 2, assignments: 0,
      roles: [{ role: "Reviewer", staffing_index: 1, needed: 2, accepted: 0, pending: 3, declined: 1, remaining: 2 }],
    });
    return respond(path, options);
  });
  await open();
  const tabs = screen.getByRole("tablist", { name: "Project sections" });
  expect(within(tabs).getAllByRole("tab").map(tab => tab.textContent)).toEqual([
    "Overview", "Requirements", "Staffing", "Staffing Progress", "Timeline",
  ]);
  await selectTab("Requirements");
  await selectTab("Staffing");
  expect(screen.queryByRole("region", { name: "Team Staffing Overview" })).not.toBeInTheDocument();
  expect(screen.getByRole("heading", { name: "Suitable employees" })).toBeVisible();
  await selectTab("Staffing Progress");
  expect(screen.queryByRole("heading", { name: "Suitable employees" })).not.toBeInTheDocument();
  expect(screen.getByLabelText("Selected project")).toHaveValue("7");
  const overview = within(screen.getByRole("region", { name: "Team Staffing Overview" }));
  expect(await overview.findByText(/1 \/ 3 accepted/)).toBeVisible();
  expect(overview.getByText("Confirmed assignments")).toBeVisible();
  await userEvent.click(overview.getByRole("button", { name: /Find candidates for Reviewer/ }));
  expect(screen.getByRole("tab", { name: "Staffing" })).toHaveAttribute("aria-selected", "true");
  expect(screen.getByLabelText("Staffing role")).toHaveValue("1");
  await selectTab("Staffing Progress");
  await userEvent.click(await screen.findByRole("button", { name: "View invitations for Reviewer" }));
  expect(screen.getByRole("tab", { name: "Staffing" })).toHaveAttribute("aria-selected", "true");
  expect(await screen.findByText("Invited Reviewer")).toBeVisible();
  expect(screen.getByLabelText("Selected project")).toHaveValue("7");
});

it("requires date consent before confirming a manager assignment and refreshes progress", async () => {
  const respond = request.getMockImplementation()!;
  const dates = { project_version: 1, start_date: "2027-01-04", end_date: "2027-01-29" };
  let proposal: null | (typeof dates & { proposal_id: string; accepted_at: string | null }) = null;
  let assigned = false;
  request.mockImplementation(async (path, options) => {
    if (path.endsWith("/staffing-progress")) return json({
      needed: 1, accepted: 1, pending: 0, declined: 0, remaining: 0, assignments: assigned ? 1 : 0, roles: [],
    });
    if (path.endsWith("/assignment-candidates")) return json([{
      id: 41, employee_name: "Candidate Forty One", role_name: "Engineer", allocation_percent: 50, assignment_id: null,
    }]);
    if (path.endsWith("/assignment-preview")) return json({
      ...dates, employee_name: "Candidate Forty One", project_name: "Portal A", role_name: "Engineer",
      allocation_percent: 50, minimum_percent: 100, blockers: [], warnings: [], proposal,
    });
    if (path.endsWith("/assignment-proposal")) {
      proposal = { ...dates, proposal_id: "fixture-proposal", accepted_at: null };
      return new Response(null, { status: 204 });
    }
    if (path.endsWith("/assignment")) { assigned = true; return json({ assignment_id: 90 }); }
    return respond(path, options);
  });
  await open();
  const user = userEvent.setup();
  await selectTab("Staffing Progress");
  await user.click(screen.getByText("Accepted invitations", { selector: "summary" }));
  await user.click(await screen.findByRole("button", { name: "Confirm Assignment for Candidate Forty One" }));
  const modal = within(screen.getByRole("dialog", { name: "Confirm Assignment" }));
  const confirm = await modal.findByRole("button", { name: "Confirm assignment" });
  expect(confirm).toBeDisabled();
  expect(modal.getByText(/Accepted terms: Engineer, 50%/)).toBeVisible();
  await user.click(modal.getByRole("button", { name: "Request date consent" }));
  expect(await modal.findByText(/Awaiting employee confirmation/)).toBeVisible();
  expect(confirm).toBeDisabled();
  proposal = { ...dates, proposal_id: "fixture-proposal", accepted_at: "2026-11-25T02:00:00Z" };
  await user.click(modal.getByRole("button", { name: "Check availability" }));
  expect(await modal.findByText("Employee confirmed these dates.")).toBeVisible();
  await user.click(confirm);
  expect(await screen.findByText("Assignment confirmed for Candidate Forty One.")).toBeVisible();
  expect(screen.getByText("Assigned")).toBeVisible();
  expect(screen.getByText("Confirmed assignments").nextElementSibling).toHaveTextContent("1");
});

it.each([
  { action: "Cancel", status: "CANCELLED" },
  { action: "Complete", status: "COMPLETED" },
])("keeps current terms during consent and requires confirmation before $action", async ({ action, status }) => {
  const respond = request.getMockImplementation()!;
  let phase = "ACTIVE";
  let change: number | null = null;
  request.mockImplementation(async (path, options) => {
    if (path === "/manager/projects/7/assignments") return json([{
      id: 801, employee_name: "Lifecycle Employee", role: "Engineer",
      start_date: "2026-11-14", end_date: "2027-02-20", allocation_percent: 60,
      status: phase, lifecycle_version: 1, project_version: 1,
      pending_change_id: change, proposed_start_date: "2026-11-14",
      proposed_end_date: "2027-02-20", proposed_allocation: 80,
    }]);
    if (path === "/manager/assignments/801/changes") {
      change = 61;
      return json({ change_id: change });
    }
    if (path === "/manager/assignments/801/finalize") {
      phase = status; change = null;
      return new Response(null, { status: 204 });
    }
    return respond(path, options);
  });
  const user = userEvent.setup();
  await open(); await selectTab("Staffing Progress");
  await user.click(screen.getByText("Confirmed Assignments", { selector: "summary" }));
  await user.click(await screen.findByRole("button", { name: "Edit assignment for Lifecycle Employee" }));
  fireEvent.change(screen.getByLabelText("Allocation (%)"), { target: { value: "80" } });
  await user.click(screen.getByRole("button", { name: "Request consent" }));
  expect(await screen.findByText(/Awaiting employee consent.*80%/)).toBeVisible();
  expect(screen.getByText(/Engineer.*60% allocation.*ACTIVE/)).toBeVisible();
  await user.click(screen.getByRole("button", { name: `${action} assignment for Lifecycle Employee` }));
  expect(request.mock.calls.some(([path]) => path.endsWith("/finalize"))).toBe(false);
  if (action === "Cancel") await user.type(screen.getByLabelText("Reason (optional)"), "Schedule changed");
  await user.click(screen.getByRole("button", { name: `Confirm ${action.toLowerCase()}` }));
  expect(await screen.findByText(new RegExp(`Engineer.*60% allocation.*${status}`))).toBeVisible();
  expect(request).toHaveBeenCalledWith("/manager/assignments/801/finalize", expect.objectContaining({
    body: JSON.stringify({ assignment_version: 1, action: status, ...(action === "Cancel" ? { reason: "Schedule changed" } : {}) }),
  }));
  expect(screen.queryByRole("button", { name: "Edit assignment for Lifecycle Employee" })).not.toBeInTheDocument();
});

it("renders the owned project timeline, an accessible date list, and adjacent windows", async () => {
  const respond = request.getMockImplementation()!;
  const windows: string[] = [];
  request.mockImplementation(async (path, options) => {
    if (path.startsWith("/manager/projects/7/staffing-calendar?")) {
      const query = new URLSearchParams(path.split("?")[1]);
      const start = query.get("start")!;
      const end = query.get("end")!;
      const nextDay = new Date(Date.parse(start) + 86_400_000).toISOString().slice(0, 10);
      windows.push(start);
      return json({ project_id: 7, project_start: projectA.start_date, project_end: projectA.end_date,
        start, end, timezone: "Asia/Manila", as_of: "2026-11-25T01:00:00Z",
        assignments: windows.length === 1 ? [{
          assignment_id: 10, employee_name: "Timeline Employee", role: "Engineer", allocation_percent: 60,
          status: "ACTIVE", scheduled_start: start, scheduled_end: end, effective_end: null,
          visible_start: start, visible_end: start, interval_note: null, evidence: "verified",
        }, {
          assignment_id: 10, employee_name: "Timeline Employee", role: "Engineer", allocation_percent: 40,
          status: "ACTIVE", scheduled_start: start, scheduled_end: end, effective_end: null,
          visible_start: nextDay, visible_end: end, interval_note: null, evidence: "scheduled",
        }, {
          assignment_id: 11, employee_name: "Legacy Employee", role: "Reviewer", allocation_percent: null,
          status: "COMPLETED", scheduled_start: null, scheduled_end: null, effective_end: null,
          visible_start: null, visible_end: null, interval_note: "Assignment interval could not be verified.",
        }] : [],
      });
    }
    return respond(path, options);
  });
  const user = userEvent.setup();
  await open();
  expect(windows).toHaveLength(0);
  await selectTab("Timeline");
  const calendar = within(screen.getByRole("region", { name: "Staffing timeline" }));
  const fallback = within(await calendar.findByRole("list", { name: "Assignment date details" }));
  expect(fallback.getAllByText("Timeline Employee")).toHaveLength(2);
  expect(fallback.getAllByText(/Scheduled: \d{4}-\d{2}-\d{2} to \d{4}-\d{2}-\d{2}/)).toHaveLength(2);
  expect(fallback.getByText("Assignment interval could not be verified.")).toBeInTheDocument();
  const graph = calendar.getByRole("region", { name: "Scrollable assignment timeline" });
  expect(graph).toHaveAttribute("tabindex", "0");
  expect(graph.querySelectorAll(".project-timeline-bar")).toHaveLength(2);
  expect(graph.querySelector('[data-evidence="verified"]')).toHaveTextContent("Active · 60% · Verified terms");
  expect(graph.querySelector('[data-evidence="scheduled"]')).toHaveTextContent("Active · 40% · Scheduled");
  expect(graph.querySelectorAll(".project-timeline-header .project-timeline-weekend")).toHaveLength(8);
  await user.click(calendar.getByRole("button", { name: "Next 28 days" }));
  expect(await calendar.findByText("No confirmed assignments in this window.")).toBeVisible();
  expect((Date.parse(windows[1]) - Date.parse(windows[0])) / 86_400_000).toBe(28);
  await user.click(calendar.getByRole("button", { name: "Previous 28 days" }));
  expect(windows[2]).toBe(windows[0]);
  expect(screen.getByLabelText("Selected project")).toHaveValue("7");
});
