import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, it, vi } from "vitest";
import { authFetch } from "../api/authFetch";
import ProjectRecommendations from "./ProjectRecommendations";

vi.mock("../api/authFetch", () => ({ authFetch: vi.fn() }));
const automaticAnalysis = vi.hoisted(() => vi.fn());
vi.mock("../api/managerApi", async importOriginal => {
  const actual = await importOriginal<typeof import("../api/managerApi")>();
  return { ...actual, managerApi: {
    ...actual.managerApi,
    analystTurn: (...args: Parameters<typeof actual.managerApi.analystTurn>) =>
      args[1].automatic ? automaticAnalysis(...args) : actual.managerApi.analystTurn(...args),
  } };
});
const request = vi.mocked(authFetch);
const project = { id: 7, version: 1, name: "Portal", staffing: [{ role: "Engineer", seniority: "Senior", headcount: 2 }] };
const candidate = { employee_id: 4, display_name: "Fictional Employee", job_title: "Engineer", seniority: "SENIOR", office: "Taguig",
  score: 90, score_components: { skills: 100, experience: 75 },
  matched_skills: [{ skill_id: 1, name: "Python", required_proficiency: "Advanced", actual_proficiency: "Expert", years_experience: 4, meets_requirement: true }],
  missing_requirements: [], scheduling_warnings: ["Pending unavailability"], data_quality_flags: ["Recorded claims"],
  availability: { minimum_percent: 50, average_percent: 75, working_days: 20, approved_leave_days: 0, pending_leave_days: 1, critical_conflict_days: 1 } };
const results = { project_id: 7, project_version: 1, generated_at: "2026-11-17T12:00:00Z", staffing_role: "Engineer",
  workforce_fingerprint: "a".repeat(64), criteria_fingerprint: "b".repeat(64),
  eligible_count: 1, near_match_count: 1, candidates: [candidate], near_matches: [{ ...candidate, employee_id: 5, display_name: "Near match", missing_requirements: ["Mandatory skill gap: Python"] }],
  effective_weights: { skills: .75, experience: .25 }, warnings: ["Advisory results only"] };
const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
beforeEach(() => {
  request.mockReset();
  automaticAnalysis.mockReset().mockImplementation(async (id, body) => ({
    project_id: id, project_version: body.expected_version, workforce_fingerprint: body.workforce_fingerprint,
    criteria_fingerprint: body.criteria_fingerprint, client_turn_id: body.client_turn_id,
    status: "answered", summary: "Automatic overview", details: [], suggested_next_steps: [],
  }));
});

it("keeps analyst and results controls in separate panels across collapse", async () => {
  request.mockImplementation(async () => json(results));
  render(<ProjectRecommendations project={project} />);
  const analyst = screen.getByRole("region", { name: "Gemma AI Analyst" });
  const staffing = screen.getByRole("region", { name: "Staffing results" });
  const history = within(analyst).getByRole("log", { name: "Staffing conversation" });
  const rankings = within(staffing).getByRole("region", { name: "Recommendation results" });
  expect(history).toBeEmptyDOMElement();
  expect(within(rankings).getByRole("heading", { name: "Build your shortlist" })).toBeVisible();
  expect(within(rankings).queryByLabelText("Staffing role")).not.toBeInTheDocument();
  expect(within(analyst).getByRole("textbox", { name: "Ask about staffing" })).toBeDisabled();
  expect(within(staffing).getByLabelText("Staffing role")).toBeVisible();
  expect(within(staffing).getByLabelText("Required allocation (%)")).toBeVisible();
  await userEvent.click(within(staffing).getByRole("button", { name: "Find Suitable Employees" }));
  expect(await within(analyst).findByText("Automatic overview")).toBeVisible();
  expect(within(rankings).getByRole("heading", { name: "Eligible candidates" })).toBeVisible();
  expect(within(rankings).getByRole("list", { name: "Near-match rankings" })).toBeVisible();
  const composer = within(analyst).getByRole("textbox", { name: "Ask about staffing" });
  expect(history).not.toContainElement(composer);
  await userEvent.type(composer, "What is the strongest match?");

  await userEvent.click(screen.getByRole("button", { name: "Collapse staffing" }));
  expect(analyst).not.toBeVisible();
  expect(staffing).not.toBeVisible();
  await userEvent.click(screen.getByRole("button", { name: "Expand staffing" }));
  expect(composer).toBeVisible();
  expect(composer).toHaveValue("What is the strongest match?");
  expect(within(staffing).getByRole("button", { name: "Refresh recommendations" })).toBeVisible();
  expect(request).toHaveBeenCalledTimes(1);
});

it("automatically analyzes each unchanged shortlist once and offers retry on failure", async () => {
  request.mockImplementation(async () => json(results));
  automaticAnalysis.mockRejectedValueOnce(new Error("Unavailable"));
  render(<ProjectRecommendations project={project} />);
  await userEvent.click(screen.getByRole("button", { name: "Find Suitable Employees" }));
  expect(await screen.findByText("Fictional Employee")).toBeVisible();
  await userEvent.click(await screen.findByRole("button", { name: "Retry analysis" }));
  expect(await screen.findByText("Automatic overview")).toBeVisible();
  await userEvent.click(screen.getByRole("button", { name: "Refresh recommendations" }));
  await waitFor(() => expect(request).toHaveBeenCalledTimes(2));
  expect(automaticAnalysis).toHaveBeenCalledTimes(2);
});

it("confirms edited criteria, keeps the original accessible, and can reset", async () => {
  const baseline = { ...results, required_allocation: 100 };
  const refined = { ...baseline, required_allocation: 60, criteria_fingerprint: "c".repeat(64),
    candidates: [{ ...candidate, display_name: "Refined candidate" }] };
  request.mockImplementation(async (path, options) => {
    const body = JSON.parse(String(options?.body));
    if (path.endsWith("/analyst/turns")) return json({
      project_id: 7, project_version: 1, workforce_fingerprint: results.workforce_fingerprint,
      criteria_fingerprint: results.criteria_fingerprint, client_turn_id: body.client_turn_id,
      conversation_id: "thread", message_id: body.client_turn_id, status: "proposal",
      summary: "Review this change.", details: [], suggested_next_steps: [],
      proposal: { required_allocation: 50, refinement: null, reset: false },
    });
    if (path.endsWith("/recommendations/refinements")) {
      expect(body.confirmed.required_allocation).toBe(60);
      return json({ original: baseline, refined, movement: [],
        criteria: { expected_version: 1, staffing_index: 0, required_allocation: 60, limit: 10 } });
    }
    return json(baseline);
  });
  render(<ProjectRecommendations project={project} />);
  await userEvent.click(screen.getByRole("button", { name: "Find Suitable Employees" }));
  await screen.findByText("Fictional Employee");
  const ask = async () => {
    fireEvent.change(screen.getByLabelText("Ask about staffing"), { target: { value: "Reduce allocation to 50%" } });
    await userEvent.click(screen.getByRole("button", { name: "Send" }));
    await screen.findByRole("region", { name: "Proposed recommendation refinement" });
  };
  await ask();
  await userEvent.click(screen.getByRole("button", { name: "Cancel" }));
  expect(request.mock.calls.some(([path]) => path.endsWith("/refinements"))).toBe(false);
  await ask();
  await userEvent.click(screen.getByRole("button", { name: "Edit criteria" }));
  fireEvent.change(screen.getByLabelText("Proposed allocation (%)"), { target: { value: "60" } });
  await userEvent.click(screen.getByRole("button", { name: "Apply and recalculate" }));
  expect(await screen.findByText("Refined candidate")).toBeVisible();
  await userEvent.click(screen.getByRole("button", { name: "View original recommendations" }));
  expect(screen.getByText("Fictional Employee")).toBeVisible();
  await userEvent.click(screen.getByRole("button", { name: "Reset to baseline" }));
  expect(screen.queryByRole("region", { name: "Active refinement" })).not.toBeInTheDocument();
  expect(screen.getByText("Fictional Employee")).toBeVisible();
});

it("generates on demand with saved version and displays concise candidate summaries", async () => {
  request.mockResolvedValue(json(results));
  render(<ProjectRecommendations project={project} />);
  expect(request).not.toHaveBeenCalled();
  await userEvent.click(screen.getByRole("button", { name: "Find Suitable Employees" }));
  expect(await screen.findByText("Fictional Employee")).toBeInTheDocument();
  expect(screen.getByText("Not eligible")).toBeVisible();
  expect(screen.getAllByText("50% minimum")).toHaveLength(2);
  expect(request).toHaveBeenCalledTimes(1);
  const [path, options] = request.mock.calls[0];
  expect(path).toBe("/manager/projects/7/recommendations");
  expect(JSON.parse(options?.body as string)).toEqual({ expected_version: 1, staffing_index: 0, required_allocation: 100, limit: 10 });
  expect(screen.queryByRole("button", { name: /assign/i })).not.toBeInTheDocument();
});

it("shows loading and prevents duplicate requests", async () => {
  request.mockImplementation(() => new Promise(() => {}));
  render(<ProjectRecommendations project={project} />);
  await userEvent.click(screen.getByRole("button", { name: "Find Suitable Employees" }));
  expect(screen.getByText(/Checking skills/)).toBeVisible();
  expect(screen.getByRole("button", { name: "Finding employees…" })).toBeDisabled();
});

it("shows errors and permits a manual retry", async () => {
  request.mockRejectedValueOnce(new Error("Network unavailable")).mockResolvedValueOnce(json(results));
  render(<ProjectRecommendations project={project} />);
  await userEvent.click(screen.getByRole("button", { name: "Find Suitable Employees" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("Network unavailable");
  await userEvent.click(screen.getByRole("button", { name: "Find Suitable Employees" }));
  expect(await screen.findByText("Fictional Employee")).toBeInTheDocument();
});

it("handles 409 without changing or retrying the saved version", async () => {
  request.mockResolvedValue(json({}, 409));
  render(<ProjectRecommendations project={project} />);
  await userEvent.click(screen.getByRole("button", { name: "Find Suitable Employees" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("Reload the latest");
  expect(screen.getByRole("button", { name: "Find Suitable Employees" })).toBeDisabled();
  expect(request).toHaveBeenCalledTimes(1);
});

it("marks results outdated for project edits and permits refresh after saving", async () => {
  request.mockResolvedValueOnce(json(results)).mockResolvedValueOnce(json({ ...results, project_version: 2 }));
  const view = render(<ProjectRecommendations project={project} />);
  await userEvent.click(screen.getByRole("button", { name: "Find Suitable Employees" }));
  await screen.findByText("Fictional Employee");
  view.rerender(<ProjectRecommendations project={project} outdated />);
  expect(screen.getByText(/Recommendations are outdated/)).toBeVisible();
  expect(screen.queryByText("Fictional Employee")).not.toBeInTheDocument();
  view.rerender(<ProjectRecommendations project={{ ...project, version: 2 }} />);
  await userEvent.click(screen.getByRole("button", { name: "Refresh recommendations" }));
  expect(await screen.findByText("Fictional Employee")).toBeInTheDocument();
  expect(JSON.parse(request.mock.calls[1][1]?.body as string).expected_version).toBe(2);
});

it("ignores late responses from older project versions", async () => {
  let finish!: (response: Response) => void;
  request.mockImplementationOnce(() => new Promise(resolve => { finish = resolve; }));
  const view = render(<ProjectRecommendations project={project} />);
  await userEvent.click(screen.getByRole("button", { name: "Find Suitable Employees" }));
  view.rerender(<ProjectRecommendations project={{ ...project, version: 2 }} />);
  await act(async () => finish(json(results)));
  expect(screen.queryByText("Fictional Employee")).not.toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Find Suitable Employees" })).toBeEnabled();
});

it("ignores late responses when options change or the panel unmounts", async () => {
  let finish!: (response: Response) => void;
  request.mockImplementationOnce(() => new Promise(resolve => { finish = resolve; }));
  const view = render(<ProjectRecommendations project={project} />);
  await userEvent.click(screen.getByRole("button", { name: "Find Suitable Employees" }));
  const allocation = screen.getByLabelText("Required allocation (%)");
  await userEvent.clear(allocation); await userEvent.type(allocation, "50");
  await act(async () => finish(json(results)));
  expect(screen.queryByText("Fictional Employee")).not.toBeInTheDocument();
  view.unmount();
});

it("shows an empty eligible group and distinguishes near matches", async () => {
  request.mockResolvedValue(json({ ...results, eligible_count: 0, candidates: [] }));
  render(<ProjectRecommendations project={project} />);
  await userEvent.click(screen.getByRole("button", { name: "Find Suitable Employees" }));
  expect(await screen.findByText("No eligible employees meet all constraints.")).toBeInTheDocument();
  expect(screen.getByText("Near match")).toBeInTheDocument();
});

it("rejects inconsistent response versions", async () => {
  request.mockResolvedValue(json({ ...results, project_version: 99 }));
  render(<ProjectRecommendations project={project} />);
  await userEvent.click(screen.getByRole("button", { name: "Find Suitable Employees" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("outdated");
  expect(screen.queryByText("Fictional Employee")).not.toBeInTheDocument();
});

it("requires a saved staffing role", () => {
  render(<ProjectRecommendations project={{ ...project, staffing: [] }} />);
  expect(screen.getByRole("button", { name: "Find Suitable Employees" })).toBeDisabled();
});

it("keeps deterministic candidates when the optional analyst is unavailable", async () => {
  request.mockResolvedValueOnce(json(results)).mockImplementationOnce(async (_, options) => json({
    project_id: 7, project_version: 1, workforce_fingerprint: results.workforce_fingerprint,
    criteria_fingerprint: results.criteria_fingerprint, status: "unavailable",
    conversation_id: "thread", message_id: "message", client_turn_id: JSON.parse(String(options?.body)).client_turn_id,
    summary: "Gemma is unavailable right now.", details: [], suggested_next_steps: [],
  }));
  render(<ProjectRecommendations project={project} />);
  await userEvent.click(screen.getByRole("button", { name: "Find Suitable Employees" }));
  await screen.findByText("Fictional Employee");
  await userEvent.click(screen.getByRole("button", { name: "Who is the closest match?" }));
  await userEvent.click(screen.getByRole("button", { name: "Send" }));
  expect(await screen.findByText("Gemma is unavailable right now.")).toBeInTheDocument();
  expect(screen.getByText("Fictional Employee")).toBeInTheDocument();
  expect(screen.getByText("Near match")).toBeInTheDocument();
});

it("invalidates old recommendations on analyst conflict and refreshes only on demand", async () => {
  request.mockResolvedValueOnce(json(results)).mockResolvedValueOnce(json({},409))
    .mockResolvedValueOnce(json({ ...results, generated_at: "2026-11-17T13:00:00Z", workforce_fingerprint: "c".repeat(64) }));
  render(<ProjectRecommendations project={project} />);
  await userEvent.click(screen.getByRole("button", { name: "Find Suitable Employees" }));
  await screen.findByText("Fictional Employee");
  await userEvent.click(screen.getByRole("button", { name: "Who is the closest match?" }));
  await userEvent.click(screen.getByRole("button", { name: "Send" }));
  await screen.findByText(/Staffing evidence is outdated/);
  expect(screen.queryByText("Fictional Employee")).not.toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Refresh recommendations" })).toBeEnabled();
  expect(request).toHaveBeenCalledTimes(2);
  await userEvent.click(screen.getByRole("button", { name: "Refresh recommendations" }));
  expect(await screen.findByText("Fictional Employee")).toBeInTheDocument();
  expect(request).toHaveBeenCalledTimes(3);
});

it("keeps certification inputs out of Staffing", async () => {
  request.mockResolvedValue(json(results));
  render(<ProjectRecommendations project={project} />);
  expect(screen.queryByText("Advanced filters")).not.toBeInTheDocument();
  expect(screen.queryByLabelText(/Certification title|Certification issuer/)).not.toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Find Suitable Employees" }));
  expect(await screen.findByText("Fictional Employee")).toBeInTheDocument();
  expect(JSON.parse(request.mock.calls[0][1]?.body as string)).not.toHaveProperty("required_certifications");
});

it("offers explicit reload on conflict and recovers when a newer version arrives", async () => {
  const reload = vi.fn();
  request.mockResolvedValueOnce(json({},409)).mockResolvedValueOnce(json({ ...results, project_version: 2 }));
  const view = render(<ProjectRecommendations project={project} onReloadProject={reload} />);
  await userEvent.click(screen.getByRole("button", { name: "Find Suitable Employees" }));
  await screen.findByRole("alert");
  await userEvent.click(screen.getByRole("button", { name: "Reload saved project" }));
  expect(reload).toHaveBeenCalledTimes(1);
  view.rerender(<ProjectRecommendations project={{ ...project, version: 2 }} onReloadProject={reload} />);
  expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Find Suitable Employees" }));
  expect(await screen.findByText("Fictional Employee")).toBeInTheDocument();
});

it.each([
  { employee: "Fictional Employee", id: 4, eligible: true },
  { employee: "Near match", id: 5, eligible: false },
])("uses eligibility to enable or disable the Invite button for $employee", async ({ employee, id, eligible }) => {
  request.mockImplementation(async path => path.endsWith("/invitations")
    ? json({ id: 1, status: "PENDING", invited_at: "2026-11-24T10:00:00Z" }, 201)
    : json({ ...results, required_allocation: 50 }));
  const user = userEvent.setup();
  render(<ProjectRecommendations project={project} />);
  await user.click(screen.getByRole("button", { name: "Find Suitable Employees" }));
  const invite = await screen.findByRole("button", { name: `Invite ${employee}` });
  expect(invite.parentElement?.previousElementSibling).toHaveClass("candidate-skills-text");
  expect(invite.closest(".candidate-skills-action")?.parentElement).toHaveTextContent("Required skills");
  expect(within(invite.closest("li")!).getAllByRole("button", { name: /^Invite/ })).toHaveLength(1);
  if (!eligible) {
    expect(invite).toBeDisabled();
    await user.click(invite);
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(request.mock.calls.some(([path]) => path.endsWith("/invitations"))).toBe(false);
    return;
  }
  expect(invite).toBeEnabled();
  await user.click(invite);
  const modal = screen.getByRole("dialog", { name: "Invite employee" });
  expect(within(modal).getByText(/Portal.*Engineer/)).toBeVisible();
  expect(within(modal).getByText(/Eligible for the recommended allocation/)).toBeVisible();
  expect(within(modal).getByLabelText("Allocation (%)")).toHaveValue(50);
  expect(request.mock.calls.filter(([path]) => path.endsWith("/invitations"))).toHaveLength(0);
  await user.click(within(modal).getByRole("button", { name: "Send invitation" }));
  expect(await within(modal).findByRole("status")).toHaveTextContent(`A pending invitation was created for ${employee}`);
  const [, options] = request.mock.calls.find(([path]) => path === "/manager/projects/7/invitations")!;
  expect(JSON.parse(String(options?.body))).toEqual({
    employee_id: id, project_version: 1, staffing_index: 0, role: "Engineer", allocation: 50,
  });
});
