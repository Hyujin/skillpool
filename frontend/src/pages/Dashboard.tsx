/**
 * Module: Dashboard.tsx
 * Project: TeyvatCore
 * Description: Employee skills dashboard.
 * Revision History:
 *   2026-11-10 | Initial creation | Employee dashboard | Eugene  Cortes
 */

import type { Employee } from "../App";
import EmployeeProfile from "../components/EmployeeProfile";
import SkillsOverview from "../components/SkillsOverview";

interface DashboardProps {
  employee: Employee;
  onLogout: () => void;
}

// [START] DASH-001: Employee dashboard
function Dashboard({ employee, onLogout }: DashboardProps) {
  return (
    <main className="dashboard-page">
      <header className="dashboard-header">
        <h1>TeyvatCore</h1>
        <button type="button" onClick={onLogout}>
          Sign Out
        </button>
      </header>

      <section className="dashboard-content">
        <h2>Welcome back, {employee.full_name}!</h2>
        <p>Manage your professional skills and career profile.</p>

        {/* [START] DASH-003: Dashboard components */}
        <div className="dashboard-grid">
          <EmployeeProfile employee={employee} />

          <SkillsOverview />

          {/* [START] DASH-004: Certifications empty state */}
          <article className="dashboard-panel">
            <div className="dashboard-section-header">
              <h3>Certifications</h3>
              <span className="dashboard-section-status">Coming soon</span>
            </div>

            <div className="dashboard-empty-state">
              <div className="dashboard-empty-icon" aria-hidden="true">
                ◇
              </div>
              <h4>No certifications yet</h4>
              <p>
                Your professional certifications and credentials will appear
                here.
              </p>
            </div>
          </article>
          {/* [END] DASH-004 */}

          {/* [START] DASH-005: Project experience empty state */}
          <article className="dashboard-panel">
            <div className="dashboard-section-header">
              <h3>Project Experience</h3>
              <span className="dashboard-section-status">Coming soon</span>
            </div>

            <div className="dashboard-empty-state">
              <div className="dashboard-empty-icon" aria-hidden="true">
                ▤
              </div>
              <h4>No projects yet</h4>
              <p>
                Projects you've worked on and your contributions will appear
                here.
              </p>
            </div>
          </article>
          {/* [END] DASH-005 */}
        </div>
        {/* [END] DASH-003 */}
      </section>
    </main>
  );
}
// [END] DASH-001

export default Dashboard;
