import type { Employee } from "../App";
import { useSearchParams } from "react-router-dom";
import WorkspaceShell, { type WorkspaceItem } from "../components/WorkspaceShell";
import HRFoundation from "../features/hr/HRFoundation";
import "./HRWorkspace.css";

const plannedAreas = [
  { label: "HR Operations & Services", icon: "calendar" },
  { label: "Compensation & Benefits", icon: "review" },
  { label: "Strategic HR & Workforce Intelligence", icon: "chart" },
] satisfies Pick<WorkspaceItem, "label" | "icon">[];

export default function HRWorkspace({ employee, onLogout }: { employee: Employee; onLogout: () => void }) {
  const [params] = useSearchParams();
  const section = params.get("section") ?? "overview";
  return <WorkspaceShell employee={employee} workspace="HR Workspace" navigationLabel="HR sections"
    home={{ to: "/hr" }} onLogout={onLogout} groups={[
      { label: "HR", items: [
        { label: "Overview", icon: "home", to: "/hr", active: section === "overview" },
        { label: "Personnel", icon: "people", to: "/hr?section=personnel", active: ["personnel", "new", "record", "employment"].includes(section) },
        { label: "Reconciliation exceptions", icon: "inbox", to: "/hr?section=exceptions", active: section === "exceptions" },
        { label: "Identity corrections", icon: "review", to: "/hr?section=identity-corrections", active: section === "identity-corrections" },
        { label: "Organization", icon: "people", to: "/hr?section=organization", active: section === "organization" },
        ...plannedAreas.map(area => ({ ...area, disabled: true, action: () => false, badge: <span>Coming Soon</span> })),
      ] },
      { label: "Workspaces", items: [{ label: "Employee Workspace", icon: "person", to: "/dashboard" }] },
    ]}>
    <main className="dashboard-page employee-content hr-foundation">
      <h1>HR Workspace</h1>
      <HRFoundation section={section} />
    </main>
  </WorkspaceShell>;
}
