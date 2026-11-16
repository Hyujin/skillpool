import { useEffect, useRef, useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import type { Employee } from "../App";
import { authFetch } from "../api/authFetch";
import "./ManagerDashboard.css";

interface Skill { id: number; name: string }
interface SkillNeed { skill_id: number; priority: string; proficiency: string }
interface StaffingNeed { role: string; seniority: string; headcount: number }
interface Period { name: string; start_date: string; end_date: string; importance: string }
interface Brief {
  name: string; client_name: string; description: string; start_date: string; end_date: string;
  status: string; work_arrangement: string; location: string;
  skills: SkillNeed[]; staffing: StaffingNeed[]; critical_periods: Period[];
}
interface ManagerProject extends Brief { id: number; created_by: number; version: number }
const statuses = ["Draft", "Planning", "Active", "Completed", "Cancelled"];
const emptyBrief = (): Brief => ({ name: "", client_name: "", description: "", start_date: "", end_date: "",
  status: "Draft", work_arrangement: "Remote", location: "", skills: [], staffing: [], critical_periods: [] });
const options = (values: string[]) => values.map(value => <option key={value}>{value}</option>);

async function responseError(response: Response) {
  const body = await response.json().catch(() => null);
  if (typeof body?.detail === "string") return body.detail;
  if (Array.isArray(body?.detail)) return body.detail.map((error: { msg: string }) => error.msg).join(". ");
  return `Request failed (HTTP ${response.status}). Please try again.`;
}

export default function ManagerDashboard({ employee, onLogout }: { employee: Employee; onLogout: () => void }) {
  const [projects, setProjects] = useState<ManagerProject[]>([]);
  const [catalog, setCatalog] = useState<Skill[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const [editing, setEditing] = useState<number | "new" | null>(null);
  const [brief, setBrief] = useState<Brief>(emptyBrief);
  const [saving, setSaving] = useState(false);
  const [conflict, setConflict] = useState(false);
  const [reloading, setReloading] = useState(false);
  const [filter, setFilter] = useState("All");
  const [query, setQuery] = useState("");
  const [retry, setRetry] = useState(0);
  const editorSession = useRef(0);
  const initialBrief = useRef("");
  const pendingSave = useRef<object | null>(null);
  const loadedVersion = useRef<number | null>(null);
  const pendingReload = useRef<object | null>(null);

  useEffect(() => () => {
    // Invalidate requests belonging to a workspace that has been left.
    editorSession.current += 1;
    pendingSave.current = null;
    pendingReload.current = null;
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    async function load() {
      setLoading(true); setError("");
      try {
        const [projectResponse, skillResponse] = await Promise.all([
          authFetch("/manager/projects", { signal: controller.signal }), authFetch("/skills", { signal: controller.signal }),
        ]);
        if (!projectResponse.ok) throw new Error(await responseError(projectResponse));
        if (!skillResponse.ok) throw new Error(await responseError(skillResponse));
        const [projectData, skillData] = await Promise.all([projectResponse.json(), skillResponse.json()]);
        if (!controller.signal.aborted) { setProjects(projectData); setCatalog(skillData); }
      } catch (err) { if (!controller.signal.aborted) setError(err instanceof Error ? err.message : "Unable to load projects."); }
      finally { if (!controller.signal.aborted) setLoading(false); }
    }
    void load();
    return () => controller.abort();
  }, [retry]);

  function openProject(project?: ManagerProject) {
    if (pendingSave.current) return;
    const target = project?.id ?? "new";
    if (editing === target || !canDiscardChanges()) return;
    const nextBrief = project ? { ...project, client_name: project.client_name ?? "", description: project.description ?? "", location: project.location ?? "" } : emptyBrief();
    editorSession.current += 1;
    pendingReload.current = null;
    setReloading(false); setConflict(false);
    loadedVersion.current = project?.version ?? null;
    initialBrief.current = JSON.stringify(nextBrief);
    setBrief(nextBrief);
    setEditing(target); setError(""); setMessage("");
  }
  function canDiscardChanges() {
    return editing === null || JSON.stringify(brief) === initialBrief.current
      || window.confirm("Discard your unsaved project changes?");
  }
  function closeEditor() {
    if (pendingSave.current || !canDiscardChanges()) return;
    editorSession.current += 1;
    pendingReload.current = null;
    setReloading(false); setConflict(false);
    setEditing(null); setError("");
  }
  async function reloadProject() {
    if (editing === null || editing === "new" || pendingSave.current || pendingReload.current) return;
    if (!window.confirm("Reload the latest saved project and discard your unsaved changes?")) return;
    const session = editorSession.current;
    const request = {};
    pendingReload.current = request;
    const isCurrentReload = () => editorSession.current === session && pendingReload.current === request;
    setReloading(true);
    try {
      const response = await authFetch("/manager/projects");
      if (!response.ok) throw new Error(await responseError(response));
      const latest: ManagerProject[] = await response.json();
      if (!isCurrentReload()) return;
      const project = latest.find(item => item.id === editing);
      if (!project) throw new Error("This project is no longer available. Your draft has been kept.");
      const nextBrief = { ...project, client_name: project.client_name ?? "", description: project.description ?? "", location: project.location ?? "" };
      // Reload is an explicit new baseline; never silently advance a draft's version.
      editorSession.current += 1;
      loadedVersion.current = project.version;
      initialBrief.current = JSON.stringify(nextBrief);
      pendingReload.current = null;
      setReloading(false); setProjects(latest); setBrief(nextBrief);
      setConflict(false); setError("");
    } catch (err) {
      if (isCurrentReload()) setError(err instanceof Error ? err.message : "Unable to reload project. Your draft has been kept.");
    } finally {
      if (isCurrentReload()) { pendingReload.current = null; setReloading(false); }
    }
  }
  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (pendingSave.current || pendingReload.current || editing === null || conflict) return;
    const session = editorSession.current;
    const request = {};
    pendingSave.current = request;
    const isCurrentSave = () => editorSession.current === session && pendingSave.current === request;
    setError(""); setSaving(true);
    try {
      const payload = { name: brief.name.trim(), client_name: brief.client_name.trim() || null,
        description: brief.description.trim() || null, start_date: brief.start_date, end_date: brief.end_date,
        status: brief.status, work_arrangement: brief.work_arrangement, location: brief.location.trim() || null,
        skills: brief.skills, staffing: brief.staffing, critical_periods: brief.critical_periods,
        ...(editing === "new" ? {} : { version: loadedVersion.current }) };
      const response = await authFetch(editing === "new" ? "/manager/projects" : `/manager/projects/${editing}`, {
        method: editing === "new" ? "POST" : "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload),
      });
      if (response.status === 409) {
        if (isCurrentSave()) {
          setConflict(true);
          setError("This project changed since you opened it. Your unsaved draft has been kept. Reload the latest saved project before saving again.");
        }
        return;
      }
      if (!response.ok) throw new Error(await responseError(response));
      const saved: ManagerProject = await response.json();
      if (!isCurrentSave()) return;
      setProjects(previous => editing === "new" ? [saved, ...previous] : previous.map(item => item.id === saved.id ? saved : item));
      setEditing(null); setMessage(`${saved.name} saved successfully.`);
    } catch (err) {
      if (isCurrentSave()) setError(err instanceof Error ? err.message : "Unable to save project.");
    } finally {
      if (isCurrentSave()) { pendingSave.current = null; setSaving(false); }
    }
  }
  const visible = projects.filter(p => (filter === "All" || p.status === filter) && `${p.name} ${p.client_name ?? ""}`.toLowerCase().includes(query.toLowerCase()));
  const headcount = projects.filter(p => !["Completed", "Cancelled"].includes(p.status)).reduce((total, p) => total + p.staffing.reduce((sum, need) => sum + need.headcount, 0), 0);
  const field = (key: keyof Brief, value: string) => setBrief(p => ({ ...p, [key]: value }));
  function updateSkill(index: number, patch: Partial<SkillNeed>) { setBrief(p => ({ ...p, skills: p.skills.map((item, i) => i === index ? { ...item, ...patch } : item) })); }
  function updateStaff(index: number, patch: Partial<StaffingNeed>) { setBrief(p => ({ ...p, staffing: p.staffing.map((item, i) => i === index ? { ...item, ...patch } : item) })); }
  function updatePeriod(index: number, patch: Partial<Period>) { setBrief(p => ({ ...p, critical_periods: p.critical_periods.map((item, i) => i === index ? { ...item, ...patch } : item) })); }

  return <main className="manager-page">
    <header className="manager-header"><Link to="/manager" className="manager-brand">TeyvatCore <span>Manager workspace</span></Link><nav aria-label="Workspace"><Link to="/dashboard">My employee profile</Link><button onClick={onLogout}>Sign Out</button></nav></header>
    <div className="manager-content">
      <section className="manager-intro"><div><p className="manager-eyebrow">PROJECT PLANNING</p><h1>Your next team starts here.</h1><p>Welcome, {employee.full_name}. Define your projects and the people you need to deliver them.</p></div><button className="manager-primary" disabled={saving || loading || (!!error && projects.length === 0)} onClick={() => openProject()}>+ Create project</button></section>
      <section className="manager-stats" aria-label="Project overview">{[["My projects", projects.length], ["In planning", projects.filter(p => p.status === "Planning").length], ["Active projects", projects.filter(p => p.status === "Active").length], ["Planned headcount", headcount]].map(([label, count]) => <article key={label}><span>{label}</span><strong>{loading ? "—" : count}</strong></article>)}</section>
      {message && <p className="manager-success" role="status">{message}</p>}
      {error && editing === null && <div className="manager-error" role="alert">{error} <button onClick={() => setRetry(v => v + 1)}>Retry</button></div>}
      {editing !== null ? <section className="manager-panel"><h2>{editing === "new" ? "Create project" : "Edit project"}</h2><p>Save a draft while you shape your staffing needs.</p>
        <form onSubmit={save} className="manager-form">
          <fieldset disabled={saving || reloading}><legend>Project details</legend><div className="manager-fields">
            <label>Project name<input required maxLength={200} value={brief.name} onChange={e => field("name", e.target.value)} /></label>
            <label>Client<input maxLength={150} value={brief.client_name} onChange={e => field("client_name", e.target.value)} /></label>
            <label>Start date<input type="date" required value={brief.start_date} onChange={e => field("start_date", e.target.value)} /></label>
            <label>End date<input type="date" required min={brief.start_date} value={brief.end_date} onChange={e => field("end_date", e.target.value)} /></label>
            <label>Status<select value={brief.status} onChange={e => field("status", e.target.value)}>{options(statuses)}</select></label>
            <label>Work arrangement<select value={brief.work_arrangement} onChange={e => field("work_arrangement", e.target.value)}>{options(["Remote", "Hybrid", "Onsite"])}</select></label>
            <label>Location{brief.work_arrangement !== "Remote" ? " (required)" : " (optional)"}<input required={brief.work_arrangement !== "Remote"} maxLength={200} value={brief.location} onChange={e => field("location", e.target.value)} /></label>
            <label className="manager-wide">Description<textarea rows={3} maxLength={2000} value={brief.description} onChange={e => field("description", e.target.value)} /></label>
          </div></fieldset>
          <fieldset disabled={saving || reloading}><legend>Required skills</legend><p>Distinguish essential skills from secondary ones.</p>
            {brief.skills.map((need, index) => <div className="manager-repeat" key={index}>
              <label>Skill<select required value={need.skill_id || ""} onChange={e => updateSkill(index, { skill_id: Number(e.target.value) })}><option value="">Select skill</option>{catalog.filter(s => s.id === need.skill_id || !brief.skills.some(n => n.skill_id === s.id)).map(s => <option key={s.id} value={s.id}>{s.name}</option>)}</select></label>
              <label>Priority<select value={need.priority} onChange={e => updateSkill(index, { priority: e.target.value })}><option value="mandatory">Mandatory</option><option value="secondary">Secondary</option></select></label>
              <label>Minimum proficiency<select value={need.proficiency} onChange={e => updateSkill(index, { proficiency: e.target.value })}>{options(["Beginner", "Intermediate", "Advanced", "Expert"])}</select></label>
              <button type="button" aria-label={`Remove skill ${index + 1}`} onClick={() => setBrief(p => ({ ...p, skills: p.skills.filter((_, i) => i !== index) }))}>Remove</button>
            </div>)}<button type="button" disabled={brief.skills.length >= catalog.length || brief.skills.length >= 100} onClick={() => setBrief(p => ({ ...p, skills: [...p.skills, { skill_id: 0, priority: "mandatory", proficiency: "Intermediate" }] }))}>+ Add skill</button>
            {!catalog.length && <p>The skill catalog is empty. Skills can be added to this brief once the catalog is populated.</p>}
          </fieldset>
          <fieldset disabled={saving || reloading}><legend>Staffing needs</legend>
            {brief.staffing.map((need, index) => <div className="manager-repeat" key={index}>
              <label>Role<input required maxLength={150} value={need.role} onChange={e => updateStaff(index, { role: e.target.value })} placeholder="e.g. Backend engineer" /></label>
              <label>Seniority<select value={need.seniority} onChange={e => updateStaff(index, { seniority: e.target.value })}>{options(["Any", "Junior", "Mid-level", "Senior", "Lead"])}</select></label>
              <label>Headcount<input type="number" required min={1} max={1000} value={need.headcount} onChange={e => updateStaff(index, { headcount: Number(e.target.value) })} /></label>
              <button type="button" aria-label={`Remove staffing role ${index + 1}`} onClick={() => setBrief(p => ({ ...p, staffing: p.staffing.filter((_, i) => i !== index) }))}>Remove</button>
            </div>)}<button type="button" disabled={brief.staffing.length >= 50} onClick={() => setBrief(p => ({ ...p, staffing: [...p.staffing, { role: "", seniority: "Any", headcount: 1 }] }))}>+ Add role</button>
          </fieldset>
          <fieldset disabled={saving || reloading}><legend>Important project periods</legend><p>Record milestones that need extra scheduling attention.</p>
            {brief.critical_periods.map((period, index) => <div className="manager-repeat manager-period" key={index}>
              <label>Milestone<input required maxLength={150} value={period.name} onChange={e => updatePeriod(index, { name: e.target.value })} /></label>
              <label>Start<input type="date" required min={brief.start_date} max={brief.end_date} value={period.start_date} onChange={e => updatePeriod(index, { start_date: e.target.value })} /></label>
              <label>End<input type="date" required min={period.start_date || brief.start_date} max={brief.end_date} value={period.end_date} onChange={e => updatePeriod(index, { end_date: e.target.value })} /></label>
              <label>Importance<select value={period.importance} onChange={e => updatePeriod(index, { importance: e.target.value })}><option value="important">Important</option><option value="critical">Critical</option></select></label>
              <button type="button" aria-label={`Remove period ${index + 1}`} onClick={() => setBrief(p => ({ ...p, critical_periods: p.critical_periods.filter((_, i) => i !== index) }))}>Remove</button>
            </div>)}<button type="button" disabled={brief.critical_periods.length >= 50} onClick={() => setBrief(p => ({ ...p, critical_periods: [...p.critical_periods, { name: "", start_date: "", end_date: "", importance: "important" }] }))}>+ Add period</button>
          </fieldset>
          {error && <p className="manager-error" role="alert">{error}</p>}
          <div className="manager-form-actions"><button type="button" disabled={saving} onClick={closeEditor}>Cancel</button>{conflict && <button type="button" disabled={saving || reloading} onClick={reloadProject}>{reloading ? "Reloading…" : "Reload latest project"}</button>}<button className="manager-primary" disabled={saving || reloading || conflict}>{saving ? "Saving…" : "Save project"}</button></div>
        </form>
      </section> : <section className="manager-panel"><div className="manager-section-title"><div><h2>My projects</h2><p>Project briefs you own, from first draft to delivery.</p></div><div className="manager-filters"><label>Search<input type="search" placeholder="Project or client" value={query} onChange={e => setQuery(e.target.value)} /></label><label>Status<select value={filter} onChange={e => setFilter(e.target.value)}>{options(["All", ...statuses])}</select></label></div></div>
        {loading ? <p role="status">Loading your projects…</p> : error ? <p>Projects could not be loaded. Use Retry above.</p> : visible.length ? <div className="manager-projects">{visible.map(project => <article key={project.id} className="manager-project">
          <div className="manager-project-top"><span className={`manager-status status-${project.status.toLowerCase()}`}>{project.status}</span><span>{project.work_arrangement}</span></div><h3>{project.name}</h3><p>{project.client_name || "Internal project"}</p><p className="manager-description">{project.description || "No description yet."}</p><p>{project.start_date} → {project.end_date}</p>
          <div className="manager-tags">{project.skills.map(need => <span key={need.skill_id}>{catalog.find(s => s.id === need.skill_id)?.name ?? "Skill"}{need.priority === "mandatory" ? " · required" : ""}</span>)}</div>
          <footer><span>{project.staffing.reduce((sum, need) => sum + need.headcount, 0)} planned people · {project.critical_periods.length} key periods</span><button onClick={() => openProject(project)}>View & edit</button></footer>
        </article>)}</div> : <div className="manager-empty"><h3>{projects.length ? "No matching projects" : "Plan your first project"}</h3><p>{projects.length ? "Try another search or status." : "Start with the brief, then add the skills and roles your team will need."}</p>{!projects.length && <button className="manager-primary" onClick={() => openProject()}>Create project</button>}</div>}
      </section>}
    </div>
  </main>;
}
