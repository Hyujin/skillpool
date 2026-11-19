import { useEffect, useRef, useState, type FormEvent } from "react";
import { managerApi, ManagerApiError, type ManagerProject, type ProjectBrief, type ProjectPayload, type SkillNeed, type StaffingNeed, type Period } from "../../api/managerApi";
export const MAX_PROJECT_SKILLS = 100;
export const emptyBrief = (): ProjectBrief => ({ name: "", client_name: "", description: "", start_date: "", end_date: "",
  status: "Draft", work_arrangement: "Remote", location: "", skills: [], staffing: [], critical_periods: [] });
export function useProjectEditor({ onSaved, setProjects }: {
  onSaved: (project: ManagerProject) => void; setProjects: (projects: ManagerProject[]) => void;
}) {
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const [editing, setEditing] = useState<number | "new" | null>(null);
  const [brief, setBrief] = useState<ProjectBrief>(emptyBrief);
  const [saving, setSaving] = useState(false);
  const [conflict, setConflict] = useState(false);
  const [reloading, setReloading] = useState(false);
  const [roleOnlySkills, setRoleOnlySkills] = useState<Set<number>>(() => new Set());
  const [reviewSkillDifferences, setReviewSkillDifferences] = useState(false);
  const projectSkillIds = new Set(brief.skills.map(skill => skill.skill_id));
  const missingProjectSkills = [...new Set(brief.staffing.flatMap(role => (role.skills ?? [])
    .map(skill => skill.skill_id)
    .filter(id => id > 0 && !projectSkillIds.has(id))))];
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

  function openProject(project?: ManagerProject) {
    if (pendingSave.current) return false;
    const target = project?.id ?? "new";
    if (editing === target || !canDiscardChanges()) return false;
    const nextBrief = project ? { ...project, client_name: project.client_name ?? "", description: project.description ?? "", location: project.location ?? "" } : emptyBrief();
    editorSession.current += 1;
    pendingReload.current = null;
    setReloading(false); setConflict(false);
    loadedVersion.current = project?.version ?? null;
    initialBrief.current = JSON.stringify(nextBrief);
    setBrief(nextBrief);
    resetSkillReview();
    setEditing(target); setError(""); setMessage("");
    return true;
  }
  function canDiscardChanges() {
    return editing === null || JSON.stringify(brief) === initialBrief.current
      || window.confirm("Discard your unsaved project changes?");
  }
  function closeEditor() {
    if (pendingSave.current || !canDiscardChanges()) return false;
    editorSession.current += 1;
    pendingReload.current = null;
    setReloading(false); setConflict(false);
    setEditing(null); setError("");
    return true;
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
      const latest = await managerApi.listProjects();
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
      resetSkillReview();
      setConflict(false); setError("");
    } catch (err) {
      if (isCurrentReload()) setError(err instanceof Error ? err.message : "Unable to reload project. Your draft has been kept.");
    } finally {
      if (isCurrentReload()) { pendingReload.current = null; setReloading(false); }
    }
  }
  async function save(event: FormEvent<HTMLFormElement>, onValidation?: (error: ManagerApiError) => void) {
    event.preventDefault();
    if (pendingSave.current || pendingReload.current || editing === null || conflict) return;
    if (missingProjectSkills.some(id => !roleOnlySkills.has(id))) {
      setReviewSkillDifferences(true);
      return;
    }
    const session = editorSession.current;
    const request = {};
    pendingSave.current = request;
    const isCurrentSave = () => editorSession.current === session && pendingSave.current === request;
    setError(""); setSaving(true);
    try {
      const payload: ProjectPayload = { name: brief.name.trim(), client_name: brief.client_name.trim() || null,
        description: brief.description.trim() || null, start_date: brief.start_date, end_date: brief.end_date,
        status: brief.status, work_arrangement: brief.work_arrangement, location: brief.location.trim() || null,
        skills: brief.skills, staffing: brief.staffing, critical_periods: brief.critical_periods,
        budget: brief.budget };
      const saved = editing === "new" ? await managerApi.createProject(payload)
        : await managerApi.updateProject(editing, { ...payload, version: loadedVersion.current! });
      if (!isCurrentSave()) return;
      onSaved(saved);
      setEditing(null); setMessage(`${saved.name} saved successfully.`);

    } catch (err) {
      if (isCurrentSave() && err instanceof ManagerApiError && err.status === 409) {
        setConflict(true);
        setError("This project changed since you opened it. Your unsaved draft has been kept. Reload the latest saved project before saving again.");
        return;
      }
      if (isCurrentSave()) {
        if (onValidation && err instanceof ManagerApiError && err.status === 422
            && err.issues.some(issue => issue.loc?.length)) {
          onValidation(err);
        } else {
          setError(err instanceof Error ? err.message : "Unable to save project.");
        }
      }
    } finally {
      if (isCurrentSave()) { pendingSave.current = null; setSaving(false); }
    }
  }
  function resetSkillReview() {
    setRoleOnlySkills(new Set());
    setReviewSkillDifferences(false);
  }
  function keepRoleOnly(ids: number[]) {
    setRoleOnlySkills(previous => new Set([...previous, ...ids]));
  }
  function addToProjectSkills(ids: number[]) {
    setBrief(previous => {
      const existing = new Set(previous.skills.map(skill => skill.skill_id));
      const additions = [...new Set(ids)].filter(id => id > 0 && !existing.has(id));
      if (!additions.length || previous.skills.length + additions.length > MAX_PROJECT_SKILLS) return previous;
      return { ...previous, skills: [...previous.skills, ...additions.map(skill_id => ({
        skill_id, priority: "secondary", proficiency: "Intermediate",
      }))] };
    });
  }
  const field = (key: keyof ProjectBrief, value: string) => setBrief(p => ({ ...p, [key]: value }));
  function updateSkill(index: number, patch: Partial<SkillNeed>) { setBrief(p => ({ ...p, skills: p.skills.map((item, i) => i === index ? { ...item, ...patch } : item) })); }
  function updateStaff(index: number, patch: Partial<StaffingNeed>) { setBrief(p => ({ ...p, staffing: p.staffing.map((item, i) => i === index ? { ...item, ...patch } : item) })); }
  function updatePeriod(index: number, patch: Partial<Period>) { setBrief(p => ({ ...p, critical_periods: p.critical_periods.map((item, i) => i === index ? { ...item, ...patch } : item) })); }
  return { editing, brief, setBrief, saving, reloading, conflict, error, setError, message,
    setMessage, openProject, closeEditor, reloadProject, save, field, updateSkill, updateStaff, updatePeriod,
    missingProjectSkills, roleOnlySkills, reviewSkillDifferences, keepRoleOnly, addToProjectSkills };
}
export type ProjectEditorState = ReturnType<typeof useProjectEditor>;
