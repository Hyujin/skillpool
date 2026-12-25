import { useLayoutEffect } from "react";
import type { Employee } from "../App";
import { Link, useSearchParams } from "react-router-dom";
import WorkspaceShell, { type WorkspaceItem } from "../components/WorkspaceShell";
import HRFoundation from "../features/hr/HRFoundation";
import { HRViewer } from "../features/hr/hrViewer";
import "./HRWorkspace.css";

const plannedAreas = [
  { label: "HR Operations & Services", icon: "calendar" },
  { label: "Compensation & Benefits", icon: "review" },
  { label: "Strategic HR & Workforce Intelligence", icon: "chart" },
] satisfies Pick<WorkspaceItem, "label" | "icon">[];

export default function HRWorkspace({ employee, onLogout }: { employee: Employee; onLogout: () => void }) {
  const [params] = useSearchParams();
  const section = params.get("section") ?? "overview";
  const route = params.toString();
  useLayoutEffect(() => {
    const main = document.querySelector<HTMLElement>(".hr-foundation");
    document.scrollingElement?.scrollTo?.(0, 0);
    if (main) main.scrollTop = 0;
  }, [route]);
  return <WorkspaceShell employee={employee} workspace="HR Workspace" navigationLabel="HR sections"
    home={{ to: "/hr" }} onLogout={onLogout} groups={[
      { label: "Workspace", items: [
        { label: "Overview", icon: "home", to: "/hr", active: section === "overview" },
        { label: "Personnel", icon: "people", to: "/hr?section=personnel", active: ["personnel", "new", "record", "employment"].includes(section) },
        { label: "Organization", icon: "people", to: "/hr?section=organization", active: section === "organization" },
      ] },
      { label: "Operations", items: [
        { label: "Onboarding", icon: "add", to: "/hr?section=onboarding", active: section === "onboarding" },
        { label: "Requests & Approvals", icon: "review", to: "/hr?section=requests", active: ["requests", "exceptions", "identity-corrections"].includes(section) },
        { label: "Inbox", icon: "inbox", to: "/hr?section=inbox", active: section === "inbox" },
      ] },
      { label: "Future modules", items: [
        ...plannedAreas.map(area => ({ ...area, disabled: true, action: () => false, badge: <span>Coming Soon</span> })),
      ] },
      { label: "Workspaces", items: [{ label: "Employee Workspace", icon: "person", to: "/dashboard" }] },
    ]}>
    <main className="dashboard-page employee-content hr-foundation" data-section={section}>
      <h1 className="visually-hidden">HR Workspace</h1>
      {section !== "overview" && <nav aria-label="Breadcrumb" className="hr-actions hr-breadcrumb">
        <Link to="/hr">Overview</Link> /
        {["record", "employment", "new"].includes(section) && <><Link to="/hr?section=personnel">Personnel</Link> /</>}
        <span aria-current="page">{({
          record: "Personnel profile", employment: "Manage employment", new: "New personnel record",
          personnel: "Personnel", requests: "Requests & Approvals", inbox: "Inbox", organization: "Organization",
          onboarding: "Onboarding", exceptions: "Reconciliation exceptions", "identity-corrections": "Identity corrections",
        } as Record<string, string>)[section] ?? "Overview"}</span>
      </nav>}
      <HRViewer.Provider value={employee}><HRFoundation section={section} /></HRViewer.Provider>
    </main>
  </WorkspaceShell>;
}
