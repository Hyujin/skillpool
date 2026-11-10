/**
 * Module: App.tsx
 * Project: TeyvatCore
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
  Navigate,
  Route,
  Routes,
  useNavigate,
} from "react-router-dom";
import Dashboard from "./pages/Dashboard";
import "./App.css";

const API_BASE_URL = "http://127.0.0.1:8000";
const TOKEN_KEY = "teyvatcore_access_token";

// [START] AUTH-001: Define authentication types
export interface Employee {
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
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);

  const navigate = useNavigate();
  // [END] AUTH-002

  // [START] AUTH-003: Restore authenticated session
  useEffect(() => {
    const controller = new AbortController();

    async function verifySession() {
      const token = sessionStorage.getItem(TOKEN_KEY);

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

        if (!response.ok) {
          throw new Error("Session verification failed");
        }

        const data: Employee = await response.json();

        if (!controller.signal.aborted) {
          setEmployee(data);
        }
      } catch {
        if (!controller.signal.aborted) {
          sessionStorage.removeItem(TOKEN_KEY);
          setEmployee(null);
        }
      } finally {
        if (!controller.signal.aborted) {
          setCheckingSession(false);
        }
      }
    }

    void verifySession();

    return () => controller.abort();
  }, []);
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
        if (response.status === 403) {
          throw new Error("Your employee account is inactive.");
        }
        throw new Error("Login failed. Please try again.");
      }

      const data: LoginResponse = await response.json();

      sessionStorage.setItem(TOKEN_KEY, data.access_token);
      setEmployee(data.employee);
      setPassword("");

      navigate("/dashboard", { replace: true });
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
    sessionStorage.removeItem(TOKEN_KEY);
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
          <h1>Company Portal</h1>
          <p>Sign in to your organization workspace</p>

          <form onSubmit={handleLogin}>
            <label htmlFor="email">Work Email</label>
            <input
              id="email"
              type="email"
              placeholder="employee@company.com"
              value={email}
              onChange={(event) => setEmail(event.target.value)}
              required
            />

            <label htmlFor="password">Password</label>
            <input
              id="password"
              type="password"
              placeholder="Enter your password"
              value={password}
              onChange={(event) => setPassword(event.target.value)}
              required
            />

            {error && <p role="alert">{error}</p>}

            <button type="submit" disabled={loading}>
              {loading ? "Signing In..." : "Sign In"}
            </button>
          </form>

          <small>Authorized employees only</small>
        </section>
      </main>
    );
  }
  // [END] APP-001

  // [START] ROUTE-001: Configure protected routes
  if (checkingSession) {
    return (
      <main className="login-page">
        <section className="login-card">
          <p>Verifying your session...</p>
        </section>
      </main>
    );
  }

  return (
    <Routes>
      <Route
        path="/login"
        element={
          employee ? <Navigate to="/dashboard" replace /> : renderLogin()
        }
      />

      <Route
        path="/dashboard"
        element={
          employee ? (
            <Dashboard employee={employee} onLogout={handleLogout} />
          ) : (
            <Navigate to="/login" replace />
          )
        }
      />

      <Route
        path="*"
        element={<Navigate to={employee ? "/dashboard" : "/login"} replace />}
      />
    </Routes>
  );
  // [END] ROUTE-001
}

// [START] APP-002: Initialize React Router
function App() {
  return (
    <BrowserRouter>
      <Portal />
    </BrowserRouter>
  );
}
// [END] APP-002

export default App;
