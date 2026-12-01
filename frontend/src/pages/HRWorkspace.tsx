import type { Employee } from "../App";
import WorkspaceShell, { type WorkspaceItem } from "../components/WorkspaceShell";

const plannedAreas = [
  { label: "Employee Lifecycle", icon: "people" },
  { label: "HR Operations & Services", icon: "calendar" },
  { label: "Compensation & Benefits", icon: "review" },
  { label: "Strategic HR & Workforce Intelligence", icon: "chart" },
] satisfies Pick<WorkspaceItem, "label" | "icon">[];

export default function HRWorkspace({ employee, onLogout }: { employee: Employee; onLogout: () => void }) {
  return <WorkspaceShell employee={employee} workspace="HR Workspace" navigationLabel="HR sections"
    home={{ to: "/hr" }} onLogout={onLogout} groups={[
      { label: "HR", items: [
        { label: "Overview", icon: "home", to: "/hr", active: true },
        ...plannedAreas.map(area => ({ ...area, disabled: true, action: () => false, badge: <span>Coming Soon</span> })),
      ] },
      { label: "Workspaces", items: [{ label: "Employee Workspace", icon: "person", to: "/dashboard" }] },
    ]}>
    <main className="dashboard-page employee-content">
      <h1>HR Workspace</h1>
      <p>Use Employee Workspace for your own profile and self-service tools.</p>
    </main>
  </WorkspaceShell>;
}
