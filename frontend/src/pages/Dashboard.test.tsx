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

  for (const [name, region] of [[/Project Invitations \/ Inbox/, "Project invitations & inbox"], [/Leave Management/, "Leave management"]] as const) {
    await user.click(screen.getByRole("link", { name }));
    expect(screen.getByRole("link", { name })).toHaveAttribute("aria-current", "page");
    expect(within(screen.getByRole("region", { name: region })).getByText("Coming soon")).toBeVisible();
    expect(screen.queryByRole("textbox")).not.toBeInTheDocument();
  }
  expect(request).toHaveBeenCalledTimes(initialRequests);
  expect(screen.queryByRole("link", { name: "Manager workspace" })).not.toBeInTheDocument();
  await user.click(screen.getByRole("button", { name: "Sign Out" }));
  expect(logout).toHaveBeenCalledOnce();
});
