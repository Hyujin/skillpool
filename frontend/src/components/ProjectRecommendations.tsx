import { useCallback, useId, useImperativeHandle, type Ref, useLayoutEffect, useRef, useState } from "react";
import AnalystChat from "./AnalystChat";
import CandidateComparison from "./CandidateComparison";
import InvitationDialog from "./InvitationDialog";
import EmployeeSearch from "./EmployeeSearch";
import SentInvitations from "./SentInvitations";

import { managerApi, ManagerApiError, type AnalystTurn, type Candidate, type ManagerProject, type ProposedRefinement, type RefinementResult, type RecommendationProject, type RecommendationResults as Results } from "../api/managerApi";
export type { RecommendationProject } from "../api/managerApi";

export type StaffingDestination = "directory" | "analyst" | "recommendations";

export interface StaffingActions {
  openDestination: (destination: StaffingDestination) => void;
  findCandidates: (index: number) => void;
  viewInvitations: (role: string) => void;
}

export default function ProjectRecommendations({ project, projects = [], actionsRef, outdated = false, onReloadProject }: {
  project: RecommendationProject; projects?: ManagerProject[]; actionsRef?: Ref<StaffingActions>; outdated?: boolean; onReloadProject?: () => void;
}) {
  const [invite, setInvite] = useState<{ candidate: Candidate; eligible: boolean; capacity: number | null } | null>(null);
  const [collapsed, setCollapsed] = useState(false);
  const staffingPanelId = useId();
  const [invitationRole, setInvitationRole] = useState<string | null>(null);
  const roleSelect = useRef<HTMLSelectElement>(null);
  const sentSection = useRef<HTMLDetailsElement>(null);
  const [staffingIndex, setStaffingIndex] = useState(0);
  const [allocation, setAllocation] = useState(100);
  const [loadingFor, setLoadingFor] = useState<string | null>(null);
  const [error, setError] = useState("");
  const [errorFor, setErrorFor] = useState<string | null>(null);
  const [results, setResults] = useState<Results | null>(null);
  const [scenario, setScenario] = useState<RefinementResult | null>(null);
  const [showOriginal, setShowOriginal] = useState(false);
  const [skillLabels, setSkillLabels] = useState<Record<string, string>>({});
  const [staleFor, setStaleFor] = useState<string | null>(null);
  const [factsOutdated, setFactsOutdated] = useState(false);
  const projectKey = `${project.id}:${project.version}`;
  const stale = staleFor === projectKey;
  const request = useRef<AbortController | null>(null);
  const applyRetry = useRef<{ key: string; id: string } | null>(null);
  const markStale = useCallback(() => setFactsOutdated(true), []);
  // The committed identity is updated before paint so late responses cannot
  // cross project/version, editor or option changes.
  const identity = JSON.stringify([project.id, project.version, outdated, staffingIndex, allocation]);
  const criteria = { expected_version: project.version, staffing_index: staffingIndex, required_allocation: allocation, limit: 10 };
  const active = scenario?.refined ?? results;
  const activeCriteria = scenario?.criteria ?? criteria;
  const visible = showOriginal ? results : active;
  const loading = loadingFor === identity;
  const currentIdentity = useRef(identity);
  useLayoutEffect(() => {
    currentIdentity.current = identity;
    return () => { request.current?.abort(); request.current = null; };
  }, [identity]);

  async function generate() {
    if (outdated || !project.staffing.length || allocation < 1 || allocation > 100 || !Number.isInteger(allocation)) return;
    request.current?.abort();
    const controller = new AbortController(); request.current = controller;
    const startedFor = identity;
    const current = () => request.current === controller && !controller.signal.aborted && currentIdentity.current === startedFor;
    setLoadingFor(identity); setError(""); setErrorFor(identity);
    try {
      const data = await managerApi.recommend(project.id, criteria, controller.signal);
      if (!current()) return;
      if (data.project_id !== project.id || data.project_version !== project.version) {
        setStaleFor(projectKey); throw new Error("Recommendations are outdated. Reload the latest saved project.");
      }
      setResults(data); setScenario(null); setShowOriginal(false); setStaleFor(null); setFactsOutdated(false);
    } catch (err) {
      if (current() && err instanceof ManagerApiError && err.status === 409) {
        setStaleFor(projectKey);
        setError("Project changed. Reload the latest saved project before refreshing recommendations.");
        return;
      }
      if (current()) setError(err instanceof Error ? err.message : "Unable to find employees.");
    } finally {
      if (current()) { setLoadingFor(null); request.current = null; }
    }
  }
  const changed = outdated || stale || factsOutdated || !!results && (results.project_id !== project.id || results.project_version !== project.version);
  async function apply(message: AnalystTurn, confirmed: ProposedRefinement) {
    if (!results || !active || changed || loading || request.current
        || message.criteria_fingerprint !== active.criteria_fingerprint
        || message.workforce_fingerprint !== active.workforce_fingerprint) return false;
    const controller = new AbortController(); request.current = controller;
    const retryKey = JSON.stringify([message.message_id, confirmed]);
    const id = applyRetry.current?.key === retryKey ? applyRetry.current.id : crypto.randomUUID();
    applyRetry.current = { key: retryKey, id };
    const current = () => request.current === controller && !controller.signal.aborted && currentIdentity.current === identity;
    setLoadingFor(identity); setError(""); setErrorFor(identity);
    try {
      const next = await managerApi.applyRefinement(project.id, {
        ...activeCriteria, conversation_id: message.conversation_id, proposal_id: message.message_id,
        client_request_id: id, confirmed, baseline_allocation: results.required_allocation,
        baseline_fingerprint: results.criteria_fingerprint, workforce_fingerprint: active.workforce_fingerprint,
        criteria_fingerprint: active.criteria_fingerprint,
      }, controller.signal);
      if (!current()) return false;
      if ([next.original, next.refined].some(row => row.project_id !== project.id
          || row.project_version !== project.version || row.workforce_fingerprint !== active.workforce_fingerprint)
          || next.original.criteria_fingerprint !== results.criteria_fingerprint
          || next.criteria.staffing_index !== staffingIndex) {
        markStale(); return false;
      }
      setResults(next.original);
      setScenario(confirmed.reset ? null : next);
      setSkillLabels(previous => ({ ...previous, ...message.skill_labels }));
      setShowOriginal(false);
      return true;
    } catch (failure) {
      if (current()) {
        if (failure instanceof ManagerApiError && failure.status === 409
            && failure.code !== "duplicate_turn" && failure.code !== "chat_busy") markStale();
        setError(failure instanceof Error ? failure.message : "Could not apply the refinement.");
      }
      return false;
    } finally {
      if (current()) { setLoadingFor(null); request.current = null; }
    }
  }
  const openInvite = (candidate: Candidate, eligible: boolean, capacity: number | null) =>
    setInvite({ candidate, eligible, capacity });
  function selectStaffingRole(index: number) {
    if (index === staffingIndex) return;
    setStaffingIndex(index); setResults(null); setScenario(null); setShowOriginal(false); setError(""); setLoadingFor(null);
  }
  const directory = useRef<HTMLElement>(null);
  const analyst = useRef<HTMLDivElement>(null);
  const criteriaPanel = useRef<HTMLDivElement>(null);
  useImperativeHandle(actionsRef, () => ({
    openDestination(destination) {
      setCollapsed(false);
      const target = { directory, analyst, recommendations: criteriaPanel }[destination];
      requestAnimationFrame(() => {
        target.current?.focus({ preventScroll: true });
        target.current?.scrollIntoView?.({ block: "nearest" });
      });
    },
    findCandidates(index) {
      if (loading || outdated) return;
      selectStaffingRole(index); setCollapsed(false);
      requestAnimationFrame(() => roleSelect.current?.focus());
    },
    viewInvitations(role) {
      setInvitationRole(role); setCollapsed(false);
      requestAnimationFrame(() => {
        if (sentSection.current) {
          sentSection.current.open = true;
          sentSection.current.scrollIntoView?.({ block: "nearest" });
        }
      });
    },
  }));

  return <section className="recommendation-panel" aria-label="Employee recommendations">
    <div className="workspace-section-heading"><div><p className="manager-eyebrow">STAFFING</p><h2>Suitable employees</h2></div><div className="staffing-heading-actions"><button type="button" aria-expanded={!collapsed} aria-controls={staffingPanelId} onClick={() => setCollapsed(value => !value)}>{collapsed ? "Expand staffing" : "Collapse staffing"}</button></div></div>
    <div id={staffingPanelId} className="staffing-workspace" hidden={collapsed}>
      <div className="manager-panel staffing-analyst" ref={analyst} tabIndex={-1}>
        <AnalystChat projectId={project.id} criteria={activeCriteria} results={active}
          outdated={changed} onStale={markStale} baselineAllocation={scenario?.original.required_allocation} onApply={apply} />
      </div>
      <section className="manager-panel staffing-results" aria-label="Staffing results">
        {changed && <p className="manager-state manager-state--warning" role="status">Recommendations are outdated. Save or reload the project, then refresh.</p>}
        {stale && onReloadProject && <button type="button" disabled={outdated} onClick={onReloadProject}>Reload saved project</button>}
        <EmployeeSearch project={project} projects={projects} staffingIndex={staffingIndex} allocation={allocation} focusRef={directory} />
        <div className="recommendation-criteria" ref={criteriaPanel} tabIndex={-1} aria-label="Recommendation criteria"><div className="recommendation-controls">
          <label>Staffing role<select ref={roleSelect} value={staffingIndex} disabled={loading || outdated}
            onChange={event => selectStaffingRole(Number(event.target.value))}>{project.staffing.map((need, index) => <option key={index} value={index}>{need.role} ({need.seniority})</option>)}</select></label>
          <label>Required allocation (%)<input type="number" min={1} max={100} step={1} value={allocation} disabled={outdated}
            onChange={e => { setAllocation(Number(e.target.value)); setResults(null); setScenario(null); setShowOriginal(false); setError(""); setLoadingFor(null); }} /></label>
          <button type="button" className="manager-primary" disabled={loading || outdated || stale || !project.staffing.length || !Number.isInteger(allocation) || allocation < 1 || allocation > 100}
            onClick={generate}>{loading ? "Finding employees…" : results ? "Refresh recommendations" : "Find Suitable Employees"}</button>
        </div></div>
        {!project.staffing.length && <p className="manager-state">Add and save a staffing role before finding employees.</p>}
        {loading && <p className="manager-state manager-state--loading" role="status">Checking skills and project-period availability…</p>}
        <div className="staffing-results-scroll" role="region" aria-label="Recommendation results" tabIndex={0}>
          <SentInvitations key={project.id} projectId={project.id} detailsRef={sentSection}
            roleFilter={invitationRole} onClearRole={() => setInvitationRole(null)} />
          {error && errorFor === identity && <p className="manager-error" role="alert">{error}</p>}
          {!results && !loading && !changed && !error && !!project.staffing.length && <div className="workspace-empty">
            <span className="workspace-empty-mark" aria-hidden="true">&#9678;</span><h3>Build your shortlist</h3><p>Select a role and allocation, then find employees who match this project's saved requirements.</p>
          </div>}
          {scenario && !changed && <section className="manager-state staffing-refinement" aria-label="Active refinement">
            <h3>Active refinement</h3>
            <p>Allocation: {scenario.refined.required_allocation}%. Original: {scenario.original.required_allocation}%.</p>
            {scenario.criteria.refinement && <ul>
              {scenario.criteria.refinement.required_skills.map(skill => <li key={`required-${skill.skill_id}`}>Require {skillLabels[skill.skill_id] ?? `skill ${skill.skill_id}`} · {skill.proficiency}</li>)}
              {scenario.criteria.refinement.preferred_skills.map(skill => <li key={`preferred-${skill.skill_id}`}>Prefer {skillLabels[skill.skill_id] ?? `skill ${skill.skill_id}`} · {skill.proficiency}</li>)}
              {scenario.criteria.refinement.preferred_seniority && <li>Prefer {scenario.criteria.refinement.preferred_seniority} seniority</li>}
              {scenario.criteria.refinement.fewer_conflicts && <li>Prefer fewer important-period conflicts</li>}
            </ul>}
            <p>Eligible: {scenario.original.eligible_count} → {scenario.refined.eligible_count}. Near matches: {scenario.original.near_match_count} → {scenario.refined.near_match_count}.</p>
            <button type="button" onClick={() => setShowOriginal(value => !value)}>{showOriginal ? "View refined recommendations" : "View original recommendations"}</button>{" "}
            <button type="button" disabled={loading} onClick={() => { setScenario(null); setShowOriginal(false); }}>Reset to baseline</button>
            {!!scenario.movement.length && <details><summary>Rank movement and constraint gaps</summary><ul>
              {scenario.movement.map(row => <li key={row.employee_id}>{row.display_name}: {row.original} → {row.refined}
                {!!row.added_gaps.length && <div>Added gaps: {row.added_gaps.join(", ")}</div>}
                {!!row.resolved_gaps.length && <div>Resolved gaps: {row.resolved_gaps.join(", ")}</div>}
              </li>)}
            </ul></details>}
          </section>}
          {visible && !changed && <div className="recommendation-results">
            {showOriginal && <p>Original recommendations</p>}
            <h3 className="candidate-group-heading">Eligible candidates</h3>
            {visible.candidates.length
              ? <CandidateComparison key={`${visible.generated_at}:${visible.criteria_fingerprint}:eligible`} candidates={visible.candidates} classification="eligible" onInvite={openInvite} />
              : <p className="manager-state">No eligible employees meet all constraints.</p>}
            <h3 className="candidate-group-heading">Near matches</h3>
            {visible.near_matches.length
              ? <CandidateComparison key={`${visible.generated_at}:${visible.criteria_fingerprint}:near`} candidates={visible.near_matches} classification="near" onInvite={openInvite} />
              : <p className="manager-state">No near matches.</p>}
            {!!(Object.keys(visible.effective_weights).length || visible.warnings.length) && <details>
              <summary>Recommendation details</summary>
              {!!Object.keys(visible.effective_weights).length && <p>Scoring weights: {Object.entries(visible.effective_weights).map(([key, value]) => `${key} ${(value * 100).toFixed(1)}%`).join(" · ")}</p>}
              {!!visible.warnings.length && <ul>{visible.warnings.map(warning => <li key={warning}>{warning}</li>)}</ul>}
            </details>}
          </div>}
        </div>
      </section>
    </div>
    {invite && visible && !changed && <InvitationDialog onClose={() => setInvite(null)} recommendation={{
      employee: invite.candidate, project, staffingIndex, allocation: visible.required_allocation,
      eligible: invite.eligible, capacity: invite.capacity,
      blockers: [...new Set([...(invite.candidate.missing_requirements ?? []), ...(invite.candidate.scheduling_warnings ?? [])])],
    }} />}
  </section>;
}
