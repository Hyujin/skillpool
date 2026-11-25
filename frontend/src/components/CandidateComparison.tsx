import type { Candidate } from "../api/managerApi";
import "./CandidateComparison.css";

type SkillEvidence = Candidate["matched_skills"][number];

const hasNumber = (value: unknown): value is number =>
  typeof value === "number" && Number.isFinite(value);

const isRecorded = (skill: SkillEvidence) =>
  Boolean(skill.actual_proficiency?.trim()) || hasNumber(skill.years_experience);

function skillLabel(skill: SkillEvidence) {
  const years = skill.years_experience;
  if (!hasNumber(years)) return skill.name;
  const minimum = skill.minimum_years;
  return `${skill.name} · ${hasNumber(minimum) && years < minimum ? `${years}/${minimum}` : years} yrs`;
}

function SkillSummary({ recorded, missing, expanded = false }: {
  recorded: SkillEvidence[]; missing: SkillEvidence[]; expanded?: boolean;
}) {
  return <>
    {!!recorded.length && <p>{expanded && <strong>Recorded: </strong>}{recorded.map(skillLabel).join(" · ")}</p>}
    {!!missing.length && <p className="candidate-gap"><strong>{expanded ? "Missing:" : "Missing skills:"}</strong>{" "}
      {missing.map(skill => skill.name).join(" · ")}</p>}
    {!recorded.length && !missing.length && <p>{expanded ? "No skill evidence available." : "—"}</p>}
  </>;
}

type InviteCandidate = (candidate: Candidate, eligible: boolean, capacity: number | null) => void;

function CandidateRow({ candidate, eligible, onInvite }: {
  candidate: Candidate; eligible: boolean; onInvite?: InviteCandidate;
}) {
  const skills = candidate.matched_skills ?? [];
  const required = skills.filter(skill => skill.priority === "mandatory");
  const recorded = skills.filter(isRecorded);
  const missing = required.filter(skill => !isRecorded(skill) && skill.meets_requirement === false);
  const notes = candidate.data_quality_flags ?? [];
  const refinement = candidate.refinement_evidence ?? [];
  const gaps = (candidate.missing_requirements ?? []).filter(gap =>
    !required.some(skill => gap === `Mandatory skill gap: ${skill.name} (${skill.required_proficiency})`));
  const components = Object.entries(candidate.score_components ?? {});
  const availability = candidate.availability;
  const capacityKnown = availability?.working_days !== 0 &&
    !notes.includes("Unknown overlapping assignment dates, status or allocation");
  const minimum = capacityKnown ? availability?.minimum_percent : null;
  const average = capacityKnown ? availability?.average_percent : null;
  const schedule = [
    [availability?.approved_leave_days, "of approved leave"],
    [availability?.pending_leave_days, "of pending leave"],
    [availability?.critical_conflict_days, "with conflicts in important periods"],
  ] as const;
  const events = schedule.flatMap(([days, label]) =>
    hasNumber(days) && days > 0 ? [`${days} ${days === 1 ? "day" : "days"} ${label}`] : []);
  const otherWarnings = (candidate.scheduling_warnings ?? []).filter(warning =>
    !((availability?.approved_leave_days && /^Approved unavailability overlaps \d+ working days$/.test(warning))
      || (availability?.pending_leave_days && /^Pending unavailability may affect \d+ working days$/.test(warning))
      || (availability?.critical_conflict_days && /^Scheduling conflicts during \d+ important-period working days$/.test(warning))));

  return <li className="candidate-comparison-row">
    <div className="candidate-summary-grid">
      <div className="candidate-identity">
        <h4>{candidate.display_name}</h4>
        <p>{[candidate.job_title, candidate.seniority].filter(Boolean).join(" · ")}</p>
      </div>
      <div className="candidate-fit"><span className="candidate-mobile-label">Technical fit</span>
        <strong>{hasNumber(candidate.score) ? `${candidate.score.toFixed(1)}/100` : "Not recorded"}</strong>
      </div>
      <div>
        <span className="candidate-mobile-label">Availability</span>
        <p>{hasNumber(minimum) ? `${minimum}% minimum` : "Capacity unknown"}</p>
        <p className={eligible ? "candidate-eligible" : "candidate-gap"}>{eligible ? "Eligible" : "Not eligible"}</p>
      </div>
      <div className="candidate-skills-cell">
        <span className="candidate-mobile-label">Required skills</span>
        <div className="candidate-skills-action">
          <div className="candidate-skills-text">
            <SkillSummary recorded={required.filter(isRecorded)} missing={missing} />
          </div>
          {onInvite && <div className="candidate-invite-action">
            <button type="button" className="candidate-invite" aria-label={`Invite ${candidate.display_name}`} disabled={!eligible}
              onClick={() => onInvite(candidate, eligible, hasNumber(minimum) ? minimum : null)}>Invite</button>
          </div>}
        </div>
      </div>
    </div>
    <details className="candidate-evidence">
      <summary>View evidence<span className="manager-sr-only"> for {candidate.display_name}</span></summary>
      <div className="candidate-evidence-body">
        <section>
          <h5>Skills</h5>
          <SkillSummary recorded={recorded} missing={skills.filter(skill => !isRecorded(skill) && skill.meets_requirement === false && skill.priority !== "secondary")} expanded />
        </section>
        <section>
          <h5>Availability</h5>
          <p>{hasNumber(minimum) ? `${minimum}% minimum capacity` : "Capacity unknown"}
            {hasNumber(average) && average !== minimum && ` · ${average}% average`}</p>
          {!!(events.length || otherWarnings.length) && <ul>{[...events, ...otherWarnings].map(item => <li key={item}>{item}</li>)}</ul>}
        </section>
        {!!(components.length || skills.length || gaps.length || notes.length || refinement.length) && <details>
          <summary>Additional details</summary>
          {!!components.length && <section><h5>Score breakdown</h5><dl className="candidate-score-breakdown">
            {components.map(([key, value]) => <div key={key}><dt>{key.replaceAll("_", " ")}</dt>
              <dd>{hasNumber(value) ? value : "Not recorded"}</dd></div>)}
          </dl></section>}
          {!!skills.length && <section><h5>Skill requirements</h5><ul>{skills.map(skill => <li key={skill.skill_id}>
            <strong>{skill.name}</strong>{" · "}
            {skill.priority === "secondary" ? "Preferred" : "Required"} {skill.required_proficiency}
            {hasNumber(skill.minimum_years) && `, ${skill.minimum_years} yrs`}
            {skill.actual_proficiency && ` · Recorded ${skill.actual_proficiency}`}
            {skill.meets_requirement === false && (skill.priority === "secondary" ? " · Preference not met" : " · Below requirement")}
          </li>)}</ul></section>}
          {!!gaps.length && <section><h5>Other eligibility gaps</h5><ul>{gaps.map(gap => <li key={gap}>{gap}</li>)}</ul></section>}
          {!!refinement.length && <section><h5>Refinement preferences</h5><ul>{refinement.map(item => <li key={item}>{item}</li>)}</ul></section>}
          {!!notes.length && <section><h5>Data quality</h5><ul>{notes.map(note => <li key={note}>{note}</li>)}</ul></section>}
        </details>}
      </div>
    </details>
  </li>;
}

export default function CandidateComparison({ candidates, classification, onInvite }: {
  candidates: Candidate[]; classification: "eligible" | "near"; onInvite?: InviteCandidate;
}) {
  const eligible = classification === "eligible";
  return <div className="candidate-comparison">
    <div className="candidate-column-headings" aria-hidden="true">
      <span>Employee</span><span>Technical fit</span><span>Availability</span><span>Required skills</span>
    </div>
    <ol className="candidate-comparison-list" role="list" aria-label={eligible ? "Eligible candidate rankings" : "Near-match rankings"}>
      {candidates.map(candidate => <CandidateRow key={candidate.employee_id} candidate={candidate} eligible={eligible} onInvite={onInvite} />)}
    </ol>
  </div>;
}
