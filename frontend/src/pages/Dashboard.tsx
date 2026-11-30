import { useState } from "react";
import ThemeControl from "../components/ThemeControl";
import { Link, useSearchParams } from "react-router-dom";
import type { Employee } from "../App";
import WorkspaceBrand from "../components/WorkspaceBrand";
import EmployeeInvitationInbox from "../components/EmployeeInvitationInbox";
import EmployeeProfile from "../components/EmployeeProfile";
import SkillsOverview from "../components/SkillsOverview";
import CertificationsOverview from "../components/CertificationsOverview";
import ProjectExperienceOverview from "../components/ProjectExperienceOverview";
import PerformanceWorkspace from "../features/performance/PerformanceWorkspace";
import "./Dashboard.css";

const sections = [
  { id: "overview", label: "Overview" },
  { id: "profile", label: "My Profile" },
  { id: "qualifications", label: "Skills & Certifications" },
  { id: "experience", label: "Project Experience" },
  { id: "inbox", label: "Project Invitations / Inbox" },
  { id: "performance", label: "Performance" },
  { id: "leave", label: "Leave Management", planned: true },
] as const;

type Section = (typeof sections)[number]["id"];
const sectionPath = (section: Section) =>
  section === "overview" ? "/dashboard" : `/dashboard?section=${section}`;

export default function Dashboard({ employee, onLogout }: { employee: Employee; onLogout: () => void }) {
  const [search] = useSearchParams();
  const [assignmentRevision, setAssignmentRevision] = useState(0);
  const current = sections.find(item => item.id === search.get("section")) ?? sections[0];
  const { id: section, label } = current;
  const overview = section === "overview";
  const canManage = ["manager", "admin"].includes(employee.role.toLowerCase());

  return (
    <main className="dashboard-page employee-portal">
      <header className="employee-header">
        <Link className="employee-brand" to={sectionPath("overview")}>
          <WorkspaceBrand context="Employee workspace" />
        </Link>
        <div className="employee-header-actions">
          <ThemeControl />
          {canManage && <Link to="/manager">Manager workspace</Link>}
          <button type="button" onClick={onLogout}>Sign Out</button>
        </div>
      </header>

      <div className="employee-content">
        <nav className="employee-nav" aria-label="Employee sections">
          {sections.map(item => (
            <Link key={item.id} to={sectionPath(item.id)}
              aria-current={item.id === section ? "page" : undefined}>
              {item.label}{"planned" in item && <small>Planned</small>}
            </Link>
          ))}
        </nav>

        <header className="employee-view-heading">
          <h1>{overview ? `Welcome back, ${employee.full_name}` : label}</h1>
          {overview && <p>Manage your profile, qualifications, and project experience.</p>}
        </header>

        <div className={`employee-workspace employee-workspace--${section}`}>
          {/* Keep the existing controllers mounted so section changes preserve loaded data and drafts. */}
          {section === "performance" && <PerformanceWorkspace />}
          <div className="employee-sidebar" hidden={section === "qualifications" || section === "experience" || section === "performance"}>
            <div hidden={!overview && section !== "profile"}>
              <EmployeeProfile employee={employee} managementPath={overview ? sectionPath("profile") : undefined} />
            </div>
            <section className="dashboard-panel employee-planned" aria-labelledby="employee-personal-details" hidden={section !== "profile"}>
              <div className="dashboard-section-header">
                <h2 id="employee-personal-details">Personal details</h2>
                <span className="dashboard-section-status">Coming soon</span>
              </div>
              <p>Self-service editing for personal details is planned.</p>
              <ul>
                <li>Full name and work email</li>
                <li>Phone number</li>
                <li>Current city, province, and country</li>
                <li>Home or residential address</li>
                <li>Professional summary</li>
              </ul>
            </section>
            <div className="employee-notices" hidden={!overview && section !== "inbox" && section !== "leave"}>
              <section className="dashboard-panel" aria-labelledby="employee-inbox" hidden={!overview}>
                <div className="dashboard-section-header">
                  <h2 id="employee-inbox">Project invitations &amp; inbox</h2>
                </div>
                <Link to={sectionPath("inbox")}>Open invitation inbox</Link>
              </section>
              {section === "inbox" && <EmployeeInvitationInbox onAssignmentChanged={() => setAssignmentRevision(value => value + 1)} />}
              <section className="dashboard-panel employee-planned" aria-labelledby="employee-leave" hidden={!overview && section !== "leave"}>
                <div className="dashboard-section-header">
                  <h2 id="employee-leave">Leave management</h2>
                  <span className="dashboard-section-status">Coming soon</span>
                </div>
                <p>Employee leave requests and status tracking are planned.</p>
              </section>
            </div>
          </div>
          <div className="employee-records" hidden={!overview && section !== "qualifications" && section !== "experience"}>
            <div className="employee-qualifications" hidden={!overview && section !== "qualifications"}>
              <SkillsOverview />
              <CertificationsOverview />
            </div>
            <div hidden={!overview && section !== "experience"}>
              <ProjectExperienceOverview assignmentRevision={assignmentRevision} />
            </div>
          </div>
        </div>
      </div>
    </main>
  );
}
