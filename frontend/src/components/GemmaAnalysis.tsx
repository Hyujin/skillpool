import { useLayoutEffect, useRef, useState } from "react";

import { managerApi, ManagerApiError, type AnalystCriteria, type AnalysisResponse, type AnalysisPoint as Point } from "../api/managerApi";
export type { AnalystCriteria } from "../api/managerApi";
export default function GemmaAnalysis({ projectId, criteria, workforceFingerprint, criteriaFingerprint,
  generatedAt, candidates, outdated, onStale }: {
  projectId: number; criteria: AnalystCriteria; workforceFingerprint: string; criteriaFingerprint: string;
  generatedAt: string; candidates: { employee_id: number; display_name: string }[];
  outdated: boolean; onStale: () => void;
}) {
  const [response, setResponse] = useState<{ identity: string; data: AnalysisResponse } | null>(null);
  const [error, setError] = useState<{ identity: string; text: string } | null>(null);
  const [loadingFor, setLoadingFor] = useState<string | null>(null);
  const pending = useRef<AbortController | null>(null);
  const identity = JSON.stringify([projectId, criteria, workforceFingerprint, criteriaFingerprint, generatedAt, outdated]);
  const currentIdentity = useRef(identity);
  useLayoutEffect(() => {
    currentIdentity.current = identity;
    return () => { pending.current?.abort(); pending.current = null; };
  }, [identity]);
  const loading = loadingFor === identity;
  const attemptedFor = response?.identity ?? error?.identity ?? loadingFor;
  const changed = attemptedFor !== null && (outdated || attemptedFor !== identity);
  const data = response?.identity === identity && !outdated ? response.data : null;
  const usable = !!workforceFingerprint && !!criteriaFingerprint;
  async function analyze() {
    if (outdated || loading || !usable) return;
    pending.current?.abort();
    const controller = new AbortController(); pending.current = controller;
    const startedFor = identity;
    const current = () => pending.current === controller && !controller.signal.aborted && currentIdentity.current === startedFor;
    setLoadingFor(identity); setError(null); setResponse(null);
    try {
      const body = await managerApi.analyze(projectId, { ...criteria, workforce_fingerprint: workforceFingerprint,
        criteria_fingerprint: criteriaFingerprint }, controller.signal);
      if (!current()) return;
      if (body.project_id !== projectId || body.project_version !== criteria.expected_version
          || body.workforce_fingerprint !== workforceFingerprint || body.criteria_fingerprint !== criteriaFingerprint) {
        onStale(); return;
      }
      setResponse({ identity, data: body });
    } catch (err) {
      if (current() && err instanceof ManagerApiError && err.status === 409) { onStale(); return; }
      if (current()) setError({ identity, text: err instanceof ManagerApiError && (err.kind === "service_unavailable" || err.kind === "project_unavailable")
        ? `AI analysis unavailable. ${err.message}` : "AI analysis unavailable." });
    } finally {
      if (current()) { setLoadingFor(null); pending.current = null; }
    }
  }
  function points(items: Point[]) {
    return <ul>{items.map((item, index) => <li key={index}>{item.text} <small>Evidence: {item.evidence_refs.join(", ")}</small></li>)}</ul>;
  }
  return <section className="gemma-analysis" aria-label="Gemma AI Analyst">
    <div className="workspace-section-heading"><div><p className="manager-eyebrow">AI ANALYST</p><h2>Local Gemma AI Analyst</h2></div><span className="workspace-badge">Local &middot; gemma3:4b</span></div>
    <p>Optional analysis selects emphasis from recorded evidence. Deterministic eligibility, scores, capacity and ranking remain unchanged.</p>
    {changed && <p className="manager-state manager-state--warning" role="status">AI analysis is outdated. Refresh recommendations before analyzing again.</p>}
    <button type="button" disabled={outdated || loading || !usable} onClick={analyze}>{loading ? "Analyzing locally…" : "Analyze with Gemma"}</button>
    {loading && <><p className="manager-state manager-state--loading" role="status">Gemma is analyzing a pseudonymous shortlist locally…</p><button type="button" onClick={() => {
      pending.current?.abort(); pending.current = null; setLoadingFor(null);
    }}>Cancel AI analysis</button></>}
    {error?.identity === identity && <p className="manager-error" role="alert">{error.text}</p>}
    {data?.status === "unavailable" && <p className="manager-state" role="status">AI analysis unavailable.</p>}
    {data?.status === "available" && data.analysis && <div>
      <p>gemma3:4b · {(data.latency_ms / 1000).toFixed(1)} seconds · Evidence-validated</p>
      <h4>Overall staffing assessment</h4>{points([data.analysis.overall_assessment])}
      {data.analysis.candidate_insights.map(item => <article key={item.candidate_id}>
        <h4>{candidates.find(candidate => candidate.employee_id === item.employee_id)?.display_name ?? item.candidate_id}</h4>
        <p>Strengths</p>{points(item.strengths)}<p>Cautions</p>{points(item.cautions)}
      </article>)}
      <h4>Staffing gaps</h4>{points(data.analysis.staffing_gaps)}
      <h4>Clarification questions</h4>{points(data.analysis.clarification_questions)}
    </div>}
  </section>;
}
