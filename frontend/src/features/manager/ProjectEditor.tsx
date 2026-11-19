import { useState, type FormEvent, type ReactNode } from "react";
import type { ManagerApiError, PlanningGrades, Skill } from "../../api/managerApi";
import { MAX_PROJECT_SKILLS, type ProjectEditorState } from "./useProjectEditor";
import ProjectEditorSection from "./ProjectEditorSection";
const statuses = ["Draft", "Planning", "Active", "Completed", "Cancelled"];
const options = (values: string[]) => values.map(value => <option key={value}>{value}</option>);
const sections = {
  details: "Project Details", technologies: "Project Technologies", milestones: "Important Project Milestones",
  staffing: "Staffing Requirements",
};
type Section = keyof typeof sections;
const sectionIds = Object.keys(sections) as Section[];
const gradeLevels = [8, 9, 10, 11, 12, 13, 14, 15];

function issueLabel(issue: ManagerApiError["issues"][number]) {
  const field = issue.loc?.at(-1);
  if (typeof field !== "string" || field === "body") return issue.msg;
  const label = field === "skills" && issue.loc?.[1] === "staffing" ? "role skills" : field.replaceAll("_", " ");
  return `${label.charAt(0).toUpperCase()}${label.slice(1)}: ${issue.msg}`;
}

function appendIssue<K extends string | number>(messages: Partial<Record<K, string>>, key: K, message: string) {
  messages[key] = [...new Set([...(messages[key]?.split("\n") ?? []), message])].join("\n");
}

function validationSections(issue: ManagerApiError["issues"][number]): Section[] {
  switch (issue.loc?.[1]) {
    case "skills": return ["technologies"];
    case "staffing": return ["staffing"];
    case "critical_periods": return ["milestones"];
    case undefined:
      if (/critical periods/i.test(issue.msg)) return ["milestones"];
      if (/each skill may appear/i.test(issue.msg)) return ["technologies"];
      if (/skills.*catalog/i.test(issue.msg)) return ["technologies", "staffing"];
      if (/staffing|duplicate requirements/i.test(issue.msg)) return ["staffing"];
      return ["details"];
    default: return ["details"];
  }
}

export default function ProjectEditor({ editor, catalog }: { editor: ProjectEditorState; catalog: Skill[] }) {
  const { editing, brief, setBrief, saving, reloading, conflict, error, closeEditor, reloadProject, save, field, updateSkill, updateStaff, updatePeriod } = editor;
  const { missingProjectSkills, roleOnlySkills, reviewSkillDifferences, keepRoleOnly, addToProjectSkills } = editor;
  const names = new Map(catalog.map(skill => [skill.id, skill.name]));
  const skillName = (id: number) => names.get(id) ?? `Skill ${id}`;
  const missing = new Set(missingProjectSkills);
  const availableSlots = MAX_PROJECT_SKILLS - brief.skills.length;
  const hasUnreviewedSkills = missingProjectSkills.some(id => !roleOnlySkills.has(id));
  const [expanded, setExpanded] = useState<Section[]>(["details"]);
  const [issues, setIssues] = useState<Partial<Record<Section, string>>>({});
  const [collapsedRoles, setCollapsedRoles] = useState<number[]>([]);
  const [roleIssues, setRoleIssues] = useState<Partial<Record<number, string>>>({});
  function revealProblems(problems: Partial<Record<Section, string>>, affectedRoles: Partial<Record<number, string>>,
    expandAllRoles = false) {
    setIssues(problems);
    setRoleIssues(affectedRoles);
    setExpanded(current => [...new Set([...current, ...sectionIds.filter(id => problems[id])])]);
    setCollapsedRoles(current => expandAllRoles ? [] : current.filter(index => !affectedRoles[index]));
  }
  function removeRole(index: number) {
    setBrief(previous => ({ ...previous, staffing: previous.staffing.filter((_, i) => i !== index) }));
    setCollapsedRoles(current => current.filter(i => i !== index).map(i => i > index ? i - 1 : i));
    setRoleIssues(current => Object.fromEntries(Object.entries(current)
      .filter(([i]) => Number(i) !== index)
      .map(([i, message]) => [Number(i) > index ? Number(i) - 1 : Number(i), message])));
  }
  function submit(event: FormEvent<HTMLFormElement>) {
    const problems: Partial<Record<Section, string>> = {};
    const affectedRoles: Partial<Record<number, string>> = {};
    const invalid = [...event.currentTarget.querySelectorAll<HTMLInputElement | HTMLSelectElement | HTMLTextAreaElement>("input:invalid, select:invalid, textarea:invalid")];
    for (const control of invalid) {
      const id = control.closest<HTMLElement>("[data-editor-section]")?.dataset.editorSection as Section | undefined;
      const label = control.labels?.[0]?.firstChild?.textContent?.trim();
      const message = [label, control.validationMessage].filter(Boolean).join(". ");
      const roleIndex = control.closest<HTMLElement>("[data-staffing-role]")?.dataset.staffingRole;
      if (id) problems[id] ??= message;
      if (roleIndex !== undefined) affectedRoles[Number(roleIndex)] ??= message;
    }
    if (invalid.length) {
      event.preventDefault();
      revealProblems(problems, affectedRoles);
      requestAnimationFrame(() => invalid[0].focus());
      return;
    }
    setIssues({});
    setRoleIssues({});
    void save(event, failure => {
      const serverProblems: Partial<Record<Section, string>> = {};
      const affectedRoles: Partial<Record<number, string>> = {};
      let expandAllRoles = false;
      for (const issue of failure.issues.length ? failure.issues : [{ msg: failure.message }]) {
        const sectionsWithIssue = validationSections(issue);
        const message = issueLabel(issue);
        for (const id of sectionsWithIssue) {
          const roleIndex = issue.loc?.[2];
          if (id === "staffing" && typeof roleIndex === "number" && brief.staffing[roleIndex]) {
            appendIssue(affectedRoles, roleIndex, message);
            appendIssue(serverProblems, id, "Review the highlighted staffing roles.");
          } else {
            appendIssue(serverProblems, id, message);
            if (id === "staffing") expandAllRoles = true;
          }
        }
      }
      revealProblems(serverProblems, affectedRoles, expandAllRoles);
    });
  }
  const section = (id: Section, children: ReactNode) => <ProjectEditorSection id={id} title={sections[id]}
    expanded={expanded.includes(id)} disabled={saving || reloading} error={issues[id]}
    toggle={() => setExpanded(current => current.includes(id) ? current.filter(item => item !== id) : [...current, id])}>
    {children}
  </ProjectEditorSection>;
  return <section className="manager-panel"><h2>{editing === "new" ? "Create project" : "Edit project"}</h2><p>Save a draft while you shape your staffing needs.</p>
        <form noValidate onSubmit={submit} className="manager-form">
          <div className="manager-editor-controls">
            <button type="button" onClick={() => { setExpanded(sectionIds); setCollapsedRoles([]); }}>Expand All</button>
            <button type="button" onClick={() => { setExpanded([]); setCollapsedRoles(brief.staffing.map((_, index) => index)); }}>Collapse All</button>
          </div>
          {section("details", <div className="manager-fields">
            <label>Project name<input required maxLength={200} value={brief.name} onChange={e => field("name", e.target.value)} /></label>
            <label>Client<input maxLength={150} value={brief.client_name} onChange={e => field("client_name", e.target.value)} /></label>
            <label>Start date<input type="date" required value={brief.start_date} onChange={e => field("start_date", e.target.value)} /></label>
            <label>End date<input type="date" required min={brief.start_date} value={brief.end_date} onChange={e => field("end_date", e.target.value)} /></label>
            <label>Status<select value={brief.status} onChange={e => field("status", e.target.value)}>{options(statuses)}</select></label>
            <label>Work arrangement<select value={brief.work_arrangement} onChange={e => field("work_arrangement", e.target.value)}>{options(["Remote", "Hybrid", "Onsite"])}</select></label>
            <label>Location{brief.work_arrangement !== "Remote" ? " (required)" : " (optional)"}<input required={brief.work_arrangement !== "Remote"} maxLength={200} value={brief.location} onChange={e => field("location", e.target.value)} /></label>
            <label className="manager-wide">Description<textarea rows={3} maxLength={2000} value={brief.description} onChange={e => field("description", e.target.value)} /></label>
          </div>)}
          {section("technologies", <><p>Record technologies for the project overview. Use Staffing Requirements to set candidate qualifications.</p>
            {brief.skills.map((need, index) => <div className="manager-repeat" key={index}>
              <label>Skill<select required value={need.skill_id || ""} onChange={e => updateSkill(index, { skill_id: Number(e.target.value) })}><option value="">Select skill</option>{catalog.filter(s => s.id === need.skill_id || !brief.skills.some(n => n.skill_id === s.id)).map(s => <option key={s.id} value={s.id}>{s.name}</option>)}</select></label>
              <label>Priority<select value={need.priority} onChange={e => updateSkill(index, { priority: e.target.value })}><option value="mandatory">Mandatory</option><option value="secondary">Secondary</option></select></label>
              <label>Minimum proficiency<select value={need.proficiency} onChange={e => updateSkill(index, { proficiency: e.target.value })}>{options(["Beginner", "Intermediate", "Advanced", "Expert"])}</select></label>
              <button type="button" aria-label={`Remove skill ${index + 1}`} onClick={() => setBrief(p => ({ ...p, skills: p.skills.filter((_, i) => i !== index) }))}>Remove</button>
            </div>)}<button type="button" disabled={brief.skills.length >= Math.min(catalog.length, MAX_PROJECT_SKILLS)} onClick={() => setBrief(p => ({ ...p, skills: [...p.skills, { skill_id: 0, priority: "mandatory", proficiency: "Intermediate" }] }))}>+ Add skill</button>
            {!catalog.length && <p>The skill catalog is empty. Skills can be added to this brief once the catalog is populated.</p>}
          </>)}
          {section("milestones", <><p>Record milestones that need extra scheduling attention.</p>
            {brief.critical_periods.map((period, index) => <div className="manager-repeat manager-period" key={index}>
              <label>Milestone<input required maxLength={150} value={period.name} onChange={e => updatePeriod(index, { name: e.target.value })} /></label>
              <label>Start<input type="date" required min={brief.start_date} max={brief.end_date} value={period.start_date} onChange={e => updatePeriod(index, { start_date: e.target.value })} /></label>
              <label>End<input type="date" required min={period.start_date || brief.start_date} max={brief.end_date} value={period.end_date} onChange={e => updatePeriod(index, { end_date: e.target.value })} /></label>
              <label>Importance<select value={period.importance} onChange={e => updatePeriod(index, { importance: e.target.value })}><option value="important">Important</option><option value="critical">Critical</option></select></label>
              <button type="button" aria-label={`Remove period ${index + 1}`} onClick={() => setBrief(p => ({ ...p, critical_periods: p.critical_periods.filter((_, i) => i !== index) }))}>Remove</button>
            </div>)}<button type="button" disabled={brief.critical_periods.length >= 50} onClick={() => setBrief(p => ({ ...p, critical_periods: [...p.critical_periods, { name: "", start_date: "", end_date: "", importance: "important" }] }))}>+ Add period</button>
          </>)}
          {section("staffing", <>
            {brief.staffing.map((need, index) => <ProjectEditorSection key={index} id="staffing" roleIndex={index}
              title={`${index + 1}. ${need.role.trim() || "New staffing role"}`}
              summary={`${need.seniority === "Any" ? "Any seniority" : need.seniority} · Headcount: ${need.headcount}`}
              expanded={!collapsedRoles.includes(index)} error={roleIssues[index]} disabled={saving || reloading}
              toggle={() => setCollapsedRoles(current => current.includes(index) ? current.filter(i => i !== index) : [...current, index])}>
              <div className="manager-repeat">
              <label>Role<input required maxLength={150} value={need.role} onChange={e => updateStaff(index, { role: e.target.value })} placeholder="e.g. Backend engineer" /></label>
              <label>Seniority<select value={need.seniority} onChange={e => updateStaff(index, { seniority: e.target.value })}>{options(["Any", "Junior", "Mid-level", "Senior", "Lead"])}</select></label>
              <label>Headcount<input type="number" required min={1} max={1000} value={need.headcount} onChange={e => updateStaff(index, { headcount: Number(e.target.value) })} /></label>
              <button type="button" aria-label={`Remove staffing role ${index + 1}`} onClick={() => removeRole(index)}>Remove</button>
            </div>
              <fieldset><legend>Skills for {need.role.trim() || `staffing role ${index + 1}`}</legend>
                {need.skills == null && <p>Review the project technologies and add the skills that apply to this role, or confirm that no skills are required.</p>}
                {(need.skills ?? []).map((skill, skillIndex, skills) => {
                  const update = (patch: Partial<typeof skill>) => updateStaff(index, {
                    skills: skills.map((item, i) => i === skillIndex ? { ...item, ...patch } : item),
                  });
                  return <div className="manager-repeat" key={skillIndex}>
                    <label>Role skill<select required value={skill.skill_id || ""} onChange={e => update({ skill_id: Number(e.target.value) })}>
                      <option value="">Select skill</option>{catalog.filter(s => s.id === skill.skill_id || !skills.some(item => item.skill_id === s.id)).map(s => <option key={s.id} value={s.id}>{s.name}</option>)}
                    </select></label>
                    <label>Role skill priority<select value={skill.priority} onChange={e => update({ priority: e.target.value })}><option value="mandatory">Required</option><option value="secondary">Preferred</option></select></label>
                    <label>Role skill proficiency<select value={skill.proficiency} onChange={e => update({ proficiency: e.target.value })}>{options(["Beginner", "Intermediate", "Advanced", "Expert"])}</select></label>
                    <button type="button" aria-label={`Remove role skill ${skillIndex + 1}`} onClick={() => updateStaff(index, { skills: skills.filter((_, i) => i !== skillIndex) })}>Remove</button>
                    <label>Minimum skill years (optional)<input type="number" min={0} max={60} step="any" value={skill.minimum_years ?? ""} onChange={e => update({ minimum_years: e.target.value === "" ? null : Number(e.target.value) })} /></label>
                    {missing.has(skill.skill_id) && !roleOnlySkills.has(skill.skill_id) &&
                      <div className="manager-state manager-state--warning manager-wide">
                        <p role="status">{skillName(skill.skill_id)} is missing from the project's technologies.</p>
                        <button type="button" disabled={availableSlots === 0} onClick={() => addToProjectSkills([skill.skill_id])}>Add to Project Skills</button>{" "}
                        <button type="button" onClick={() => keepRoleOnly([skill.skill_id])}>Keep Role Only</button>
                      </div>}
                  </div>;
                })}
                <button type="button" disabled={(need.skills?.length ?? 0) >= Math.min(catalog.length, 100)} onClick={() => updateStaff(index, { skills: [...(need.skills ?? []), { skill_id: 0, priority: "mandatory", proficiency: "Intermediate" }] })}>Add role skill</button>
                {need.skills == null && <button type="button" onClick={() => updateStaff(index, { skills: [] })}>Confirm no role skills</button>}
              </fieldset>
              <fieldset><legend>Salary grades (optional)</legend>
                <div className="manager-fields">
                  {(["minimum", "maximum", "preferred"] as const).map(grade => <label key={grade}>
                    {{ minimum: "Minimum salary grade", maximum: "Maximum salary grade", preferred: "Preferred salary grade" }[grade]}
                    <select value={need.salary_grades?.[grade] ?? ""} onChange={event => {
                      const grades: PlanningGrades = { ...need.salary_grades, [grade]: event.target.value ? Number(event.target.value) : null };
                      updateStaff(index, { salary_grades: Object.values(grades).some(value => value != null) ? grades : null });
                    }}>
                      <option value="">Any</option>{gradeLevels.map(level => <option key={level} value={level}>SP-{level}</option>)}
                    </select>
                  </label>)}
                </div>
              </fieldset>
            </ProjectEditorSection>)}<button type="button" disabled={brief.staffing.length >= 50} onClick={() => setBrief(p => ({ ...p, staffing: [...p.staffing, { role: "", seniority: "Any", headcount: 1, skills: [] }] }))}>+ Add role</button>
          </>)}
          {error && <p className="manager-error" role="alert">{error}</p>}
          {reviewSkillDifferences && missingProjectSkills.length > 0 &&
            <fieldset className="manager-state manager-state--warning" disabled={saving || reloading}>
              <legend>Review role-only skills</legend>
              <p role="status">{hasUnreviewedSkills ? "Add these skills to the project overview or keep them on their roles before saving." : "Your role-only choices are ready to save."}</p>
              <ul>{missingProjectSkills.map(id => <li key={id}>{skillName(id)}{roleOnlySkills.has(id) && " (keep on roles only)"}</li>)}</ul>
              {missingProjectSkills.length > availableSlots && <p>The project overview can contain up to {MAX_PROJECT_SKILLS} skills.</p>}
              <button type="button" disabled={missingProjectSkills.length > availableSlots} onClick={() => addToProjectSkills(missingProjectSkills)}>Add All Missing to Project Skills</button>{" "}
              <button type="button" disabled={!hasUnreviewedSkills} onClick={() => keepRoleOnly(missingProjectSkills)}>Keep All Role Only</button>
            </fieldset>}
          <div className="manager-form-actions"><button type="button" disabled={saving} onClick={closeEditor}>Cancel</button>{conflict && <button type="button" disabled={saving || reloading} onClick={reloadProject}>{reloading ? "Reloading…" : "Reload latest project"}</button>}<button className="manager-primary" disabled={saving || reloading || conflict}>{saving ? "Saving…" : "Save project"}</button></div>
        </form>
      </section>;
}
