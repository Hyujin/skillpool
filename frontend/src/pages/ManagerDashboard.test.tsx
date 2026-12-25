import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { authFetch } from "../api/authFetch";
import ManagerDashboard from "./ManagerDashboard";

vi.mock("../api/authFetch", () => ({ authFetch: vi.fn() }));
const request = vi.mocked(authFetch);
const employee = { id: 1, full_name: "Demo Manager", email: "manager@example.com", role: "manager", is_active: true };
const project = {
  id: 7, created_by: 1, version: 1, name: "Delivery portal", client_name: "Example client", description: "Build a portal",
  start_date: "2026-12-01", end_date: "2027-03-01", status: "Planning", work_arrangement: "Hybrid", location: "Manila",
  skills: [{ skill_id: 5, priority: "mandatory", proficiency: "Advanced" }],
  staffing: [{ role: "Engineer", seniority: "Senior", headcount: 2 }],
  critical_periods: [{ name: "Launch", start_date: "2027-02-20", end_date: "2027-03-01", importance: "critical" }],
};
const catalog = [{ id: 5, name: "Python" }, { id: 6, name: "React" }];
const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

function mockReads(projects = [project]) {
  request.mockImplementation(async path => {
    if (path === "/manager/projects") return json(projects);
    if (path === "/skills") return json(catalog);
    throw new Error(`Unexpected request: ${path}`);
  });
}
function renderDashboard() {
  const onLogout = vi.fn();
  const view = render(<MemoryRouter><ManagerDashboard employee={employee} onLogout={onLogout} /></MemoryRouter>);
  return { ...view, user: userEvent.setup(), onLogout };
}
async function loaded() {
  await waitFor(() => expect(screen.queryByText("Loading your projects…")).not.toBeInTheDocument());
}
function dates() {
  fireEvent.change(screen.getByLabelText("Start date"), { target: { value: "2026-12-01" } });
  fireEvent.change(screen.getByLabelText("End date"), { target: { value: "2027-03-01" } });
}
function mutationCalls() { return request.mock.calls.filter(([, options]) => ["POST", "PUT"].includes(options?.method ?? "")); }

beforeEach(() => {
  request.mockReset(); mockReads();
  vi.spyOn(window, "confirm").mockReturnValue(true);
});
afterEach(() => { vi.restoreAllMocks(); });

it("opens on-demand recommendations and marks them outdated during editing", async () => {
  const { user } = renderDashboard();
  await loaded();
  await user.click(screen.getByRole("button", { name: "Open Staffing" }));
  const panel = screen.getByRole("region", { name: "Employee recommendations" });
  expect(request.mock.calls.filter(([path]) => String(path).endsWith("/recommendations"))).toHaveLength(0);
  request.mockResolvedValueOnce(json({ project_id: 7, project_version: 1, generated_at: "2026-11-17T12:00:00Z", staffing_role: "Engineer",
    eligible_count: 0, near_match_count: 0, candidates: [], near_matches: [], effective_weights: {}, warnings: [] }));
  await user.click(within(panel).getByRole("button", { name: "Find Suitable Employees" }));
  await within(panel).findByText("No eligible employees meet all constraints.");
  await user.click(screen.getByRole("button", { name: "View & edit" }));
  expect(screen.getByRole("tab", { name: "Requirements" })).toHaveAttribute("aria-selected", "true");
  await user.click(screen.getByRole("tab", { name: "Staffing" }));
  expect(within(panel).getByText(/Recommendations are outdated/)).toBeVisible();
  expect(within(panel).getByRole("button", { name: "Refresh recommendations" })).toBeDisabled();
});

it("offers recommendations immediately after a successful project save", async () => {
  const { user } = renderDashboard(); await loaded();
  await user.click(screen.getByRole("button", { name: "View & edit" }));
  request.mockResolvedValueOnce(json({ ...project, version: 2 }));
  await user.click(screen.getByRole("button", { name: "Save project" }));
  const panel = await screen.findByRole("region", { name: "Employee recommendations" });
  expect(within(panel).getByRole("button", { name: "Find Suitable Employees" })).toBeEnabled();
  expect(request.mock.calls.filter(([path]) => String(path).endsWith("/recommendations"))).toHaveLength(0);
});

describe("Manager project workspace", () => {
  it("loads owned project briefs and shows planning totals", async () => {
    renderDashboard();
    expect(screen.getByRole("status")).toHaveTextContent("Loading");
    expect(await screen.findByRole("heading", { name: project.name })).toBeInTheDocument();
    const overview = screen.getByRole("region", { name: "Project overview" });
    expect(within(overview).getByText("Planned headcount").parentElement).toHaveTextContent("2");
    expect(screen.getByText("Python · required")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "My employee profile" })).toHaveAttribute("href", "/dashboard");
  });

  it("offers a first-project action for an empty account", async () => {
    mockReads([]);
    const { user } = renderDashboard();
    await loaded();
    expect(screen.getByRole("heading", { name: "Plan your first project" })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Create project" }));
    expect(screen.getByLabelText("Project name")).toHaveValue("");
  });

  it("filters by client text and status without requesting data again", async () => {
    mockReads([project, { ...project, id: 8, name: "Internal tool", client_name: "Operations", status: "Completed" }]);
    const { user } = renderDashboard();
    await loaded();
    await user.type(screen.getByLabelText("Search"), "Operations");
    expect(screen.queryByRole("heading", { name: project.name })).not.toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Internal tool" })).toBeInTheDocument();
    await user.selectOptions(screen.getByLabelText("Status"), "Active");
    expect(screen.getByText("No matching projects")).toBeInTheDocument();
    await user.clear(screen.getByLabelText("Search"));
    await user.selectOptions(screen.getByLabelText("Status"), "All");
    expect(screen.getByRole("heading", { name: project.name })).toBeInTheDocument();
    expect(request).toHaveBeenCalledTimes(2);
  });

  it("creates a brief with skill, staffing, and critical-period requirements", async () => {
    mockReads([]);
    renderDashboard();
    await loaded();
    fireEvent.click(screen.getByRole("button", { name: "+ Create project" }));
    fireEvent.change(screen.getByLabelText("Project name"), { target: { value: "New delivery" } });
    dates();
    fireEvent.change(screen.getByLabelText("Work arrangement"), { target: { value: "Hybrid" } });
    fireEvent.change(screen.getByLabelText("Location (required)"), { target: { value: "Manila" } });
    fireEvent.click(screen.getByRole("button", { name: "Expand All" }));
    fireEvent.click(screen.getByRole("button", { name: "+ Add skill" }));
    fireEvent.change(screen.getByLabelText("Skill", { exact: true }), { target: { value: "5" } });
    fireEvent.change(screen.getByLabelText("Minimum proficiency"), { target: { value: "Advanced" } });
    fireEvent.click(screen.getByRole("button", { name: "+ Add role" }));
    fireEvent.change(screen.getByLabelText("Role", { exact: true }), { target: { value: "Engineer" } });
    fireEvent.change(screen.getByLabelText("Headcount"), { target: { value: "2" } });
    fireEvent.click(screen.getByRole("button", { name: "Add role skill" }));
    fireEvent.change(screen.getByLabelText("Role skill", { exact: true }), { target: { value: "6" } });
    fireEvent.change(screen.getByLabelText("Role skill priority"), { target: { value: "secondary" } });
    expect(screen.getByText("React is missing from the project's technologies.")).toBeVisible();
    fireEvent.click(screen.getByRole("button", { name: "Add to Project Skills" }));
    expect(screen.queryByText("React is missing from the project's technologies.")).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "+ Add period" }));
    fireEvent.change(screen.getByLabelText("Milestone"), { target: { value: "Launch" } });
    fireEvent.change(screen.getByLabelText("Start", { exact: true }), { target: { value: "2027-02-20" } });
    fireEvent.change(screen.getByLabelText("End", { exact: true }), { target: { value: "2027-03-01" } });
    fireEvent.change(screen.getByLabelText("Importance"), { target: { value: "critical" } });
    request.mockImplementationOnce(async (path, options) => {
      expect(path).toBe("/manager/projects");
      expect(options?.method).toBe("POST");
      const body = JSON.parse(String(options?.body));
      expect(body.skills).toEqual([{ skill_id: 5, priority: "mandatory", proficiency: "Advanced" },
        { skill_id: 6, priority: "secondary", proficiency: "Intermediate" }]);
      expect(body.staffing).toEqual([{ role: "Engineer", seniority: "Any", headcount: 2,
        skills: [{ skill_id: 6, priority: "secondary", proficiency: "Intermediate" }] }]);
      expect(body.critical_periods[0]).toEqual(project.critical_periods[0]);
      expect(body).not.toHaveProperty("created_by");
      expect(body).not.toHaveProperty("version");
      return json({ ...body, id: 9, created_by: 1, version: 1 }, 201);
    });
    fireEvent.click(screen.getByRole("button", { name: "Save project" }));
    expect(await screen.findByRole("heading", { name: "New delivery" })).toBeInTheDocument();
    expect(screen.getByText(/saved successfully/)).toBeVisible();
  });

  it.each(["Add All Missing to Project Skills", "Keep All Role Only", "Keep Role Only"])(
    "saves shared role skill differences through %s", async action => {
      const staffing = [
        { ...project.staffing[0], skills: [{ skill_id: 6, priority: "mandatory", proficiency: "Expert", minimum_years: 4 }] },
        { ...project.staffing[0], role: "QA", skills: [{ skill_id: 6, priority: "secondary", proficiency: "Beginner" }] },
      ];
      mockReads([{ ...project, staffing }]);
      renderDashboard();
      fireEvent.click(await screen.findByRole("button", { name: "View & edit" }));
      fireEvent.click(screen.getByRole("button", { name: "Staffing Requirements" }));
      const save = screen.getByRole("button", { name: "Save project" });
      expect(screen.getAllByText("React is missing from the project's technologies.")).toHaveLength(2);
      if (action === "Keep Role Only") {
        fireEvent.click(screen.getAllByRole("button", { name: action })[0]);
        expect(screen.queryByText("React is missing from the project's technologies.")).not.toBeInTheDocument();
      } else {
        fireEvent.click(save);
        expect(mutationCalls()).toHaveLength(0);
        const review = screen.getByRole("group", { name: "Review role-only skills" });
        expect(within(review).getAllByRole("listitem")).toHaveLength(1);
        expect(within(review).getByRole("listitem")).toHaveTextContent("React");
        fireEvent.click(within(review).getByRole("button", { name: action }));
      }
      request.mockImplementationOnce(async (path, options) => {
        expect(path).toBe("/manager/projects/7");
        expect(options?.method).toBe("PUT");
        const body = JSON.parse(String(options?.body));
        expect(body.staffing).toEqual(staffing);
        expect(body.skills.map((skill: { skill_id: number }) => skill.skill_id))
          .toEqual(action === "Add All Missing to Project Skills" ? [5, 6] : [5]);
        return json({ ...body, id: 7, created_by: 1, version: 2 });
      });
      fireEvent.click(save);
      expect(await screen.findByText("Delivery portal saved successfully.")).toBeVisible();
      expect(mutationCalls()).toHaveLength(1);
    },
  );

  it("prefills and updates a brief, including removing requirements", async () => {
    const { user } = renderDashboard();
    await loaded();
    await user.click(screen.getByRole("button", { name: "View & edit" }));
    expect(screen.getByLabelText("Project name")).toHaveValue(project.name);
    expect(screen.getByLabelText("Location (required)")).toHaveValue("Manila");
    await user.selectOptions(screen.getByLabelText("Status"), "Active");
    fireEvent.click(screen.getByRole("button", { name: "Expand All" }));
    await user.click(screen.getByRole("button", { name: "Remove skill 1" }));
    await user.click(screen.getByRole("button", { name: "Remove staffing role 1" }));
    await user.click(screen.getByRole("button", { name: "Remove period 1" }));
    request.mockImplementationOnce(async (path, options) => {
      expect(path).toBe("/manager/projects/7");
      expect(options?.method).toBe("PUT");
      const body = JSON.parse(String(options?.body));
      expect(body).not.toHaveProperty("id");
      expect(body.version).toBe(1);
      expect(body.skills).toEqual([]);
      expect(body.staffing).toEqual([]);
      expect(body.critical_periods).toEqual([]);
      return json({ ...body, id: 7, created_by: 1, version: 2 });
    });
    await user.click(screen.getByRole("button", { name: "Save project" }));
    expect(await screen.findByText("Active", { selector: ".manager-status" })).toBeInTheDocument();
    expect(screen.getAllByRole("heading", { name: project.name })).toHaveLength(1);
  });

  it("cancels editing without changing the saved list", async () => {
    const { user } = renderDashboard();
    await loaded();
    await user.click(screen.getByRole("button", { name: "View & edit" }));
    await user.clear(screen.getByLabelText("Project name"));
    await user.type(screen.getByLabelText("Project name"), "Unsaved change");
    await user.click(screen.getByRole("button", { name: "Cancel" }));
    expect(screen.getByRole("heading", { name: project.name })).toBeInTheDocument();
    expect(mutationCalls()).toHaveLength(0);
  });

  it("keeps entered details after a validation error and allows retry", async () => {
    const { user } = renderDashboard();
    await loaded();
    await user.click(screen.getByRole("button", { name: "View & edit" }));
    request.mockResolvedValueOnce(json({ detail: [{ msg: "Location is required" }] }, 422));
    await user.click(screen.getByRole("button", { name: "Save project" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Location is required");
    expect(screen.getByLabelText("Project name")).toHaveValue(project.name);
    request.mockResolvedValueOnce(json(project));
    await user.click(screen.getByRole("button", { name: "Save project" }));
    expect(await screen.findByRole("heading", { name: project.name })).toBeInTheDocument();
  });

  it("recovers from a failed initial load with Retry", async () => {
    request.mockRejectedValueOnce(new Error("Network unavailable"));
    const { user } = renderDashboard();
    expect(await screen.findByRole("alert")).toHaveTextContent("Network unavailable");
    await user.click(screen.getByRole("button", { name: "Retry" }));
    expect(await screen.findByRole("heading", { name: project.name })).toBeInTheDocument();
  });

  it("blocks duplicate submissions while saving", async () => {
    const { user } = renderDashboard();
    await loaded();
    await user.click(screen.getByRole("button", { name: "View & edit" }));
    let finish!: (response: Response) => void;
    request.mockImplementationOnce(() => new Promise<Response>(resolve => { finish = resolve; }));
    await user.click(screen.getByRole("button", { name: "Save project" }));
    expect(screen.getByRole("button", { name: "Saving…" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Cancel" })).toBeDisabled();
    await user.click(screen.getByRole("button", { name: "Saving…" }));
    expect(mutationCalls()).toHaveLength(1);
    await act(async () => finish(json(project)));
    expect(await screen.findByRole("heading", { name: project.name })).toBeInTheDocument();
  });

  it("requires project dates and onsite location before submitting", async () => {
    const { user } = renderDashboard();
    await loaded();
    await user.click(screen.getByRole("button", { name: "+ Create project" }));
    await user.type(screen.getByLabelText("Project name"), "Onsite project");
    await user.click(screen.getByRole("button", { name: "Save project" }));
    expect(screen.getByLabelText("Start date")).toBeInvalid();
    dates();
    await user.selectOptions(screen.getByLabelText("Work arrangement"), "Onsite");
    await user.click(screen.getByRole("button", { name: "Save project" }));
    expect(screen.getByLabelText("Location (required)")).toBeInvalid();
    expect(mutationCalls()).toHaveLength(0);
  });

  it("signs out through the shared session handler", async () => {
    const { user, onLogout } = renderDashboard();
    await loaded();
    await user.click(screen.getByRole("button", { name: "Sign Out" }));
    expect(onLogout).toHaveBeenCalledOnce();
  });

  it("disables Create project throughout an in-flight save", async () => {
    const { user } = renderDashboard();
    await loaded();
    await user.click(screen.getByRole("button", { name: "View & edit" }));
    let finish!: (response: Response) => void;
    request.mockImplementationOnce(() => new Promise<Response>(resolve => { finish = resolve; }));
    await user.click(screen.getByRole("button", { name: "Save project" }));
    const create = screen.getByRole("button", { name: "+ Create project" });
    expect(create).toBeDisabled();
    await user.click(create);
    expect(screen.getByRole("heading", { name: "Edit project" })).toBeInTheDocument();
    expect(screen.getByLabelText("Project name")).toHaveValue(project.name);
    expect(mutationCalls()).toHaveLength(1);
    await act(async () => finish(json(project)));
    expect(await screen.findByRole("heading", { name: project.name })).toBeInTheDocument();
    expect(create).toBeEnabled();
  });

  it("preserves unsaved edits when switching to Create project is declined", async () => {
    const { user } = renderDashboard();
    await loaded();
    await user.click(screen.getByRole("button", { name: "View & edit" }));
    await user.type(screen.getByLabelText("Project name"), " revised");
    vi.mocked(window.confirm).mockReturnValue(false);
    await user.click(screen.getByRole("button", { name: "+ Create project" }));
    expect(window.confirm).toHaveBeenCalledWith("Discard your unsaved project changes?");
    expect(screen.getByRole("heading", { name: "Edit project" })).toBeInTheDocument();
    expect(screen.getByLabelText("Project name")).toHaveValue(`${project.name} revised`);
    expect(mutationCalls()).toHaveLength(0);
  });

  it("switches to a clean create form after confirming discard", async () => {
    const { user } = renderDashboard();
    await loaded();
    await user.click(screen.getByRole("button", { name: "View & edit" }));
    // Nested requirements count as unsaved edits too.
    fireEvent.click(screen.getByRole("button", { name: "Project Technologies" }));
    await user.selectOptions(screen.getByLabelText("Minimum proficiency"), "Expert");
    await user.click(screen.getByRole("button", { name: "+ Create project" }));
    expect(window.confirm).toHaveBeenCalledOnce();
    expect(screen.getByRole("heading", { name: "Create project" })).toBeInTheDocument();
    expect(screen.getByLabelText("Project name")).toHaveValue("");
    expect(screen.queryByLabelText("Minimum proficiency")).not.toBeInTheDocument();
  });

  it("does not prompt when switching from unchanged or reverted edits", async () => {
    const { user } = renderDashboard();
    await loaded();
    await user.click(screen.getByRole("button", { name: "View & edit" }));
    fireEvent.click(screen.getByRole("button", { name: "Project Technologies" }));
    await user.selectOptions(screen.getByLabelText("Minimum proficiency"), "Expert");
    await user.selectOptions(screen.getByLabelText("Minimum proficiency"), "Advanced");
    await user.click(screen.getByRole("button", { name: "+ Create project" }));
    expect(window.confirm).not.toHaveBeenCalled();
    expect(screen.getByLabelText("Project name")).toHaveValue("");
  });

  it("toggles the four panels and preserves saved budgets while editing salary grades", async () => {
    const projectBudget = { amount: "125000.50", currency: "PHP", unit: "total" };
    const roleBudget = { amount: "45000", currency: "PHP", unit: "monthly" };
    const savedProject = { ...project, budget: projectBudget, staffing: [
      { ...project.staffing[0], budget: roleBudget, salary_grades: { minimum: 10, maximum: 14 } },
    ] };
    mockReads([savedProject]);
    renderDashboard();
    fireEvent.click(await screen.findByRole("button", { name: "View & edit" }));
    const details = screen.getByRole("button", { name: "Project Details" });
    const staffing = screen.getByRole("button", { name: "Staffing Requirements" });
    const panels = [details, staffing, screen.getByRole("button", { name: "Project Technologies" }),
      screen.getByRole("button", { name: "Important Project Milestones" })];
    expect(screen.queryByRole("button", { name: "Budget & Cost Estimates" })).not.toBeInTheDocument();
    expect(details).toHaveAttribute("aria-expanded", "true");
    expect(staffing).toHaveAttribute("aria-expanded", "false");
    fireEvent.click(staffing);
    expect(details).toHaveAttribute("aria-expanded", "true");
    expect(screen.getByLabelText("Minimum salary grade")).toHaveValue("10");
    expect(screen.getByLabelText("Maximum salary grade")).toHaveValue("14");
    fireEvent.change(screen.getByLabelText("Preferred salary grade"), { target: { value: "12" } });
    fireEvent.click(screen.getByRole("button", { name: "Collapse All" }));
    for (const panel of panels) expect(panel).toHaveAttribute("aria-expanded", "false");
    fireEvent.click(screen.getByRole("button", { name: "Expand All" }));
    for (const panel of panels) expect(panel).toHaveAttribute("aria-expanded", "true");
    expect(screen.queryByLabelText(/budget/i)).not.toBeInTheDocument();
    expect(screen.getByLabelText("Preferred salary grade")).toHaveValue("12");
    request.mockImplementationOnce(async (_, options) => {
      const body = JSON.parse(String(options?.body));
      expect(body.budget).toEqual(projectBudget);
      expect(body.staffing[0].salary_grades).toEqual({ minimum: 10, maximum: 14, preferred: 12 });
      expect(body.staffing[0].budget).toEqual(roleBudget);
      return json({ ...project, ...body, version: 2 });
    });
    fireEvent.click(screen.getByRole("button", { name: "Save project" }));
    expect(await screen.findByText("Delivery portal saved successfully.")).toBeVisible();
  });

  it("reopens invalid collapsed sections and exposes errors on their headers", async () => {
    renderDashboard();
    fireEvent.click(await screen.findByRole("button", { name: "View & edit" }));
    const staffing = screen.getByRole("button", { name: "Staffing Requirements" });
    const milestones = screen.getByRole("button", { name: "Important Project Milestones" });
    const save = screen.getByRole("button", { name: "Save project" });
    fireEvent.click(staffing);
    fireEvent.change(screen.getByLabelText("Role", { exact: true }), { target: { value: "" } });
    fireEvent.click(staffing);
    fireEvent.click(save);
    expect(staffing).toHaveAttribute("aria-expanded", "true");
    expect(mutationCalls()).toHaveLength(0);
    fireEvent.click(staffing);
    expect(staffing).toHaveAccessibleDescription(/Role/);
    fireEvent.change(screen.getByLabelText("Role", { exact: true }), { target: { value: "Engineer" } });
    request.mockResolvedValueOnce(json({ detail: [
      { loc: ["body", "critical_periods", 0, "start_date"], msg: "Check milestone date" },
    ] }, 422));
    fireEvent.click(save);
    await waitFor(() => expect(milestones).toHaveAttribute("aria-expanded", "true"));
    fireEvent.click(milestones);
    expect(milestones).toHaveAccessibleDescription("Start date: Check milestone date");
  });

  it("keeps role drafts and accordion state when another role is removed", async () => {
    const saved = { ...project, staffing: [
      project.staffing[0], { role: "QA", seniority: "Lead", headcount: 3, skills: [] },
    ] };
    mockReads([saved]);
    renderDashboard();
    fireEvent.click(await screen.findByRole("button", { name: "View & edit" }));
    fireEvent.click(screen.getByRole("button", { name: "Staffing Requirements" }));
    const first = screen.getByRole("button", { name: /1\. Engineer.*Senior.*Headcount: 2/ });
    const second = screen.getByRole("button", { name: /2\. QA.*Lead.*Headcount: 3/ });
    const qa = screen.getByRole("region", { name: /2\. QA/ });
    fireEvent.change(within(qa).getByLabelText("Preferred salary grade"), { target: { value: "14" } });
    fireEvent.click(second);
    expect(second).toHaveAttribute("aria-expanded", "false");
    expect(first).toHaveAttribute("aria-expanded", "true");
    fireEvent.click(screen.getByRole("button", { name: "Remove staffing role 1" }));
    const remaining = screen.getByRole("button", { name: /1\. QA.*Headcount: 3/ });
    expect(remaining).toHaveAttribute("aria-expanded", "false");
    fireEvent.click(remaining);
    expect(screen.getByLabelText("Preferred salary grade")).toHaveValue("14");
  });

  it("opens only the affected role for native and server validation errors", async () => {
    const saved = { ...project, staffing: [
      project.staffing[0], { role: "QA", seniority: "Lead", headcount: 3, skills: [] },
    ] };
    mockReads([saved]);
    renderDashboard();
    fireEvent.click(await screen.findByRole("button", { name: "View & edit" }));
    const staffing = screen.getByRole("button", { name: "Staffing Requirements" });
    fireEvent.click(staffing);
    const first = screen.getByRole("button", { name: /1\. Engineer/ });
    const second = screen.getByRole("button", { name: /2\. QA/ });
    const qa = screen.getByRole("region", { name: /2\. QA/ });
    const headcount = within(qa).getByLabelText("Headcount");
    fireEvent.change(headcount, { target: { value: "0" } });
    fireEvent.click(first);
    fireEvent.click(second);
    fireEvent.click(staffing);
    const save = screen.getByRole("button", { name: "Save project" });
    fireEvent.click(save);
    expect(staffing).toHaveAttribute("aria-expanded", "true");
    expect(first).toHaveAttribute("aria-expanded", "false");
    expect(second).toHaveAttribute("aria-expanded", "true");
    expect(mutationCalls()).toHaveLength(0);
    fireEvent.click(second);
    expect(second).toHaveAccessibleDescription(/Headcount/);
    fireEvent.change(headcount, { target: { value: "3" } });
    request.mockResolvedValueOnce(json({ detail: [
      { loc: ["body", "staffing", 0, "salary_grades"], msg: "Check salary grade range" },
    ] }, 422));
    fireEvent.click(save);
    await waitFor(() => expect(first).toHaveAttribute("aria-expanded", "true"));
    expect(second).toHaveAttribute("aria-expanded", "false");
    fireEvent.click(first);
    expect(first).toHaveAccessibleDescription("Salary grades: Check salary grade range");
  });

  it("shows each rejected staffing field once in the affected role card", async () => {
    renderDashboard();
    fireEvent.click(await screen.findByRole("button", { name: "View & edit" }));
    request.mockResolvedValueOnce(json({ detail: [
      { type: "extra_forbidden", loc: ["body", "staffing", 0, "skills"], msg: "Extra inputs are not permitted" },
      { type: "extra_forbidden", loc: ["body", "staffing", 0, "salary_grades"], msg: "Extra inputs are not permitted" },
    ] }, 422));
    fireEvent.click(screen.getByRole("button", { name: "Save project" }));
    const role = await screen.findByRole("region", { name: /1\. Engineer/ });
    const alert = within(role).getByRole("alert");
    expect(alert).toHaveTextContent("Role skills: Extra inputs are not permitted");
    expect(alert).toHaveTextContent("Salary grades: Extra inputs are not permitted");
    expect(screen.getAllByText(/Extra inputs are not permitted/)).toEqual([alert]);
  });

  it("does not reset an existing create draft when Create project is clicked again", async () => {
    const { user } = renderDashboard();
    await loaded();
    await user.click(screen.getByRole("button", { name: "+ Create project" }));
    await user.type(screen.getByLabelText("Project name"), "My draft");
    await user.click(screen.getByRole("button", { name: "+ Create project" }));
    expect(screen.getByLabelText("Project name")).toHaveValue("My draft");
    expect(window.confirm).not.toHaveBeenCalled();
  });

  it("requires explicit discard before leaving a create draft to edit a project", async () => {
    const { user } = renderDashboard();
    await loaded();
    await user.click(screen.getByRole("button", { name: "+ Create project" }));
    await user.type(screen.getByLabelText("Project name"), "My draft");
    vi.mocked(window.confirm).mockReturnValue(false);
    await user.click(screen.getByRole("button", { name: "Cancel" }));
    expect(screen.getByLabelText("Project name")).toHaveValue("My draft");
    vi.mocked(window.confirm).mockReturnValue(true);
    await user.click(screen.getByRole("button", { name: "Cancel" }));
    await user.click(screen.getByRole("button", { name: "View & edit" }));
    expect(screen.getByLabelText("Project name")).toHaveValue(project.name);
    expect(window.confirm).toHaveBeenCalledTimes(2);
  });

  it("keeps a failed save editable and re-enables Create project", async () => {
    const { user } = renderDashboard();
    await loaded();
    await user.click(screen.getByRole("button", { name: "View & edit" }));
    request.mockRejectedValueOnce(new Error("Save failed"));
    await user.click(screen.getByRole("button", { name: "Save project" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Save failed");
    expect(screen.getByRole("button", { name: "+ Create project" })).toBeEnabled();
    expect(screen.getByLabelText("Project name")).toHaveValue(project.name);
  });

  it.each(["success", "failure"])("ignores a late save %s after leaving and reopening the workspace", async outcome => {
    const { user, rerender, onLogout } = renderDashboard();
    await loaded();
    await user.click(screen.getByRole("button", { name: "View & edit" }));
    let finish!: (response: Response) => void;
    let fail!: (error: Error) => void;
    request.mockImplementationOnce(() => new Promise<Response>((resolve, reject) => { finish = resolve; fail = reject; }));
    await user.click(screen.getByRole("button", { name: "Save project" }));

    // Navigation can unmount a workspace even while its HTTP request is pending.
    rerender(<MemoryRouter><ManagerDashboard key="reopened" employee={employee} onLogout={onLogout} /></MemoryRouter>);
    await loaded();
    await user.click(screen.getByRole("button", { name: "+ Create project" }));
    await user.type(screen.getByLabelText("Project name"), "New session draft");
    await act(async () => {
      if (outcome === "success") finish(json(project));
      else fail(new Error("Old session failed"));
    });
    expect(screen.getByRole("heading", { name: "Create project" })).toBeInTheDocument();
    expect(screen.getByLabelText("Project name")).toHaveValue("New session draft");
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect(screen.queryByText(`${project.name} saved successfully.`)).not.toBeInTheDocument();
  });

  it("keeps a conflicted draft and never retries with a newer version automatically", async () => {
    const { user } = renderDashboard();
    await loaded();
    await user.click(screen.getByRole("button", { name: "View & edit" }));
    await user.type(screen.getByLabelText("Project name"), " local draft");
    request.mockResolvedValueOnce(json({ detail: { code: "project_version_conflict", message: "Changed" } }, 409));
    await user.click(screen.getByRole("button", { name: "Save project" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Your unsaved draft has been kept");
    expect(screen.getByLabelText("Project name")).toHaveValue(`${project.name} local draft`);
    expect(screen.getByRole("button", { name: "Save project" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Reload latest project" })).toBeEnabled();
    expect(mutationCalls()).toHaveLength(1);
    expect(JSON.parse(String(mutationCalls()[0][1]?.body)).version).toBe(1);
    expect(request).toHaveBeenCalledTimes(3);
    expect(screen.queryByText(/saved successfully/)).not.toBeInTheDocument();
  });

  it("preserves a conflicted draft when reload confirmation is declined", async () => {
    const { user } = renderDashboard();
    await loaded();
    await user.click(screen.getByRole("button", { name: "View & edit" }));
    await user.type(screen.getByLabelText("Project name"), " local draft");
    request.mockResolvedValueOnce(json({}, 409));
    await user.click(screen.getByRole("button", { name: "Save project" }));
    vi.mocked(window.confirm).mockReturnValue(false);
    await user.click(screen.getByRole("button", { name: "Reload latest project" }));
    expect(window.confirm).toHaveBeenCalledWith("Reload the latest saved project and discard your unsaved changes?");
    expect(screen.getByLabelText("Project name")).toHaveValue(`${project.name} local draft`);
    expect(request).toHaveBeenCalledTimes(3);
  });

  it("reloads only after confirmation and uses the refreshed version on the next save", async () => {
    const { user } = renderDashboard();
    await loaded();
    await user.click(screen.getByRole("button", { name: "View & edit" }));
    request.mockResolvedValueOnce(json({}, 409));
    await user.click(screen.getByRole("button", { name: "Save project" }));
    const latest = { ...project, name: "Server revision", version: 3 };
    request.mockResolvedValueOnce(json([latest]));
    await user.click(screen.getByRole("button", { name: "Reload latest project" }));
    await waitFor(() => expect(screen.getByLabelText("Project name")).toHaveValue("Server revision"));
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Reload latest project" })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Save project" })).toBeEnabled();
    await user.type(screen.getByLabelText("Project name"), " reviewed");
    request.mockImplementationOnce(async (_path, options) => {
      const payload = JSON.parse(String(options?.body));
      expect(payload.version).toBe(3);
      expect(payload.name).toBe("Server revision reviewed");
      return json({ ...latest, ...payload, version: 4 });
    });
    await user.click(screen.getByRole("button", { name: "Save project" }));
    expect(await screen.findByRole("heading", { name: "Server revision reviewed" })).toBeInTheDocument();
    expect(mutationCalls()).toHaveLength(2);
  });

  it.each(["network", "missing"])("keeps the draft when a confirmed reload fails: %s", async failure => {
    const { user } = renderDashboard();
    await loaded();
    await user.click(screen.getByRole("button", { name: "View & edit" }));
    await user.type(screen.getByLabelText("Project name"), " local draft");
    request.mockResolvedValueOnce(json({}, 409));
    await user.click(screen.getByRole("button", { name: "Save project" }));
    if (failure === "network") request.mockRejectedValueOnce(new Error("Network unavailable"));
    else request.mockResolvedValueOnce(json([]));
    await user.click(screen.getByRole("button", { name: "Reload latest project" }));
    await waitFor(() => expect(screen.getByRole("button", { name: "Reload latest project" })).toBeEnabled());
    expect(screen.getByRole("alert")).toHaveTextContent(failure === "network" ? "Network unavailable" : "no longer available");
    expect(screen.getByLabelText("Project name")).toHaveValue(`${project.name} local draft`);
    expect(screen.getByRole("button", { name: "Save project" })).toBeDisabled();
  });

  it.each(["success", "failure"])("ignores a late conflict reload %s after switching editors", async outcome => {
    const { user } = renderDashboard();
    await loaded();
    await user.click(screen.getByRole("button", { name: "View & edit" }));
    request.mockResolvedValueOnce(json({}, 409));
    await user.click(screen.getByRole("button", { name: "Save project" }));
    let finish!: (response: Response) => void;
    let fail!: (error: Error) => void;
    request.mockImplementationOnce(() => new Promise<Response>((resolve, reject) => { finish = resolve; fail = reject; }));
    await user.click(screen.getByRole("button", { name: "Reload latest project" }));
    expect(screen.getByLabelText("Project name")).toBeDisabled();
    await user.click(screen.getByRole("button", { name: "+ Create project" }));
    await user.type(screen.getByLabelText("Project name"), "New draft");
    await act(async () => {
      if (outcome === "success") finish(json([{ ...project, name: "Late server version", version: 2 }]));
      else fail(new Error("Old reload failed"));
    });
    expect(screen.getByRole("heading", { name: "Create project" })).toBeInTheDocument();
    expect(screen.getByLabelText("Project name")).toHaveValue("New draft");
    expect(screen.getByLabelText("Project name")).toBeEnabled();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("does not show a late save conflict in a newly opened workspace", async () => {
    const { user, rerender, onLogout } = renderDashboard();
    await loaded();
    await user.click(screen.getByRole("button", { name: "View & edit" }));
    let finish!: (response: Response) => void;
    request.mockImplementationOnce(() => new Promise<Response>(resolve => { finish = resolve; }));
    await user.click(screen.getByRole("button", { name: "Save project" }));
    rerender(<MemoryRouter><ManagerDashboard key="new-workspace" employee={employee} onLogout={onLogout} /></MemoryRouter>);
    await loaded();
    await user.click(screen.getByRole("button", { name: "+ Create project" }));
    await user.type(screen.getByLabelText("Project name"), "New session");
    await act(async () => finish(json({}, 409)));
    expect(screen.getByLabelText("Project name")).toHaveValue("New session");
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Reload latest project" })).not.toBeInTheDocument();
  });
});
