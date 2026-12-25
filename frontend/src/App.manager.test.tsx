import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import App from "./App";
import { authFetch } from "./api/authFetch";
import { act } from "@testing-library/react";

// Keep these tests focused on real authentication and route selection.
// The Manager dashboard's interactions are tested separately against its API boundary.
vi.mock("./pages/Dashboard", () => ({ default: () => <h1>Employee dashboard</h1> }));
vi.mock("./pages/ManagerDashboard", () => ({ default: () => <h1>Manager dashboard</h1> }));

const employee = { id: 1, full_name: "Test Manager", email: "manager@example.com", role: "manager", is_active: true };
const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status });

beforeEach(() => {
  sessionStorage.clear();
  localStorage.clear();
  window.history.replaceState({}, "", "/manager");
});
afterEach(() => { vi.unstubAllGlobals(); });

describe("Manager authentication and routing", () => {
  it("restores a legacy browser session through the SkillPool compatibility adapter", async () => {
    sessionStorage.setItem("teyvatcore_access_token", "legacy-session");
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(json(employee)));
    render(<App />);
    expect(await screen.findByRole("heading", { name: "Manager dashboard" })).toBeInTheDocument();
    expect(sessionStorage.getItem("skillpool_access_token")).toBe("legacy-session");
    expect(sessionStorage.getItem("teyvatcore_access_token")).toBeNull();
  });

  it("clears a rejected legacy session without leaving an authenticated SkillPool session", async () => {
    sessionStorage.setItem("teyvatcore_access_token", "expired-legacy-session");
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(json({ detail: "Expired token" }, 401)));
    render(<App />);
    expect(await screen.findByRole("button", { name: "Sign In" })).toBeInTheDocument();
    expect(sessionStorage.getItem("skillpool_access_token")).toBeNull();
    expect(sessionStorage.getItem("teyvatcore_access_token")).toBeNull();
  });

  it("redirects visitors without a session to login", async () => {
    const fetch = vi.fn();
    vi.stubGlobal("fetch", fetch);
    render(<App />);
    expect(await screen.findByRole("button", { name: "Sign In" })).toBeInTheDocument();
    expect(window.location.pathname).toBe("/login");
    expect(fetch).not.toHaveBeenCalled();
  });

  it.each(["manager", "MANAGER"])("restores a %s session into the Manager workspace", async role => {
    sessionStorage.setItem("skillpool_access_token", "test-session");
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(json({ ...employee, role })));
    render(<App />);
    expect(await screen.findByRole("heading", { name: "Manager dashboard" })).toBeInTheDocument();
    expect(window.location.pathname).toBe("/manager");
  });

  it.each(["employee", "admin", "ADMIN"])("redirects a %s away from a direct Manager URL", async role => {
    sessionStorage.setItem("skillpool_access_token", "employee-session");
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(json({ ...employee, role })));
    render(<App />);
    expect(await screen.findByRole("heading", { name: "Employee dashboard" })).toBeInTheDocument();
    expect(window.location.pathname).toBe("/dashboard");
    expect(screen.queryByRole("heading", { name: "Manager dashboard" })).not.toBeInTheDocument();
  });

  it("clears a rejected session and returns to login", async () => {
    sessionStorage.setItem("skillpool_access_token", "expired-session");
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(json({ detail: "Expired token" }, 401)));
    render(<App />);
    expect(await screen.findByRole("button", { name: "Sign In" })).toBeInTheDocument();
    expect(sessionStorage.getItem("skillpool_access_token")).toBeNull();
  });

  it.each(["503", "network"])("keeps a session through a %s restore failure and retries", async failure => {
    sessionStorage.setItem("skillpool_access_token", "recoverable");
    const fetch = vi.fn();
    if (failure === "503") fetch.mockResolvedValueOnce(json({}, 503));
    else fetch.mockRejectedValueOnce(new TypeError("Connection unavailable"));
    fetch.mockResolvedValueOnce(json(employee));
    vi.stubGlobal("fetch", fetch);
    render(<App />);
    expect(await screen.findByRole("alert")).toHaveTextContent("could not be verified");
    expect(screen.queryByRole("heading", { name: "Manager dashboard" })).not.toBeInTheDocument();
    expect(sessionStorage.getItem("skillpool_access_token")).toBe("recoverable");
    expect(fetch).toHaveBeenCalledTimes(1);
    await userEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(await screen.findByRole("heading", { name: "Manager dashboard" })).toBeInTheDocument();
    expect(fetch).toHaveBeenCalledTimes(2);
  });

  it("clears an inactive identity during initial session verification", async () => {
    sessionStorage.setItem("skillpool_access_token", "inactive-session");
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(json({ detail: { code: "ACCOUNT_INACTIVE" } }, 403)));
    render(<App />);
    expect(await screen.findByRole("button", { name: "Sign In" })).toBeInTheDocument();
    expect(sessionStorage.getItem("skillpool_access_token")).toBeNull();
  });

  it("clears an employment-ineligible session and explains the access decision", async () => {
    sessionStorage.setItem("skillpool_access_token","separated-session");
    vi.stubGlobal("fetch",vi.fn().mockResolvedValue(json({detail:{
      code:"EMPLOYMENT_INELIGIBLE",message:"Application access requires current eligible employment.",
    }},403)));
    render(<App />);
    expect(await screen.findByRole("button",{name:"Sign In"})).toBeInTheDocument();
    expect(await screen.findByText("Application access requires current eligible employment.")).toBeInTheDocument();
    expect(sessionStorage.getItem("skillpool_access_token")).toBeNull();
  });

  it("keeps ordinary 403 responses in session and removes the shell on account inactivity", async () => {
    sessionStorage.setItem("skillpool_access_token", "valid-before-deactivation");
    vi.stubGlobal("fetch", vi.fn().mockResolvedValueOnce(json(employee))
      .mockResolvedValueOnce(json({ detail: "Permission denied" }, 403))
      .mockResolvedValueOnce(json({ detail: { code: "ACCOUNT_INACTIVE" } }, 403)));
    render(<App />);
    expect(await screen.findByRole("heading", { name: "Manager dashboard" })).toBeInTheDocument();
    expect((await authFetch("/manager/projects")).status).toBe(403);
    expect(sessionStorage.getItem("skillpool_access_token")).toBe("valid-before-deactivation");
    await act(async () => {
      await expect(authFetch("/manager/projects")).rejects.toThrow("expired");
    });
    expect(await screen.findByRole("button", { name: "Sign In" })).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Manager dashboard" })).not.toBeInTheDocument();
    expect(sessionStorage.getItem("skillpool_access_token")).toBeNull();
  });

  it.each([["manager", "/manager"], ["employee", "/dashboard"], ["hr", "/hr"], ["legacy-role", "/dashboard"]])(
    "sends a newly authenticated %s to the correct dashboard", async (role, destination) => {
    window.history.replaceState({}, "", "/login");
    const fetch = vi.fn().mockImplementation(async (url: string) => url.includes("/hr/personnel")
      ? json({ records: [], next_cursor: null }) : url.endsWith("/hr/organization")
        ? json({ departments: [], titles: [] })
        : json({ employee: { ...employee, role }, access_token: "new-session", token_type: "bearer", message: "Login successful" }));
    vi.stubGlobal("fetch", fetch);
    const user = userEvent.setup();
    render(<App />);
    await user.type(await screen.findByLabelText("Work Email"), employee.email);
    await user.type(screen.getByLabelText("Password", { exact: true }), "ExamplePassword123!");
    await user.click(screen.getByRole("button", { name: "Sign In" }));
    await waitFor(() => expect(window.location.pathname).toBe(destination));
    expect(sessionStorage.getItem("skillpool_access_token")).toBe("new-session");
    expect(fetch).toHaveBeenCalledWith("http://127.0.0.1:8000/auth/login", expect.objectContaining({ method: "POST" }));
  });

  it.each(["employee", "manager", "admin"])("keeps %s accounts out of the HR workspace", async role => {
    window.history.replaceState({}, "", "/hr");
    sessionStorage.setItem("skillpool_access_token", "non-hr-session");
    vi.stubGlobal("fetch", vi.fn().mockImplementation(async (url: string) => url.endsWith("/auth/me")
      ? json({ ...employee, role }) : json({ accounts: [], page: 1, total: 0 })));
    render(<App />);
    await waitFor(() => expect(window.location.pathname).not.toBe("/hr"));
    expect(screen.queryByRole("heading", { name: "HR Workspace" })).not.toBeInTheDocument();
  });

  it.each(["employee", "manager", "admin", "hr"])("routes %s reporting bookmarks inside the permitted shell", async role => {
    window.history.replaceState({}, "", "/reporting-history");
    sessionStorage.setItem("skillpool_access_token", "reporting-session");
    vi.stubGlobal("fetch", vi.fn().mockImplementation(async (url: string) =>
      url.endsWith("/reporting-corrections") ? json({ notices: [], reviews: [], history: [] }) :
      url.endsWith("/hr/organization") ? json({ departments: [], titles: [] }) :
      json({ ...employee, role, reporting_corrections_available: true })));
    render(<App />);
    expect(await screen.findByText("No reporting correction notices.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Sign Out" })).toBeInTheDocument();
    expect(window.location.pathname + window.location.search).toBe(role === "hr"
      ? "/hr?section=requests&type=reporting" : "/reporting-history");
    expect(!!screen.queryByRole("navigation", { name: "HR sections" })).toBe(role === "hr");
    expect(!!screen.queryByText("My reporting history")).toBe(role !== "hr");
  });

  it("restores HR access with planned areas disabled and signs out through the shared shell", async () => {
    window.history.replaceState({}, "", "/hr");
    sessionStorage.setItem("skillpool_access_token", "hr-session");
    vi.stubGlobal("fetch", vi.fn().mockImplementation(async (url: string) => url.includes("/hr/personnel")
      ? json({ records: [], next_cursor: null }) : url.endsWith("/hr/organization")
        ? json({ departments: [], titles: [] }) : json({ ...employee, role: "hr" })));
    render(<App />);
    expect(await screen.findByRole("heading", { name: "HR Workspace" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Personnel" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /HR Operations.*Coming Soon/ })).toBeDisabled();
    expect(screen.getByRole("link", { name: "Employee Workspace" })).toHaveAttribute("href", "/dashboard");
    await userEvent.click(screen.getByRole("button", { name: "Sign Out" }));
    expect(await screen.findByRole("button", { name: "Sign In" })).toBeInTheDocument();
    expect(sessionStorage.getItem("skillpool_access_token")).toBeNull();
  });
});
