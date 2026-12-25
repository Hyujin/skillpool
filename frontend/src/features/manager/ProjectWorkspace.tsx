import { Status } from "../../components/Status";
import type { RefObject } from "react";
import { useState } from "react";
import type { ManagerProject, ManagerSection, Skill } from "../../api/managerApi";
import ProjectRecommendations, { type StaffingActions } from "../../components/ProjectRecommendations";
import ProjectStaffingTimeline from "./ProjectStaffingTimeline";
import TeamStaffingOverview from "../../components/TeamStaffingOverview";
import ProjectOffboarding from "./ProjectOffboarding";
import ProjectEditor from "./ProjectEditor";
import type { ProjectEditorState } from "./useProjectEditor";

const sections: ManagerSection[] = ["Overview", "Requirements", "Staffing", "Staffing Progress", "Timeline"];
export default function ProjectWorkspace({ project, projects, catalog, section, onSection, onSelect, onBack,
  onEdit, editor, loading, onReload, staffingActions }: {
  project: ManagerProject; projects: ManagerProject[]; catalog: Skill[]; section: ManagerSection;
  onSection: (section: ManagerSection) => void; onSelect: (project: ManagerProject) => void;
  onBack: () => void; onEdit: () => void; editor: ProjectEditorState; loading: boolean; onReload: () => void; staffingActions: RefObject<StaffingActions | null>;
}) {
  const [assignmentRevision, setAssignmentRevision] = useState(0);
  return <section className="project-workspace" aria-label="Project workspace">
    <header className="manager-panel project-workspace-header">
      <div className="project-workspace-toolbar"><button type="button" onClick={onBack} disabled={editor.saving}>Back to projects</button>
      <label>Selected project<select value={project.id} disabled={editor.saving || loading} onChange={event => {
        const next = projects.find(item => item.id === Number(event.target.value)); if (next) onSelect(next);
      }}>{projects.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}</select></label></div>
      <div className="project-workspace-title"><h1>{project.name}</h1><Status state={project.status.toLowerCase()}><span className="manager-status">{project.status}</span></Status></div>
      <dl className="project-workspace-meta" aria-label="Project details">
        <div><dt>Client</dt><dd>{project.client_name || "Internal project"}</dd></div>
        <div><dt>Project period</dt><dd><time dateTime={project.start_date}>{project.start_date}</time><span aria-hidden="true"> &ndash; </span><span className="manager-sr-only"> to </span><time dateTime={project.end_date}>{project.end_date}</time></dd></div>
        <div><dt>Work arrangement</dt><dd>{project.work_arrangement}</dd></div>
      </dl>
      <button type="button" className="project-edit-action" onClick={onEdit} disabled={editor.saving || loading}>View & edit</button>
    </header>
    <div role="tablist" aria-label="Project sections" className="project-workspace-nav">
      {sections.map(item => <button type="button" key={item} role="tab" id={`project-tab-${item.replaceAll(" ", "-")}`}
        tabIndex={section === item ? 0 : -1} onKeyDown={event => {
          const current = sections.indexOf(item);
          const next = event.key === "ArrowRight" ? (current + 1) % sections.length
            : event.key === "ArrowLeft" ? (current + sections.length - 1) % sections.length
              : event.key === "Home" ? 0 : event.key === "End" ? sections.length - 1 : -1;
          if (next < 0) return;
          event.preventDefault(); onSection(sections[next]);
          document.getElementById(`project-tab-${sections[next].replaceAll(" ", "-")}`)?.focus();
        }}
        aria-selected={section === item} aria-controls={item === "Staffing" ? "project-recommendations" : `project-${item.replaceAll(" ", "-")}`}
        onClick={() => onSection(item)}>{item}</button>)}
    </div>
    <div role="tabpanel" id="project-Overview" aria-labelledby="project-tab-Overview" hidden={section !== "Overview"}>
      <section className="manager-panel project-overview"><div className="workspace-section-heading"><div><p className="manager-eyebrow">OVERVIEW</p><h2>Project summary</h2></div><span className="workspace-metadata">Saved version {project.version}</span></div>
        <p className="project-description">{project.description || "No description yet."}</p>
        <dl className="project-facts">
          <div><dt>Location</dt><dd>{project.location || "No location specified"}</dd></div>
          <div><dt>Planned team</dt><dd>{project.staffing.reduce((sum, need) => sum + need.headcount, 0)} people</dd></div>
          <div><dt>Project technologies</dt><dd>{project.skills.length} recorded</dd></div>
          <div><dt>Important periods</dt><dd>{project.critical_periods.length} recorded</dd></div>
        </dl>
      </section>
    </div>
    <div role="tabpanel" id="project-Requirements" aria-labelledby="project-tab-Requirements" hidden={section !== "Requirements"}>
      {editor.editing === project.id ? <ProjectEditor editor={editor} catalog={catalog} /> : <section className="manager-panel project-requirements">
        <div className="workspace-section-heading"><div><p className="manager-eyebrow">PLANNING</p><h2>Saved requirements</h2></div><button type="button" onClick={onEdit} disabled={editor.saving || loading}>Edit requirements</button></div>
      <div className="project-requirement-grid"><section className="project-requirement-group"><h3>Project technologies</h3>
        {project.skills.length ? <ul>{project.skills.map(need => <li key={need.skill_id}>
          {catalog.find(skill => skill.id === need.skill_id)?.name ?? `Skill ${need.skill_id}`} · {need.priority} · {need.proficiency}
        </li>)}</ul> : <p>No project technologies recorded.</p>}
        </section><section className="project-requirement-group"><h3>Staffing needs</h3>{project.staffing.length ? <ul>{project.staffing.map((need, index) => <li key={index}>
          {need.role} · {need.seniority} · {need.headcount} people
          {need.skills == null ? <p>Role skills have not been reviewed.</p> : need.skills.length === 0 ? <p>No role skills required.</p> :
            <ul>{need.skills.map(skill => <li key={skill.skill_id}>
              {catalog.find(item => item.id === skill.skill_id)?.name ?? `Skill ${skill.skill_id}`} · {skill.priority === "mandatory" ? "Required" : "Preferred"} · {skill.proficiency}
              {skill.minimum_years != null && ` · ${skill.minimum_years} years minimum`}
            </li>)}</ul>}
        </li>)}</ul> : <p>No staffing roles.</p>}
        </section><section className="project-requirement-group"><h3>Important periods</h3>{project.critical_periods.length ? <ul>{project.critical_periods.map((period, index) => <li key={index}>
          {period.name} · {period.start_date} → {period.end_date} · {period.importance}
        </li>)}</ul> : <p>No important periods.</p>}
        </section></div>
      </section>}
    </div>
    {/* Keep recommendation and analyst state mounted across tab changes. */}
    <div role="tabpanel" id="project-recommendations" aria-labelledby="project-tab-Staffing" hidden={section !== "Staffing"}>
      <ProjectRecommendations project={project} projects={projects} actionsRef={staffingActions} outdated={editor.editing !== null || editor.saving || editor.conflict || loading}
        onReloadProject={onReload} />
    </div>
    <div role="tabpanel" id="project-Staffing-Progress" aria-labelledby="project-tab-Staffing-Progress"
      hidden={section !== "Staffing Progress"}>
      {section === "Staffing Progress" && <TeamStaffingOverview key={project.version}
        projectId={project.id} version={project.version}
        onAssignmentsChanged={() => setAssignmentRevision(value => value + 1)}
        onRole={index => { onSection("Staffing"); staffingActions.current?.findCandidates(index); }}
        onInvitations={role => { onSection("Staffing"); staffingActions.current?.viewInvitations(role); }} />}
      {section === "Staffing Progress" && <ProjectOffboarding key={`offboarding-${project.id}`}
        projectId={project.id} assignmentRevision={assignmentRevision} />}
    </div>
    <div role="tabpanel" id="project-Timeline" aria-labelledby="project-tab-Timeline" hidden={section !== "Timeline"}>
      {section === "Timeline" && <ProjectStaffingTimeline key={project.version} project={project} />}
    </div>
  </section>;
}
