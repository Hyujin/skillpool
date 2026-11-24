import type { Candidate } from "../api/managerApi";
import "./CandidateComparison.css";

const recorded = (value: number | null | undefined, suffix = "") =>
  typeof value === "number" && Number.isFinite(value) ? `${value}${suffix}` : "Not recorded";
const text = (value: string | null | undefined) => value?.trim() || "Not recorded";

export default function CandidateComparison({ candidates, classification }: {
  candidates: Candidate[]; classification: "eligible" | "near";
}) {
  return <div className={`candidate-comparison candidate-comparison--${classification}`}>
    <div className="candidate-column-headings" aria-hidden="true">
      <span>Employee / rank</span><span>Technical fit</span><span>Project-period capacity</span><span>Relevant skills</span>
    </div>
    <ol className="candidate-comparison-list" aria-label={classification === "eligible" ? "Eligible candidate rankings" : "Near-match rankings"}>
      {candidates.map((candidate, index) => {
        const skills = candidate.matched_skills ?? [];
        const missing = candidate.missing_requirements ?? [];
        const scheduling = candidate.scheduling_warnings ?? [];
        const notes = candidate.data_quality_flags ?? [];
        const components = Object.entries(candidate.score_components ?? {});
        return <li className="candidate-comparison-row" key={candidate.employee_id}>
          <div className="candidate-summary-grid">
            <div className="candidate-identity"><span className="candidate-rank" aria-label={`Recommendation rank ${index + 1}`}>{index + 1}</span>
              <div><h4>{text(candidate.display_name)}</h4><p>{text(candidate.job_title)}</p>
                <p className="candidate-metadata"><span>Seniority: {text(candidate.seniority)}</span><span>Office: {text(candidate.office)}</span></p>
              </div>
            </div>
            <div className="candidate-fit"><span className="candidate-mobile-label">Technical fit</span>
              <strong>{typeof candidate.score === "number" && Number.isFinite(candidate.score) ? candidate.score.toFixed(1) : "Not recorded"}</strong>
              {typeof candidate.score === "number" && Number.isFinite(candidate.score) && <span>/100 technical fit</span>}
            </div>
            <div className="candidate-capacity"><span className="candidate-mobile-label">Project-period capacity</span>
              <p>Minimum available: {recorded(candidate.availability?.minimum_percent, "%")}</p>
              <p>Average: {recorded(candidate.availability?.average_percent, "%")}</p>
            </div>
            <div className="candidate-skill-summary"><span className="candidate-mobile-label">Relevant skills</span>
              {skills.length ? <ul className="candidate-skill-tags">{skills.slice(0, 3).map(skill =>
                <li key={skill.skill_id} className={skill.meets_requirement === true ? "candidate-skill--matched" : skill.meets_requirement === false && skill.priority !== "secondary" ? "candidate-skill--gap" : ""}>
                  {skill.name}: {text(skill.actual_proficiency)}{skill.meets_requirement === false && <span> ({skill.priority === "secondary" ? "preferred skill gap" : "requirement not met"})</span>}
                </li>)}{skills.length > 3 && <li>+{skills.length - 3} in evidence</li>}</ul> : <p>No skill evidence provided.</p>}
            </div>
          </div>
          {(!!missing.length || !!scheduling.length || !!notes.length) && <div className="candidate-alerts">
            {missing.slice(0, 2).map((gap, i) => <span className="candidate-alert candidate-alert--gap" key={i}>{gap}</span>)}
            {missing.length > 2 && <span className="candidate-alert candidate-alert--gap">+{missing.length - 2} gaps in evidence</span>}
            {!!scheduling.length && <span className="candidate-alert">{scheduling.length} scheduling {scheduling.length === 1 ? "warning" : "warnings"}</span>}
            {!!notes.length && <span className="candidate-alert candidate-alert--data">{notes.length} data-quality {notes.length === 1 ? "warning" : "warnings"}</span>}
          </div>}
          <details className="candidate-evidence">
            <summary>View evidence<span className="manager-sr-only"> for {text(candidate.display_name)}</span></summary>
            <div className="candidate-evidence-grid">
              {!!candidate.refinement_evidence?.length && <section><h5>Refinement preferences</h5>
                <ul>{candidate.refinement_evidence.map(item => <li key={item}>{item}</li>)}</ul>
              </section>}
              <section><h5>Score breakdown</h5>{components.length ? <dl className="candidate-score-breakdown">{components.map(([key, value]) =>
                <div key={key}><dt>{key.replaceAll("_", " ")}</dt><dd>{recorded(value)}</dd></div>)}</dl> : <p>No score components provided.</p>}</section>
              <section><h5>Skill evidence</h5>{skills.length ? <ul>{skills.map(skill => <li key={skill.skill_id}>
                <strong>{skill.name}</strong><p>Recorded: {text(skill.actual_proficiency)}; {skill.priority === "secondary" ? "preferred" : "required"}: {text(skill.required_proficiency)}</p>
                <p>Priority: {skill.priority === "secondary" ? "Preferred" : text(skill.priority)}; experience: {recorded(skill.years_experience, " years")}; {skill.priority === "secondary" ? "preferred" : "required"} experience: {recorded(skill.minimum_years, " years")}</p>
                <span>{skill.priority === "secondary" && skill.meets_requirement != null
                  ? skill.meets_requirement ? "Meets preference" : "Preference not met"
                  : skill.meets_requirement === true ? "Meets requirement" : skill.meets_requirement === false ? "Requirement not met" : "Requirement assessment not provided"}</span>
              </li>)}</ul> : <p>No skill evidence provided.</p>}</section>
              <section><h5>Gaps and scheduling</h5>
                {!!missing.length && <><h6>Missing requirements</h6><ul>{missing.map((gap, i) => <li key={i}>{gap}</li>)}</ul></>}
                {!!scheduling.length && <><h6>Scheduling warnings</h6><ul>{scheduling.map((warning, i) => <li key={i}>{warning}</li>)}</ul></>}
                {!missing.length && !scheduling.length && <p>No requirement gaps or scheduling warnings supplied.</p>}
                <dl className="candidate-score-breakdown">
                  <div><dt>Working days evaluated</dt><dd>{recorded(candidate.availability?.working_days)}</dd></div>
                  <div><dt>Approved leave days</dt><dd>{recorded(candidate.availability?.approved_leave_days)}</dd></div>
                  <div><dt>Pending leave days</dt><dd>{recorded(candidate.availability?.pending_leave_days)}</dd></div>
                  <div><dt>Critical conflict days</dt><dd>{recorded(candidate.availability?.critical_conflict_days)}</dd></div>
                </dl>
              </section>
              <section><h5>Data quality</h5>{notes.length ? <ul>{notes.map((note, i) => <li key={i}>{note}</li>)}</ul> : <p>No data-quality warnings supplied.</p>}</section>
            </div>
          </details>
        </li>;
      })}
    </ol>
  </div>;
}
