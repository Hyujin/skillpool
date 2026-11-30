import WorkspaceBrand from "../../components/WorkspaceBrand";
import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import type { Employee } from "../../App";
import { managerApi, type ManagerProject, type ManagerSection, type Skill } from "../../api/managerApi";
import { useProjectEditor } from "./useProjectEditor";
import ThemeControl from "../../components/ThemeControl";
import ManagerInvitationInbox from "./ManagerInvitationInbox";
import WorkforceCapacity from "./WorkforceCapacity";
import PerformanceWorkspace from "../performance/PerformanceWorkspace";
import WorkforceAnalytics from "./WorkforceAnalytics";
import ProjectEditor from "./ProjectEditor";
import ProjectList from "./ProjectList";
import ProjectWorkspace from "./ProjectWorkspace";

export default function ManagerWorkspace({ employee, onLogout }: { employee: Employee; onLogout: () => void }) {
  const [view, setView] = useState<"projects" | "inbox" | "capacity" | "analytics" | "performance">("projects");
  const [unread, setUnread] = useState<number | null>(null);
  const [projects, setProjects] = useState<ManagerProject[]>([]);
  const [catalog, setCatalog] = useState<Skill[]>([]);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState("");
  const [retry, setRetry] = useState(0);
  const [filter, setFilter] = useState("All");
  const [query, setQuery] = useState("");
  const [selectedProjectId, setSelectedProjectId] = useState<number | null>(null);
  const [activeSection, setActiveSection] = useState<ManagerSection>("Overview");
  const editor = useProjectEditor({ setProjects, onSaved: saved => {
    setProjects(previous => previous.some(item => item.id === saved.id)
      ? previous.map(item => item.id === saved.id ? saved : item) : [saved, ...previous]);
    setSelectedProjectId(saved.id); setActiveSection("Staffing");
  } });
  useEffect(() => {
    const controller = new AbortController();
    async function load() {
      setLoading(true); setLoadError("");
      try {
        const [items, skills] = await Promise.all([managerApi.listProjects(controller.signal), managerApi.listSkills(controller.signal)]);
        if (!controller.signal.aborted) { setProjects(items); setCatalog(skills); }
      } catch (err) {
        if (!controller.signal.aborted) setLoadError(err instanceof Error ? err.message : "Unable to load projects.");
      } finally { if (!controller.signal.aborted) setLoading(false); }
    }
    void load();
    return () => controller.abort();
  }, [retry]);
  const selectedProject = projects.find(project => project.id === selectedProjectId);
  function select(project: ManagerProject, section: ManagerSection = "Overview") {
    if (editor.saving || loading) return;
    if (editor.editing !== null && editor.editing !== project.id && !editor.closeEditor()) return;
    if (selectedProjectId !== project.id) editor.setMessage("");
    setSelectedProjectId(project.id); setActiveSection(section);
  }
  function edit(project: ManagerProject) {
    if (loading || editor.saving) return;
    if (editor.editing === project.id || editor.openProject(project)) {
      setSelectedProjectId(project.id); setActiveSection("Requirements");
    }
  }
  function create() {
    if (editor.openProject()) { setSelectedProjectId(null); setActiveSection("Overview"); }
  }
  function back() {
    if (!editor.closeEditor()) return;
    editor.setMessage("");
    setView("projects");
    setSelectedProjectId(null); setActiveSection("Overview");
  }
  function leave(action: () => void) {
    if (!editor.closeEditor()) return;
    action();
  }
  function reloadProjects() {
    if (editor.editing !== null || editor.saving) return;
    setLoading(true); setRetry(value => value + 1);
  }
  const headcount = projects.filter(p => !["Completed", "Cancelled"].includes(p.status))
    .reduce((sum, project) => sum + project.staffing.reduce((total, need) => total + need.headcount, 0), 0);
  return <main className={`manager-page${selectedProjectId !== null ? " manager-page--project" : ""}${view === "projects" && selectedProject && activeSection === "Staffing" && editor.editing !== "new" ? " manager-page--staffing" : ""}`}>
    <header className="manager-header"><Link to="/manager" className="manager-brand" onClick={event => { event.preventDefault(); back(); }}><WorkspaceBrand context="Manager workspace" /></Link>
      <nav aria-label="Workspace"><ThemeControl />
        <button type="button" aria-pressed={view === "projects"} onClick={() => setView("projects")}>Projects</button>
        <button type="button" aria-pressed={view === "inbox"} disabled={editor.saving}
          onClick={() => { if (editor.closeEditor()) setView("inbox"); }}>
          Invitations / Inbox {unread ? <span aria-label={`${unread} unread conversations`}>({unread})</span> : null}
        </button>
        <button type="button" aria-pressed={view === "capacity"} disabled={editor.saving}
          onClick={() => { if (editor.closeEditor()) setView("capacity"); }}>Workforce Capacity</button>
        <button type="button" aria-pressed={view === "analytics"} disabled={editor.saving}
          onClick={() => leave(() => setView("analytics"))}>Analytics</button>
        <button type="button" aria-pressed={view === "performance"} disabled={editor.saving}
          onClick={() => leave(() => setView("performance"))}>Performance</button>
        {employee.role.toLowerCase() === "admin" && <Link to="/administration"
          onClick={event => { if (!editor.closeEditor()) event.preventDefault(); }}>Administration</Link>}
        <Link to="/dashboard" onClick={event => { if (!editor.closeEditor()) event.preventDefault(); }}>My employee profile</Link>
        <button onClick={() => leave(onLogout)} disabled={editor.saving}>Sign Out</button></nav></header>
    <div className="manager-content">{view === "inbox" && <ManagerInvitationInbox onUnread={setUnread} />}
      {view === "capacity" && <WorkforceCapacity />}
      {view === "performance" && <PerformanceWorkspace />}
      {view === "analytics" && <WorkforceAnalytics projects={projects} projectsLoading={loading}
        projectsError={loadError} onReloadProjects={reloadProjects} />}
      <div className="manager-project-content" hidden={view !== "projects"}>
      {selectedProjectId !== null ? <div className="manager-context-bar">
        <p><span className="manager-context-label">Projects</span><span aria-hidden="true"> / </span>Project workspace</p>
        <button type="button" disabled={editor.saving || loading} onClick={create}>+ Create project</button>
      </div> : <>
      <section className="manager-intro"><div><p className="manager-eyebrow">PROJECT PLANNING</p><h1>Your next team starts here.</h1>
        <p>Welcome, {employee.full_name}. Define your projects and the people you need to deliver them.</p></div>
        <button className="manager-primary" disabled={editor.saving || loading || (!!loadError && projects.length === 0)} onClick={create}>+ Create project</button></section>
      <section className="manager-stats" aria-label="Project overview">{[["My projects", projects.length], ["In planning", projects.filter(p => p.status === "Planning").length],
        ["Active projects", projects.filter(p => p.status === "Active").length], ["Planned headcount", headcount]].map(([label, count]) =>
          <article key={label}><span>{label}</span><strong>{loading ? "—" : count}</strong></article>)}</section>
      </>}
      {editor.message && <p className="manager-success" role="status">{editor.message}</p>}
      {loadError && <div className="manager-error" role="alert">{loadError} <button onClick={reloadProjects} disabled={editor.editing !== null || editor.saving}>Retry</button></div>}
      {editor.editing === "new" ? <ProjectEditor editor={editor} catalog={catalog} /> : selectedProject ?
        <ProjectWorkspace key={selectedProject.id} project={selectedProject} projects={projects} catalog={catalog}
          section={activeSection} onSection={setActiveSection} onSelect={select} onBack={back} onEdit={() => edit(selectedProject)}
          editor={editor} loading={loading} onReload={reloadProjects} /> : selectedProjectId !== null ?
          <section className="manager-panel"><p role="alert">This project is unavailable or you no longer have access.</p><button onClick={back}>Back to projects</button>
            {editor.editing === selectedProjectId && <ProjectEditor editor={editor} catalog={catalog} />}</section> :
          <ProjectList projects={projects} catalog={catalog} loading={loading} error={loadError} onEdit={edit} onSelect={select} onCreate={create}
            filter={filter} query={query} onFilter={setFilter} onQuery={setQuery} />}
      </div>
    </div>
  </main>;
}
