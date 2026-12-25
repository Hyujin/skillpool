/**
 * Module: App.tsx
 * Project: SkillPool
 * Description: Authentication and protected page routing.
 * Revision History:
 *   2026-11-10 | Initial creation | Company Portal login | Eugene  Cortes
 *   2026-11-10 | Enhancement | FastAPI authentication | Eugene  Cortes
 *   2026-11-10 | Enhancement | JWT session restoration | Eugene  Cortes
 *   2026-11-10 | Enhancement | Protected dashboard routing | Eugene  Cortes
 */

import { useEffect, useState, type FormEvent } from "react";
import {
  BrowserRouter,
  Link,
  Navigate,
  Route,
  Routes,
  useNavigate,
  useSearchParams,
} from "react-router-dom";
import Dashboard from "./pages/Dashboard";
import ThemeControl from "./components/ThemeControl";
import CopyrightFooter from "./components/CopyrightFooter";
import skillPoolIcon from "./assets/skillpool-icon.svg?no-inline";
import skillPoolWordmark from "./assets/SkillPool_ Where Talent Meets Opportunity.png";
import ManagerDashboard from "./pages/ManagerDashboard";
import HRWorkspace from "./pages/HRWorkspace";
import WorkspaceShell from "./components/WorkspaceShell";
import ReportingCorrections from "./features/hr/ReportingCorrections";
import "./features/hr/ReportingCorrections.css";
import AccountAdministration, { AccountActivation } from "./features/administration/AccountAdministration";
import "./App.css";
import { APP_NAME, APP_DESCRIPTION, getAccessToken, clearAccessToken, storeAccessToken, workspaceForRole } from "./appIdentity";

import { accountInactive, employmentAccessDenied, API_BASE_URL, SESSION_ENDED } from "./api/authFetch";

function ReportingDestination({ employee, onLogout }: { employee: Employee; onLogout: () => void }) {
  const [params] = useSearchParams();
  const home = homePath(employee);
  if (home === "/hr") {
    const record = params.get("record_id");
    return <Navigate replace to={record === null ? "/hr?section=requests&type=reporting" :
      "/hr?section=record&tab=history&view=reporting&id=" + encodeURIComponent(record)} />;
  }
  const workspace = home === "/manager" ? "Manager workspace" :
    home === "/administration" ? "Administration" : "Employee workspace";
  return <WorkspaceShell employee={employee} workspace={workspace} navigationLabel="Workspace"
    onLogout={onLogout} home={{ to: home }} groups={[
      { label: "Workspace", items: [
        { label: workspace, icon: "home", to: home },
        { label: "Reporting corrections", icon: "review", to: "/reporting-history", active: true },
        ...(home === "/dashboard" ? [] : [{ label: "Employee workspace", icon: "person" as const, to: "/dashboard" }]),
      ] },
    ]}>
    <main className="dashboard-page employee-content hr-foundation">
      <nav aria-label="Breadcrumb"><Link to={home}>{workspace}</Link> / Reporting corrections</nav>
      <h1>Reporting corrections</h1>
      <ReportingCorrections home={home} />
    </main>
  </WorkspaceShell>;
}

const homePath = (employee: Employee) => workspaceForRole(employee.role);

// [START] AUTH-001: Define authentication types
export interface Employee {
  reporting_corrections_available?: boolean;
  id: number;
  email: string;
  full_name: string;
  role: string;
  is_active: boolean;
}

interface LoginResponse {
  message: string;
  employee: Employee;
  access_token: string;
  token_type: string;
}
// [END] AUTH-001

function Portal() {
  // [START] AUTH-002: Authentication state
  const [employee, setEmployee] = useState<Employee | null>(null);
  const [checkingSession, setCheckingSession] = useState(true);
  const [sessionError, setSessionError] = useState(false);
  const [sessionAttempt, setSessionAttempt] = useState(0);
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  // [START] AUTH-006: Password visibility state
  const [showPassword, setShowPassword] = useState(false);
  // [END] AUTH-006
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);

  const navigate = useNavigate();
  useEffect(() => {
    const invalidate = (event: Event) => {
      setEmployee(null);
      if (event instanceof CustomEvent && typeof event.detail==="string") setError(event.detail);
      navigate("/login", { replace: true });
    };
    window.addEventListener(SESSION_ENDED, invalidate);
    return () => window.removeEventListener(SESSION_ENDED, invalidate);
  }, [navigate]);
  // [END] AUTH-002

  // [START] AUTH-003: Restore authenticated session
  useEffect(() => {
    const controller = new AbortController();

    async function verifySession() {
      const token = getAccessToken();

      if (!token) {
        setCheckingSession(false);
        return;
      }

      try {
        const response = await fetch(`${API_BASE_URL}/auth/me`, {
          headers: {
            Authorization: `Bearer ${token}`,
          },
          signal: controller.signal,
        });

        const employmentError=await employmentAccessDenied(response);
        if (response.status === 401 || await accountInactive(response) || employmentError) {
          if (!controller.signal.aborted && getAccessToken() === token) {
            clearAccessToken();
            setEmployee(null);
            if (employmentError) setError(employmentError);
          }
          return;
        }
        if (!response.ok) throw new Error("Session verification failed");

        const data: Employee = await response.json();

        if (!controller.signal.aborted) {
          setEmployee(data);
        }
      } catch {
        if (!controller.signal.aborted) {
          setEmployee(null);
          setSessionError(true);
        }
      } finally {
        if (!controller.signal.aborted) {
          setCheckingSession(false);
        }
      }
    }

    void verifySession();

    return () => controller.abort();
  }, [sessionAttempt]);
  // [END] AUTH-003

  // [START] AUTH-004: Employee login
  async function handleLogin(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError("");
    setLoading(true);

    try {
      const response = await fetch(`${API_BASE_URL}/auth/login`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
        },
        body: JSON.stringify({ email, password }),
      });

      if (!response.ok) {
        if (response.status === 401) {
          throw new Error("Invalid email or password.");
        }
        if (await accountInactive(response)) {
          throw new Error("Your employee account is inactive.");
        }
        const employmentError = await employmentAccessDenied(response);
        if (employmentError) throw new Error(employmentError);
        if (response.status === 422) {
          throw new Error("Enter a valid work email and password.");
        }
        throw new Error("Login failed. Please try again.");
      }

      const data: LoginResponse = await response.json();

      storeAccessToken(data.access_token);
      setEmployee(data.employee);
      setPassword("");

      navigate(homePath(data.employee), { replace: true });
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "An unexpected error occurred.",
      );
    } finally {
      setLoading(false);
    }
  }
  // [END] AUTH-004

  // [START] AUTH-005: Employee logout
  function handleLogout() {
    clearAccessToken();
    setEmployee(null);
    setPassword("");
    setError("");
    navigate("/login", { replace: true });
  }
  // [END] AUTH-005

  // [START] APP-001: Render login page
  function renderLogin() {
    return (
      <main className="login-page">
        <section className="login-card">
          <header className="login-theme"><ThemeControl /></header>
          <h1 className="login-brand" aria-label={APP_NAME}>
            <picture className="login-wordmark">
              <source media="(min-width: 520px)" srcSet={skillPoolWordmark.replaceAll(" ", "%20")} />
              <img src={skillPoolIcon} width={2172} height={724} alt="SkillPool. Where talent meets opportunity." />
            </picture>
            <span className="login-brand-compact">
              <img src={skillPoolIcon} width={40} height={40} alt="" />
              {APP_NAME}
            </span>
          </h1>
          <p>{APP_DESCRIPTION}</p>

          <form onSubmit={handleLogin}>
            <label htmlFor="email">Work Email</label>
            <input
              id="email"
              type="text"
              inputMode="email"
              autoComplete="username"
              placeholder="employee@company.com"
              value={email}
              onChange={(event) => setEmail(event.target.value)}
              required
            />

            {/* [START] AUTH-007: Password visibility toggle */}
            <label htmlFor="password">Password</label>

            <div className="login-password-wrapper">
              <input
                id="password"
                type={showPassword ? "text" : "password"}
                placeholder="Enter your password"
                value={password}
                onChange={(event) => setPassword(event.target.value)}
                required
              />

              <button
                type="button"
                className="login-password-toggle"
                onClick={() => setShowPassword((previous) => !previous)}
                aria-label={showPassword ? "Hide password" : "Show password"}
                aria-pressed={showPassword}
                title={showPassword ? "Hide password" : "Show password"}
              >
                {showPassword ? (
                  <svg
                    width="20"
                    height="20"
                    viewBox="0 0 24 24"
                    fill="none"
                    stroke="currentColor"
                    strokeWidth="2"
                    strokeLinecap="round"
                    strokeLinejoin="round"
                    aria-hidden="true"
                  >
                    <path d="M3 3l18 18" />
                    <path d="M10.6 10.6a2 2 0 0 0 2.8 2.8" />
                    <path d="M9.9 5.2A10.8 10.8 0 0 1 12 5c5 0 9 4 10 7a14 14 0 0 1-3.1 4.4" />
                    <path d="M6.2 6.2C4.3 7.5 2.8 9.5 2 12c1 3 5 7 10 7 1.8 0 3.5-.5 5-1.4" />
                  </svg>
                ) : (
                  <svg
                    width="20"
                    height="20"
                    viewBox="0 0 24 24"
                    fill="none"
                    stroke="currentColor"
                    strokeWidth="2"
                    strokeLinecap="round"
                    strokeLinejoin="round"
                    aria-hidden="true"
                  >
                    <path d="M2 12s3.6-7 10-7 10 7 10 7-3.6 7-10 7S2 12 2 12Z" />
                    <circle cx="12" cy="12" r="3" />
                  </svg>
                )}
              </button>
            </div>
            {/* [END] AUTH-007 */}

            {error && <p role="alert">{error}</p>}

            <button className="login-submit" type="submit" disabled={loading}>
              {loading ? "Signing In..." : "Sign In"}
            </button>
          </form>

          <div className="login-activation">
            <span className="login-activation-divider">New to SkillPool?</span>
            <Link className="login-activation-link" to="/activate">Activate your account</Link>
            <small>Accounts are created by your administrator.</small>
          </div>
        </section>
      </main>
    );
  }
  // [END] APP-001

  // [START] ROUTE-001: Configure protected routes
  if (checkingSession || sessionError) {
    return (
      <main className="login-page">
        <section className="login-card">
          {sessionError ? <>
            <p role="alert">Your session could not be verified. Try again when the service is available.</p>
            <button type="button" onClick={() => {
              setSessionError(false);
              setCheckingSession(true);
              setSessionAttempt(value => value + 1);
            }}>Retry</button>
          </> : <p>Verifying your session...</p>}
        </section>
      </main>
    );
  }

  return (
    <Routes>
      <Route path="/reporting-history" element={employee?.reporting_corrections_available
        ? <ReportingDestination key={employee.id} employee={employee} onLogout={handleLogout} />
        : <Navigate to={employee ? homePath(employee) : "/login"} replace />} />
      <Route path="/activate" element={<AccountActivation><ThemeControl /></AccountActivation>} />
      <Route path="/administration" element={employee ? (
        homePath(employee) === "/administration" ? <AccountAdministration employee={employee} onLogout={handleLogout} />
          : <Navigate to={homePath(employee)} replace />
      ) : <Navigate to="/login" replace />} />
      <Route path="/manager" element={employee ? (
        homePath(employee) === "/manager" ? <ManagerDashboard employee={employee} onLogout={handleLogout} /> : <Navigate to="/dashboard" replace />
      ) : <Navigate to="/login" replace />} />
      <Route path="/hr" element={employee ? (
        homePath(employee) === "/hr" ? <HRWorkspace employee={employee} onLogout={handleLogout} />
          : <Navigate to={homePath(employee)} replace />
      ) : <Navigate to="/login" replace />} />
      <Route
        path="/login"
        element={
          employee ? <Navigate to={homePath(employee)} replace /> : renderLogin()
        }
      />

      <Route
        path="/dashboard"
        element={
          employee ? (
            <Dashboard employee={employee} onLogout={handleLogout} onProfileNameSaved={full_name =>
              setEmployee(current => current?.id === employee.id ? { ...current, full_name } : current)
            } />
          ) : (
            <Navigate to="/login" replace />
          )
        }
      />

      <Route
        path="*"
        element={<Navigate to={employee ? homePath(employee) : "/login"} replace />}
      />
    </Routes>
  );
  // [END] ROUTE-001
}

// [START] APP-002: Initialize React Router
function App() {
  return (
    <BrowserRouter>
      <div className="application-shell">
        <Portal />
        <CopyrightFooter />
      </div>
    </BrowserRouter>
  );
}
// [END] APP-002

export default App;
