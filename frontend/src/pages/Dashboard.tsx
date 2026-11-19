import { APP_NAME } from "../appIdentity";
/**
 * Module: Dashboard.tsx
 * Project: SkillPool
 * Description: Employee skills dashboard.
 * Revision History:
 *   2026-11-10 | Initial creation | Employee dashboard | Eugene  Cortes
 */

import type { Employee } from "../App";
import { Link } from "react-router-dom";
import EmployeeProfile from "../components/EmployeeProfile";
import SkillsOverview from "../components/SkillsOverview";
import CertificationsOverview from "../components/CertificationsOverview";
import ProjectExperienceOverview from "../components/ProjectExperienceOverview";


interface DashboardProps {
  employee: Employee;
  onLogout: () => void;
}

// [START] DASH-001: Employee dashboard
function Dashboard({ employee, onLogout }: DashboardProps) {
  return (
    <main className="dashboard-page">
      <header className="dashboard-header">
        <h1>{APP_NAME}</h1>
        {["manager", "admin"].includes(employee.role.toLowerCase()) && <Link to="/manager">Manager workspace</Link>}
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

          {/* [START] DASH-004: Certifications overview */}
          <CertificationsOverview />
          {/* [END] DASH-004 */}

          {/* [START] DASH-005: Project experience empty state */}

          {/* [START] DASH-005: Project experience overview */}
          <ProjectExperienceOverview />
          {/* [END] DASH-005 */}

          {/* [END] DASH-005 */}
        </div>
        {/* [END] DASH-003 */}
      </section>
    </main>
  );
}
// [END] DASH-001

export default Dashboard;
