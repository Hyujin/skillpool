import { useEffect, useRef, useState } from "react";
import { assignmentJson, assignmentRequest, terms } from "../api/assignmentLifecycleApi";

interface Change {
  id: number; project_name: string; role: string; stale: boolean;
  original_start_date: string | null; original_end_date: string | null; original_allocation: number | null;
  proposed_start_date: string; proposed_end_date: string; proposed_allocation: number;
}

export default function EmployeeAssignmentChanges({ onChanged }: { onChanged: () => void }) {
  const [open, setOpen] = useState(false);
  const [changes, setChanges] = useState<Change[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [pending, setPending] = useState(false);
  const guard = useRef(false);

  useEffect(() => {
    if (!open) return;
    const controller = new AbortController();
    assignmentRequest<Change[]>("/projects/me/assignment-changes", { signal: controller.signal })
      .then(data => { if (!controller.signal.aborted) setChanges(data); })
      .catch(failure => { if (!controller.signal.aborted) setError(failure.message); })
      .finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [open]);

  async function respond(id: number, decision: "ACCEPTED" | "DECLINED") {
    if (guard.current) return;
    guard.current = true; setPending(true); setError(""); setNotice("");
    try {
      await assignmentRequest(`/projects/me/assignment-changes/${id}/response`, assignmentJson({ decision }));
      setChanges(items => items.filter(item => item.id !== id));
      onChanged();
      setNotice(decision === "ACCEPTED" ? "Assignment terms updated." : "Change declined. Your assignment keeps its current terms.");
    } catch (failure) { setError(failure instanceof Error ? failure.message : "Unable to record the response."); }
    finally { guard.current = false; setPending(false); }
  }

  return <details className="employee-assignment-changes" onToggle={event => {
    if (event.currentTarget.open) { setLoading(true); setError(""); }
    setOpen(event.currentTarget.open);
  }}>
    <summary>Assignment change requests</summary>
    {loading && <p role="status">Loading change requests...</p>}
    {error && <p role="alert">{error}</p>}
    {notice && <p role="status">{notice}</p>}
    {open && !loading && !error && !changes.length && <p>No pending assignment changes.</p>}
    <ul>{changes.map(change => <li key={change.id}>
      <h2>{change.project_name} · {change.role}</h2>
      <p>Current terms: {terms(change.original_start_date, change.original_end_date, change.original_allocation)}</p>
      <p>Proposed terms: {terms(change.proposed_start_date, change.proposed_end_date, change.proposed_allocation)}</p>
      {change.stale && <p>These terms are outdated. The manager must propose current terms.</p>}
      <div className="employee-invitation-actions">
        <button type="button" disabled={pending || loading || change.stale} onClick={() => void respond(change.id, "ACCEPTED")}>Accept changes</button>
        <button type="button" disabled={pending || loading} onClick={() => void respond(change.id, "DECLINED")}>Decline changes</button>
      </div>
    </li>)}</ul>
  </details>;
}
