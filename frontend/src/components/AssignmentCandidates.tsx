import { useEffect, useRef, useState } from "react";
import { authFetch } from "../api/authFetch";
import "./InvitationDialog.css";

interface Candidate {
  id: number; employee_name: string; role_name: string | null;
  allocation_percent: number | null; assignment_id: number | null; assignment_status?: string | null;
}
interface Dates { project_version: number; start_date: string; end_date: string }
interface Preview extends Dates {
  employee_name: string; project_name: string; role_name: string; allocation_percent: number;
  minimum_percent: number | null; warnings: string[]; blockers: string[];
  proposal: (Dates & { proposal_id: string; accepted_at: string | null }) | null;
  assignment_id?: number;
}

async function request<T>(path: string, options?: RequestInit): Promise<T> {
  const response = await authFetch(path, options);
  const body = response.status === 204 ? null : await response.json().catch(() => null);
  if (!response.ok) throw new Error(typeof body?.detail === "string" ? body.detail : "Assignment information is unavailable.");
  return body as T;
}

const json = (method: string, body?: unknown, signal?: AbortSignal): RequestInit => ({
  method, signal, ...(body ? { headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) } : {}),
});

function Confirmation({ item, onClose, onAssigned }: { item: Candidate; onClose: () => void; onAssigned: (id: number) => void }) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [preview, setPreview] = useState<Preview | null>(null);
  const [dates, setDates] = useState<Dates | null>(null);
  const [busy, setBusy] = useState(true);
  const busyRequest = useRef(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const base = `/manager/invitations/${item.id}`;

  useEffect(() => {
    const controller = new AbortController();
    const element = dialog.current;
    const trigger = document.activeElement;
    if (element && !element.open) {
      if (typeof element.showModal === "function") element.showModal();
      else element.open = true;
    }
    request<Preview>(`${base}/assignment-preview`, json("POST", undefined, controller.signal)).then(data => {
      if (controller.signal.aborted) return;
      setPreview(data);
      if (!data.assignment_id) setDates({
        project_version: data.project_version, start_date: data.start_date, end_date: data.end_date,
      });
    }).catch(failure => { if (!controller.signal.aborted) setError(failure.message); })
      .finally(() => { if (!controller.signal.aborted) setBusy(false); });
    return () => {
      controller.abort();
      if (element?.open && typeof element.close === "function") element.close();
      if (trigger instanceof HTMLElement && trigger.isConnected) trigger.focus();
    };
  }, [base]);

  const checked = dates && preview && dates.start_date === preview.start_date && dates.end_date === preview.end_date;
  const consent = checked && preview.proposal && preview.proposal.start_date === dates.start_date &&
    preview.proposal.end_date === dates.end_date ? preview.proposal : null;

  async function act(action: "preview" | "propose" | "confirm") {
    if (busy || busyRequest.current || !dates?.start_date || !dates.end_date) return;
    busyRequest.current = true;
    setBusy(true); setError(""); setNotice("");
    try {
      if (action === "confirm" && consent?.accepted_at) {
        const result = await request<{ assignment_id: number }>(`${base}/assignment`, json("POST", { proposal_id: consent.proposal_id }));
        onAssigned(result.assignment_id);
        return;
      }
      if (action === "propose") {
        await request(`${base}/assignment-proposal`, json("PUT", dates));
        setNotice("Proposed dates sent to the employee’s invitation inbox.");
      }
      const data = await request<Preview>(`${base}/assignment-preview`, json("POST", dates));
      if (data.assignment_id) onAssigned(data.assignment_id);
      else setPreview(data);
    } catch (failure) { setError(failure instanceof Error ? failure.message : "Assignment request failed."); }
    finally { busyRequest.current = false; setBusy(false); }
  }

  return <dialog ref={dialog} className="invitation-dialog" aria-label="Confirm Assignment"
    onCancel={event => { event.preventDefault(); if (!busyRequest.current) onClose(); }}>
    <h2>Confirm Assignment</h2>
    <p><strong>{item.employee_name}</strong></p>
    {busy && <p role="status">Checking assignment information…</p>}
    {error && <p role="alert">{error}</p>}
    {notice && <p role="status">{notice}</p>}
    {preview?.assignment_id ? <p>This invitation has already been assigned.</p> : preview && dates && <>
      <p>{preview.project_name} · Accepted terms: {preview.role_name}, {preview.allocation_percent}% allocation</p>
      <p>Assignment dates are proposed separately and require employee consent.</p>
      <div className="invitation-form">
        <label>Proposed start date<input type="date" disabled={busy} value={dates.start_date}
          onChange={event => setDates({ ...dates, start_date: event.target.value })} /></label>
        <label>Proposed end date<input type="date" disabled={busy} value={dates.end_date}
          onChange={event => setDates({ ...dates, end_date: event.target.value })} /></label>
      </div>
      {checked && <>
        <p>{preview.minimum_percent === null ? "Capacity unavailable" : `Minimum available capacity: ${preview.minimum_percent}%`}</p>
        {!!(preview.blockers.length || preview.warnings.length) && <ul>
          {[...preview.blockers, ...preview.warnings].map(message => <li key={message}>{message}</li>)}
        </ul>}
        {consent && <p>{consent.accepted_at ? "Employee confirmed these dates." : "Awaiting employee confirmation of these dates."}</p>}
      </>}
      <div className="invitation-actions">
        <button type="button" disabled={busy || !dates.start_date || !dates.end_date} onClick={() => void act("preview")}>Check availability</button>
        <button type="button" disabled={busy || !checked || !!preview.blockers.length || !!consent}
          onClick={() => void act("propose")}>Request date consent</button>
        <button type="button" className="manager-primary" disabled={busy || !consent?.accepted_at || !!preview.blockers.length}
          onClick={() => void act("confirm")}>Confirm assignment</button>
      </div>
    </>}
    <button type="button" disabled={busy} onClick={onClose}>Close</button>
  </dialog>;
}

export default function AssignmentCandidates({ projectId, onConfirmed }: { projectId: number; onConfirmed: () => void }) {
  const [open, setOpen] = useState(false);
  const [rows, setRows] = useState<Candidate[]>([]);
  const [state, setState] = useState<"loading" | "ready" | "error">("loading");
  const [selected, setSelected] = useState<Candidate | null>(null);
  const [notice, setNotice] = useState("");
  const [retry, setRetry] = useState(0);
  useEffect(() => {
    if (!open) return;
    const controller = new AbortController();
    request<Candidate[]>(`/manager/projects/${projectId}/assignment-candidates`, { signal: controller.signal }).then(data => {
      if (!controller.signal.aborted) { setRows(data); setState("ready"); }
    }).catch(() => { if (!controller.signal.aborted) setState("error"); });
    return () => controller.abort();
  }, [open, projectId, retry]);
  return <details className="sent-invitations" onToggle={event => {
    if (event.currentTarget.open) setState("loading");
    setOpen(event.currentTarget.open);
  }}>
    <summary>Accepted invitations</summary>
    {state === "loading" && <p role="status">Loading accepted invitations…</p>}
    {state === "error" && <p role="alert">Unable to load accepted invitations. <button type="button" onClick={() => {
      setState("loading"); setRetry(value => value + 1);
    }}>Retry</button></p>}
    {state === "ready" && !rows.length && <p>No accepted invitations for this project.</p>}
    {notice && <p role="status">{notice}</p>}
    <ul className="sent-invitation-list">{rows.map(item => <li key={item.id}>
      <strong>{item.employee_name}</strong><p>{item.role_name} · {item.allocation_percent ?? "Unknown"}% allocation</p>
      {item.assignment_id ? <span>{item.assignment_status === "COMPLETED" ? "Completed" :
        ["CANCELLED", "CANCELED"].includes(item.assignment_status ?? "") ? "Cancelled" : "Assigned"}</span> :
        <button type="button" onClick={() => setSelected(item)} aria-label={`Confirm Assignment for ${item.employee_name}`}>Confirm Assignment</button>}
    </li>)}</ul>
    {selected && <Confirmation item={selected} onClose={() => setSelected(null)} onAssigned={id => {
      setRows(current => current.map(row => row.id === selected.id ? { ...row, assignment_id: id } : row));
      setNotice(`Assignment confirmed for ${selected.employee_name}.`); setSelected(null); onConfirmed();
    }} />}
  </details>;
}
