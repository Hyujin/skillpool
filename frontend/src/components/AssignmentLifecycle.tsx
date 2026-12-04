import { useEffect, useRef, useState, type FormEvent } from "react";
import { assignmentJson, assignmentRequest, terms } from "../api/assignmentLifecycleApi";

interface Assignment {
  id: number; employee_name: string; role: string; start_date: string | null; end_date: string | null;
  allocation_percent: number | null; status: string; lifecycle_version: number; project_version: number;
  completed_at: string | null; cancelled_at: string | null; effective_end_date: string | null;
  employment_review_required?: boolean;
  cancellation_reason: string | null; pending_change_id: number | null; stale_change: boolean;
  proposed_start_date: string | null; proposed_end_date: string | null; proposed_allocation: number | null;
}
type Action = "Edit" | "Complete" | "Cancel";

export default function AssignmentLifecycle({ projectId, refreshKey, onChanged }: {
  projectId: number; refreshKey: number; onChanged: () => void;
}) {
  const [open, setOpen] = useState(false);
  const [assignments, setAssignments] = useState<Assignment[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [target, setTarget] = useState<{ item: Assignment; action: Action } | null>(null);
  const [start, setStart] = useState("");
  const [end, setEnd] = useState("");
  const [allocation, setAllocation] = useState("");
  const [reason, setReason] = useState("");
  const [pending, setPending] = useState(false);
  const sending = useRef(false);

  useEffect(() => {
    if (!open) return;
    const controller = new AbortController();
    assignmentRequest<Assignment[]>(`/manager/projects/${projectId}/assignments`, { signal: controller.signal })
      .then(data => { if (!controller.signal.aborted) setAssignments(data); })
      .catch(failure => { if (!controller.signal.aborted) setError(failure.message); })
      .finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [open, projectId, refreshKey]);

  function choose(item: Assignment, action: Action) {
    setTarget({ item, action }); setStart(item.start_date ?? ""); setEnd(item.end_date ?? "");
    setAllocation(String(item.allocation_percent ?? "")); setReason(""); setError(""); setNotice("");
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (!target || sending.current) return;
    sending.current = true;
    setPending(true); setError("");
    const { item, action } = target;
    try {
      const base = `/manager/assignments/${item.id}`;
      const version = { assignment_version: item.lifecycle_version };
      if (action === "Edit") {
        await assignmentRequest(base + "/changes", assignmentJson({ ...version, project_version: item.project_version,
          start_date: start, end_date: end, allocation: Number(allocation) }));
        setNotice("Change requested. Current terms stay in effect until the employee accepts.");
      } else {
        await assignmentRequest(base + "/finalize", assignmentJson({
          ...version, action: action === "Complete" ? "COMPLETED" : "CANCELLED",
          ...(action === "Cancel" ? { reason } : {}),
        }));
        setNotice(action === "Complete" ? "Assignment completed." : "Assignment cancelled.");
      }
      setTarget(null); setLoading(true); onChanged();
    } catch (failure) { setError(failure instanceof Error ? failure.message : "Assignment request failed."); }
    finally { sending.current = false; setPending(false); }
  }

  return <details className="sent-invitations" onToggle={event => {
    if (event.currentTarget.open) { setLoading(true); setError(""); }
    setOpen(event.currentTarget.open);
  }}>
    <summary>Confirmed Assignments</summary>
    <button type="button" disabled={loading || pending} onClick={() => {
      setError(""); setLoading(true); onChanged();
    }}>Refresh assignments</button>
    {loading && <p role="status">Loading assignments...</p>}
    {error && <p role="alert">{error}</p>}
    {notice && <p role="status">{notice}</p>}
    {open && !loading && !error && !assignments.length && <p>No confirmed assignments for this project.</p>}
    <ul className="sent-invitation-list">{assignments.map(item => <li key={item.id}>
      <strong>{item.employee_name}</strong>
      <p>{item.role} · {terms(item.start_date, item.end_date, item.allocation_percent)} · {item.status}</p>
      {item.employment_review_required && <p>Review assignment dates after an employment correction.</p>}
      {item.pending_change_id && <p>{item.stale_change ? "Outdated change request" : "Awaiting employee consent"} · {
        terms(item.proposed_start_date, item.proposed_end_date, item.proposed_allocation)}</p>}
      {(item.completed_at || item.cancelled_at) && <p>{item.effective_end_date
        ? `Last effective day: ${item.effective_end_date}` : "Ended before work started."}
        {item.cancellation_reason && ` · ${item.cancellation_reason}`}</p>}
      {item.status === "ACTIVE" && <div className="invitation-overview-controls">
        {(["Edit", "Complete", "Cancel"] as const).map(action => <button type="button" key={action}
          aria-label={`${action} assignment for ${item.employee_name}`}
          disabled={loading || pending || (action === "Edit" && Boolean(item.pending_change_id) && !item.stale_change)}
          onClick={() => choose(item, action)}>{action}</button>)}
      </div>}
      {target?.item.id === item.id && <form className="invitation-form" onSubmit={submit}>
        <h3>{target.action === "Edit" ? "Propose assignment changes" : `${target.action} assignment`}</h3>
        <fieldset className="invitation-form" disabled={pending}>
          {target.action === "Edit" ? <>
            <p>Changes take effect when the employee accepts. Dates already worked stay in the assignment history.</p>
            <label>Start date<input required type="date" value={start} onChange={e => setStart(e.target.value)} /></label>
            <label>End date<input required type="date" value={end} min={start} onChange={e => setEnd(e.target.value)} /></label>
            <label>Allocation (%)<input required type="number" min={1} max={100} step={1}
              value={allocation} onChange={e => setAllocation(e.target.value)} /></label>
          </> : <p>This ends the assignment and releases capacity starting today (Manila time).</p>}
          {target.action === "Cancel" && <label>Reason (optional)<textarea maxLength={1000} value={reason}
            onChange={e => setReason(e.target.value)} /></label>}
        </fieldset>
        <div className="invitation-overview-controls">
          <button type="button" disabled={pending} onClick={() => setTarget(null)}>Back</button>
          <button type="submit" disabled={pending}>{target.action === "Edit" ? "Request consent" : `Confirm ${target.action.toLowerCase()}`}</button>
        </div>
      </form>}
    </li>)}</ul>
  </details>;
}
