import { Status } from "../../components/Status";
import type { ManagerProject, ManagerSection, Skill } from "../../api/managerApi";
const statuses = ["Draft", "Planning", "Active", "Completed", "Cancelled"];
const options = (values: string[]) => values.map(value => <option key={value}>{value}</option>);
export default function ProjectList({ projects, catalog, loading, error, onEdit, onSelect, onCreate, filter, query, onFilter, onQuery }: {
  projects: ManagerProject[]; catalog: Skill[]; loading: boolean; error: string;
  onEdit: (project: ManagerProject) => void; onSelect: (project: ManagerProject, section: ManagerSection) => void; onCreate: () => void;
  filter: string; query: string; onFilter: (value: string) => void; onQuery: (value: string) => void;
}) {
  const visible = projects.filter(p => (filter === "All" || p.status === filter) && `${p.name} ${p.client_name ?? ""}`.toLowerCase().includes(query.toLowerCase()));
  return <section className="manager-panel"><div className="manager-section-title"><div><h2>My projects</h2><p>Project briefs you own, from first draft to delivery.</p></div><div className="manager-filters"><label>Search<input type="search" placeholder="Project or client" value={query} onChange={e => onQuery(e.target.value)} /></label><label>Status<select value={filter} onChange={e => onFilter(e.target.value)}>{options(["All", ...statuses])}</select></label></div></div>
        {loading ? <p role="status">Loading your projects…</p> : error ? <p>Projects could not be loaded. Use Retry above.</p> : visible.length ? <div className="manager-projects">{visible.map(project => <article key={project.id} className="manager-project">
          <div className="manager-project-brief">
            <div className="manager-project-top"><Status state={project.status.toLowerCase()}><span className="manager-status">{project.status}</span></Status><span>{project.work_arrangement}</span></div>
            <h3>{project.name}</h3>
            <p>{project.client_name || "Internal project"}</p>
            <p className="manager-description">{project.description || "No description yet."}</p>
          </div>
          <p>{project.start_date} → {project.end_date}</p>
          <div className="manager-tags">{project.skills.map(need => <span key={need.skill_id}>{catalog.find(s => s.id === need.skill_id)?.name ?? "Skill"}{need.priority === "mandatory" ? " · required" : ""}</span>)}</div>
          <footer>
            <span>{project.staffing.reduce((sum, need) => sum + need.headcount, 0)} planned people · {project.critical_periods.length} key periods</span>
            <div className="manager-project-actions">
              <button onClick={() => onSelect(project, "Overview")}>Open workspace</button>
              <button onClick={() => onEdit(project)}>View & edit</button>
              <button onClick={() => onSelect(project, "Staffing")}>Open Staffing</button>
            </div>
          </footer>
        </article>)}</div> : <div className="manager-empty"><h3>{projects.length ? "No matching projects" : "Plan your first project"}</h3><p>{projects.length ? "Try another search or status." : "Start with the brief, then add the skills and roles your team will need."}</p>{!projects.length && <button className="manager-primary" onClick={onCreate}>Create project</button>}</div>}
      </section>;
}
