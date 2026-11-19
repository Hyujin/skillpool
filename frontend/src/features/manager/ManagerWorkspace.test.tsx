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

it("supports keyboard navigation without issuing API requests", async () => {
  await open();
  const overview = screen.getByRole("tab", { name: "Overview" }); overview.focus();
  fireEvent.keyDown(overview, { key: "ArrowRight" });
  expect(screen.getByRole("tab", { name: "Requirements" })).toHaveFocus();
  fireEvent.keyDown(screen.getByRole("tab", { name: "Requirements" }), { key: "End" });
  expect(screen.getByRole("tab", { name: "Staffing" })).toHaveFocus();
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
