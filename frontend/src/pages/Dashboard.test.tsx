import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, expect, it, vi } from "vitest";
import { authFetch } from "../api/authFetch";
import Dashboard from "./Dashboard";

vi.mock("../api/authFetch", () => ({ authFetch: vi.fn() }));
const request = vi.mocked(authFetch);
const employee = { id: 1, full_name: "Fictional Employee", email: "employee@example.com", role: "employee", is_active: true };
const assignment = {
  project_id: 1, assignment_id: 1, name: "Official Project", source: "manager",
  role: "Engineer", start_date: "2025-01-01",
  assignment_start_date: "2025-01-06", assignment_end_date: "2025-06-30",
  assignment_status: "ACTIVE", allocation_percent: 60,
};
const reported = { ...assignment, project_id: 2, assignment_id: 2, name: "Portfolio Project", source: "employee" };
const json = (data: unknown) => new Response(JSON.stringify(data), { status: 200 });

beforeEach(() => {
  request.mockReset().mockImplementation(async path => {
    if (path === "/projects/me") return json([assignment, reported]);
    return json([]);
  });
});

it("navigates between active sections without refetching or losing overview data", async () => {
  const user = userEvent.setup();
  render(<MemoryRouter initialEntries={["/dashboard"]}><Dashboard employee={employee} onLogout={vi.fn()} /></MemoryRouter>);
  const nav = screen.getByRole("navigation", { name: "Employee sections" });
  const project = await screen.findByText("Official Project");
  const cards = screen.getAllByRole("heading", { name: /^(My Profile|My Skills|Certifications|Project Experience|Project invitations & inbox|Leave management)$/ });
  expect(cards.map(card => card.textContent)).toEqual([
    "My Profile", "Project invitations & inbox", "Leave management", "My Skills", "Certifications", "Project Experience",
  ]);
  expect(screen.getByText("Manager-assigned project")).toBeVisible();
  expect(project.closest("li")).toHaveTextContent(/2025-01-06.*2025-06-30.*60% allocation/);
  expect(screen.getByText("Self-reported project")).toBeVisible();
  expect(within(project.closest("li")!).queryByRole("button", { name: "Edit" })).not.toBeInTheDocument();
  expect(within(screen.getByText("Portfolio Project").closest("li")!).getByRole("button", { name: "Edit" })).toBeVisible();
  const initialRequests = request.mock.calls.length;

  await user.click(within(nav).getByRole("link", { name: "Skills & Certifications" }));
  expect(screen.getByRole("heading", { name: "My Skills" })).toBeVisible();
  expect(screen.getByRole("heading", { name: "Certifications" })).toBeVisible();
  expect(project).not.toBeVisible();
  await user.click(within(nav).getByRole("link", { name: "Project Experience" }));
  expect(project).toBeVisible();
  await user.click(within(nav).getByRole("link", { name: "Overview" }));
  expect(project).toBeVisible();
  expect(request).toHaveBeenCalledTimes(initialRequests);
});

it("shows only supported profile actions and labels planned sections without sending requests", async () => {
  const user = userEvent.setup();
  const logout = vi.fn();
  render(<MemoryRouter initialEntries={["/dashboard"]}><Dashboard employee={employee} onLogout={logout} /></MemoryRouter>);
  await screen.findByText("Official Project");
  const initialRequests = request.mock.calls.length;
  await user.click(screen.getByRole("link", { name: "Manage my profile" }));
  expect(screen.getByRole("heading", { name: "My Profile", level: 1 })).toBeVisible();
  expect(screen.getByText(employee.email)).toBeVisible();
  expect(screen.getByText("Phone number")).toBeVisible();
  expect(within(screen.getByRole("region", { name: "Personal details" })).getByText("Coming soon")).toBeVisible();
  expect(screen.queryByRole("textbox")).not.toBeInTheDocument();

  expect(screen.queryByRole("link", { name: /Leave Management/ })).not.toBeInTheDocument();
  expect(screen.queryByRole("textbox")).not.toBeInTheDocument();
  expect(request).toHaveBeenCalledTimes(initialRequests);
  expect(screen.queryByRole("link", { name: "Manager workspace" })).not.toBeInTheDocument();
  await user.click(screen.getByRole("button", { name: "Sign Out" }));
  expect(logout).toHaveBeenCalledOnce();
});

it("preserves existing direct links to the planned leave section", async () => {
  render(<MemoryRouter initialEntries={["/dashboard?section=leave"]}><Dashboard employee={employee} onLogout={vi.fn()} /></MemoryRouter>);
  expect(await screen.findByRole("heading", { name: "Leave Management", level: 1 })).toBeVisible();
  expect(within(screen.getByRole("region", { name: "Leave management" })).getByText("Coming soon")).toBeVisible();
});

it.each([
  ["Accept", "ACCEPTED", "Accepted", "Invitation accepted. No assignment was created."],
  ["Decline", "DECLINED", "Declined", "Invitation declined."],
])("shows a pending invitation and lets the employee choose %s", async (action, status, label, notice) => {
  const respond = request.getMockImplementation()!;
  const invitation = {
    id: 27, project_name: "Delivery portal", manager_name: "Fictional Manager", role_name: "Engineer",
    allocation_percent: 45, message: "Help with testing.", status: "PENDING",
    invited_at: "2026-11-24T10:00:00Z", responded_at: null,
  };
  request.mockImplementation(async (path, options) => {
    if (path === "/projects/me/invitations") return json([invitation]);
    if (path === "/projects/me/invitations/27") return json({ id: 27, status, responded_at: "2026-11-24T11:00:00Z" });
    return respond(path, options);
  });
  const user = userEvent.setup();
  render(<MemoryRouter><Dashboard employee={employee} onLogout={vi.fn()} /></MemoryRouter>);
  await user.click(screen.getByRole("link", { name: "Open invitation inbox" }));
  const inbox = within(screen.getByRole("region", { name: "Project invitations" }));
  expect(await inbox.findByRole("heading", { name: "Delivery portal" })).toBeVisible();
  expect(inbox.getByText(/Engineer.*45% allocation/)).toBeVisible();
  expect(inbox.getByText("Help with testing.")).toBeVisible();
  await user.click(inbox.getByRole("button", { name: action }));
  expect(await inbox.findByText(notice)).toBeVisible();
  expect(inbox.getByText(label)).toBeVisible();
  expect(inbox.queryByRole("button", { name: "Accept" })).not.toBeInTheDocument();
  expect(request).toHaveBeenCalledWith("/projects/me/invitations/27", expect.objectContaining({
    method: "PATCH", body: JSON.stringify({ status }),
  }));
});

it("opens the employee reply thread and keeps acceptance separate from sending", async () => {
  const respond = request.getMockImplementation()!;
  const opening = { id: 0, sender_name: "Fictional Manager", outgoing: false, body: "Join the project?", created_at: "2026-11-25T02:00:00Z" };
  let messages = [opening];
  request.mockImplementation(async (path, options) => {
    if (path === "/projects/me/invitations") return json([{
      id: 31, project_name: "Delivery portal", manager_name: opening.sender_name, role_name: "Engineer",
      allocation_percent: 45, message: opening.body, status: "PENDING", invited_at: opening.created_at, responded_at: null,
    }]);
    if (path === "/projects/invitations/31/messages") {
      if (options?.method === "POST") {
        const payload = JSON.parse(String(options.body));
        expect(payload.client_message_id).toBeTruthy();
        messages = [...messages, { id: 1, sender_name: employee.full_name, outgoing: true,
          body: payload.body, created_at: "2026-11-25T02:01:00Z" }];
        return json(messages[1]);
      }
      return json({ status: "PENDING", messages });
    }
    return respond(path, options);
  });
  const user = userEvent.setup();
  render(<MemoryRouter initialEntries={["/dashboard?section=inbox"]}><Dashboard employee={employee} onLogout={vi.fn()} /></MemoryRouter>);
  await user.click(await screen.findByRole("button", { name: "Reply" }));
  const list = await screen.findByRole("list", { name: "Conversation messages" });
  expect(within(list).getByText(opening.body)).toBeVisible();
  await user.type(screen.getByRole("textbox", { name: "Message" }), "Can we discuss dates?");
  await user.click(screen.getByRole("button", { name: "Send" }));
  expect(await within(list).findByText("Can we discuss dates?")).toBeVisible();
  expect(screen.getByRole("textbox", { name: "Message" })).toHaveValue("");
  expect(screen.getByRole("button", { name: "Accept" })).toBeVisible();
  expect(request.mock.calls.some(([, options]) => options?.method === "PATCH")).toBe(false);
});

it("lets the employee confirm exact proposed dates separately from accepting an invitation", async () => {
  const respond = request.getMockImplementation()!;
  let accepted = false;
  request.mockImplementation(async (path, options) => {
    if (path === "/projects/me/invitations") return json([{
      id: 31, project_name: "Delivery portal", manager_name: "Manager", role_name: "Engineer",
      allocation_percent: 45, message: null, status: "ACCEPTED", invited_at: "2026-11-25T02:00:00Z",
      responded_at: "2026-11-25T03:00:00Z", proposal_id: "fixture-proposal",
      proposed_start_date: "2027-01-04", proposed_end_date: "2027-01-29",
      dates_accepted_at: accepted ? "2026-11-25T04:00:00Z" : null,
    }]);
    if (path === "/projects/me/invitations/31/assignment-dates") {
      accepted = true;
      return new Response(null, { status: 204 });
    }
    return respond(path, options);
  });
  render(<MemoryRouter initialEntries={["/dashboard?section=inbox"]}><Dashboard employee={employee} onLogout={vi.fn()} /></MemoryRouter>);
  const button = await screen.findByRole("button", { name: "Confirm assignment dates" });
  expect(screen.getByText(/2027-01-04.*2027-01-29/)).toBeVisible();
  await userEvent.click(button);
  expect(await screen.findByText("Assignment dates confirmed.")).toBeVisible();
  expect(request).toHaveBeenCalledWith("/projects/me/invitations/31/assignment-dates", expect.objectContaining({
    method: "POST", body: JSON.stringify({ proposal_id: "fixture-proposal" }),
  }));
});

it.each([
  { action: "Accept changes", decision: "ACCEPTED", allocation: 80, notice: "Assignment terms updated." },
  { action: "Decline changes", decision: "DECLINED", allocation: 60, notice: "Change declined. Your assignment keeps its current terms." },
])("responds to proposed assignment terms with $action and refreshes Project Experience", async ({ action, decision, allocation, notice }) => {
  const respond = request.getMockImplementation()!;
  let updated = false;
  request.mockImplementation(async (path, options) => {
    if (path === "/projects/me") return json([{ ...assignment, allocation_percent: updated ? allocation : 60 }]);
    if (path === "/projects/me/assignment-changes") return json([{
      id: 63, project_name: "Official Project", role: "Engineer", stale: false,
      original_start_date: "2025-01-06", original_end_date: "2025-06-30", original_allocation: 60,
      proposed_start_date: "2025-01-06", proposed_end_date: "2025-06-30", proposed_allocation: 80,
    }]);
    if (path === "/projects/me/assignment-changes/63/response") {
      updated = true; return new Response(null, { status: 204 });
    }
    return respond(path, options);
  });
  const user = userEvent.setup();
  render(<MemoryRouter initialEntries={["/dashboard?section=inbox"]}><Dashboard employee={employee} onLogout={vi.fn()} /></MemoryRouter>);
  await user.click(screen.getByText("Assignment change requests", { selector: "summary" }));
  expect(await screen.findByText(/Proposed terms:.*80% allocation/)).toBeVisible();
  await user.click(screen.getByRole("button", { name: action }));
  expect(await screen.findByText(notice)).toBeVisible();
  await user.click(screen.getByRole("link", { name: "Project Experience" }));
  expect(await screen.findByText(new RegExp(`${allocation}% allocation`))).toBeVisible();
  expect(request).toHaveBeenCalledWith("/projects/me/assignment-changes/63/response", expect.objectContaining({
    method: "POST", body: JSON.stringify({ decision }),
  }));
});
