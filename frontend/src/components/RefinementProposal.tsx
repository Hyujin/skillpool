import { useState } from "react";
import type { AnalystCriteria, AnalystTurn, ProposedRefinement, Refinement, RefinementSkill } from "../api/managerApi";

const proficiencyLevels = ["Beginner", "Intermediate", "Advanced", "Expert"] as const;

export default function RefinementProposal({ response, criteria, role, disabled, onApply, onCancel }: {
  response: AnalystTurn & { proposal: ProposedRefinement }; role: string; disabled: boolean;
  criteria: AnalystCriteria;
  onApply: (proposal: ProposedRefinement) => Promise<boolean>; onCancel: () => void;
}) {
  const [draft, setDraft] = useState(response.proposal);
  const [editing, setEditing] = useState(false);
  const [busy, setBusy] = useState(false);
  const names = response.skill_labels ?? {};
  const preferences = draft.refinement;
  const valid = Number.isInteger(draft.required_allocation) && draft.required_allocation >= 1 && draft.required_allocation <= 100;
  function editPreferences(patch: Partial<Refinement>) {
    setDraft(current => current.refinement ? { ...current, refinement: { ...current.refinement, ...patch } } : current);
  }
  function skillList(group: "required_skills" | "preferred_skills", label: string) {
    const skills = preferences?.[group] ?? [];
    if (!skills.length) return null;
    return <div><strong>{label}</strong><ul>{skills.map((skill, index) => {
      const previous = criteria.refinement?.[group].find(item => item.skill_id === skill.skill_id);
      const change = !previous ? "Add" : previous.proficiency === skill.proficiency
        && previous.minimum_years === skill.minimum_years ? "Retain" : "Replace";
      return <li key={skill.skill_id}>{change}:{" "}
      {names[skill.skill_id] ?? `Skill ${skill.skill_id}`} — {editing
        ? <select aria-label={`${label} proficiency for ${names[skill.skill_id] ?? skill.skill_id}`}
            value={skill.proficiency} onChange={event => editPreferences({
              [group]: skills.map((item, i) => i === index ? { ...item, proficiency: event.target.value as RefinementSkill["proficiency"] } : item),
            })}>{proficiencyLevels.map(level => <option key={level}>{level}</option>)}</select>
        : skill.proficiency}
      </li>;
    })}</ul></div>;
  }
  return <section className="manager-state analyst-proposal" aria-label="Proposed recommendation refinement">
    <h3>Proposed recommendation refinement</h3>
    <p>Apply to: {role}. Keep the saved mandatory requirements and certifications.</p>
    {draft.reset ? <p>Clear the temporary criteria and restore the original search.</p> : <>
      <p>Use these temporary criteria in place of the current refinement.</p>
      {editing ? <label>Proposed allocation (%)
        <input type="number" min={1} max={100} value={draft.required_allocation || ""}
          onChange={event => setDraft(current => ({ ...current, required_allocation: Number(event.target.value) }))} />
      </label> : <p>{draft.required_allocation === criteria.required_allocation
        ? `Retain required allocation at ${draft.required_allocation}%.`
        : `Replace required allocation of ${criteria.required_allocation}% with ${draft.required_allocation}%.`}</p>}
      {skillList("required_skills", "Temporary required skills")}
      {skillList("preferred_skills", "Preferred skills")}
      {preferences && editing ? <>
        <label>Preferred seniority <select value={preferences.preferred_seniority ?? ""}
          onChange={event => editPreferences({ preferred_seniority: (event.target.value || null) as Refinement["preferred_seniority"] })}>
          <option value="">No preference</option>{["Junior", "Mid-level", "Senior", "Lead"].map(level => <option key={level}>{level}</option>)}
        </select></label>
        <label><input type="checkbox" checked={preferences.fewer_conflicts}
          onChange={event => editPreferences({ fewer_conflicts: event.target.checked })} /> Prefer fewer important-period conflicts</label>
      </> : <>
        {preferences?.preferred_seniority && <p>Prefer {preferences.preferred_seniority} seniority.</p>}
        {preferences?.fewer_conflicts && <p>Prefer fewer important-period conflicts.</p>}
      </>}
    </>}
    <div className="analyst-actions">
      <button type="button" className="manager-primary" disabled={disabled || busy || !valid} onClick={async () => {
        setBusy(true);
        try { if (await onApply(draft)) onCancel(); }
        finally { setBusy(false); }
      }}>Apply and recalculate</button>
      {!draft.reset && <button type="button" disabled={disabled || busy} onClick={() => setEditing(value => !value)}>{editing ? "Done editing" : "Edit criteria"}</button>}
      <button type="button" disabled={busy} onClick={onCancel}>Cancel</button>
    </div>
  </section>;
}
