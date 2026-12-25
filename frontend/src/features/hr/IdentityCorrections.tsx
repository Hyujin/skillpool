import { Status } from "../../components/Status";
import { ActionDialog, DialogActions, DialogTrigger } from "../../components/ActionDialog";
﻿import { useEffect, useState, type FormEvent } from "react";
import { authFetch } from "../../api/authFetch";
import { OfficialNameFields } from "./OfficialIdentity";
import ClassificationHistory, { type ClassificationPeriod } from "./ClassificationHistory";
import { nameFields, readLegalIdentity, type LegalIdentity } from "./officialName";
import { employmentStatuses, lastEmployedDay } from "./employmentPresentation";

const selfPath = "/employees/me/official-record";
const queuePath = "/hr/identity-corrections";
type Correction = {
  id: number; revision_id: number | null; proposed: LegalIdentity;
  state: "pending" | "approved" | "rejected"; stale: boolean; submitted_at: string; decided_at: string | null;
};
type Review = Correction & {
  display_name: string; current: LegalIdentity | null; current_revision_id: number | null;
  personnel_version: number; decided_by: number | null;
};
type OfficialRecord = {
  classification_periods?: ClassificationPeriod[];
  legal_identity: LegalIdentity | null; revision_id: number | null; verification_status: string;
  employee_number: string | null; personnel_reference: string;
  employment_status: keyof typeof employmentStatuses; starts_on: string | null; ends_before: string | null;
  department_name: string | null; unit_name: string | null; job_title: string | null;
  placement_effective_on: string | null; as_of: string;
};
type SelfPage = { record: OfficialRecord | null; requests: Correction[]; next_cursor: number | null };
type ReviewPage = { records: Review[]; next_cursor: number | null };

class CorrectionError extends Error {
  readonly status: number;
  constructor(message: string, status: number) {
    super(message);
    this.status = status;
  }
}

async function request<T>(path: string, options?: RequestInit): Promise<T> {
  const response = await authFetch(path, options);
  const body = await response.json().catch(() => null);
  if (!response.ok) throw new CorrectionError(
    typeof body?.detail === "string" ? body.detail : "Check the fields and try again.", response.status,
  );
  return body;
}

function usePage<T>(path: string) {
  const [revision, setRevision] = useState(0);
  const key = path + ":" + revision;
  const [result, setResult] = useState<{ key: string; data?: T; error?: string }>();
  useEffect(() => {
    const controller = new AbortController();
    request<T>(path, { signal: controller.signal }).then(
      data => { if (!controller.signal.aborted) setResult({ key, data }); },
      error => { if (!controller.signal.aborted) setResult({ key, error: error.message }); },
    );
    return () => controller.abort();
  }, [path, key]);
  return { ...(result?.key === key ? result : undefined), reload: () => setRevision(value => value + 1) };
}

function post(path: string, body: object) {
  return request<Correction>(path, {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
  });
}

function RequestStatus({ item }: { item: Correction }) {
  return <p><Status state={item.state}>{item.state === "pending" ? "Pending" : item.state === "approved" ? "Approved" : "Rejected"}
    {" · Submitted "}{new Date(item.submitted_at).toLocaleString()}</Status>
    {item.decided_at && <>{ " · Decided " }{new Date(item.decided_at).toLocaleString()}</>}
    {item.stale && <> · Official identity changed. This request cannot be approved.</>}
  </p>;
}

function Names({ identity }: { identity: LegalIdentity | null }) {
  return identity ? <dl className="hr-summary">{nameFields.map(([field, label]) =>
    <div key={field}><dt>{label}</dt><dd>{identity[field] || "Not recorded"}</dd></div>)}</dl> : <p>No legal name recorded.</p>;
}

export function EmployeeOfficialRecord() {
  const [cursor, setCursor] = useState<number>();
  const page = usePage<SelfPage>(selfPath + (cursor ? "?before=" + cursor : ""));
  const [editing, setEditing] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const current = page.data?.record;
  const pending = page.data?.requests.some(item => item.state === "pending");

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!current || busy) return;
    const proposed = readLegalIdentity(new FormData(event.currentTarget));
    if (!proposed?.full_legal_name) return;
    setBusy(true);
    setError("");
    try {
      await post(selfPath + "/corrections", { revision_id: current.revision_id, proposed });
      setEditing(false);
      setCursor(undefined);
      setNotice("Correction request submitted for HR review.");
      page.reload();
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : "The correction could not be submitted.");
      if (failure instanceof CorrectionError && [403, 404, 409].includes(failure.status)) {
        setEditing(false);
        setCursor(undefined);
        page.reload();
      }
    } finally {
      setBusy(false);
    }
  }

  return <section className="dashboard-panel hr-foundation" aria-label="Official HR record">
    <p>HR maintains this official record. Your editable profile is separate.</p>
    {error && <p role="alert">{error}</p>}
    {notice && <p role="status">{notice}</p>}
    {page.error && <p role="alert">{page.error} <button type="button" onClick={page.reload}>Retry</button></p>}
    {!page.data && !page.error && <p role="status">Loading official record...</p>}
    {page.data && !current && <p>No official HR record is linked to your account. You can still use your Employee profile.</p>}
    {current && <>
      <h2>Official identity</h2>
      <Names identity={current.legal_identity} />
      <dl className="hr-summary">
        <dt>Personnel reference</dt><dd>{current.personnel_reference}</dd>
        <dt>Employee number</dt><dd>{current.employee_number || "Not issued"}</dd>
        <dt>Identity verification</dt><dd><Status state={current.verification_status}>{current.verification_status}</Status></dd>
        <dt>Employment</dt><dd><Status state={current.employment_status}>{employmentStatuses[current.employment_status]}</Status> · As of {current.as_of}</dd>
        {current.starts_on && <><dt>Employment start</dt><dd>{current.starts_on}</dd></>}
        {current.ends_before && <><dt>Last employed day</dt><dd>{lastEmployedDay(current.ends_before)}</dd></>}
        {current.department_name && <><dt>Current placement</dt><dd>
          {[current.department_name,current.unit_name,current.job_title].filter(Boolean).join(" · ")}
          {current.placement_effective_on && " · Effective " + current.placement_effective_on}
        </dd></>}
      </dl>
      {current.classification_periods &&
        <ClassificationHistory periods={current.classification_periods} today={current.as_of} />}
      {!cursor && !pending && <button type="button" onClick={() => {
        setError(""); setNotice(""); setEditing(true);
      }}>Request a legal-name correction</button>}
      {!cursor && !pending && editing && <ActionDialog title="Request a legal-name correction" busy={busy}
        context={current.legal_identity?.full_legal_name} onClose={() => { setError(""); setEditing(false); }}>
        <form key={current.revision_id ?? "initial"} className="hr-fields" onSubmit={submit}>
        <p>Submitting a request leaves your official record unchanged until HR approves it.</p>
        <OfficialNameFields current={current.legal_identity} required />
        {error && <p role="alert">{error}</p>}
        <DialogActions busy={busy}><button disabled={busy}>Submit correction request</button></DialogActions>
      </form></ActionDialog>}
      <h2>Correction request history</h2>
      {page.data?.requests.length ? <ul className="hr-records">{page.data.requests.map(item => <li key={item.id}>
        <div><strong>{item.proposed.full_legal_name}</strong><RequestStatus item={item} /></div>
      </li>)}</ul> : <p>No correction requests.</p>}
      {cursor && <button type="button" disabled={busy} onClick={() => setCursor(undefined)}>Latest requests</button>}
      {page.data?.next_cursor && <button type="button" disabled={busy} onClick={() => {
        setEditing(false); setCursor(page.data?.next_cursor ?? undefined);
      }}>Older requests</button>}
    </>}
  </section>;
}

export function HRCorrectionQueue() {
  const [pendingOnly, setPendingOnly] = useState(true);
  const [cursor, setCursor] = useState<number>();
  const page = usePage<ReviewPage>(queuePath + "?" + new URLSearchParams({
    pending_only: String(pendingOnly), ...(cursor ? { before: String(cursor) } : {}),
  }));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  async function decide(item: Review, decision: "approved" | "rejected") {
    if (busy || !window.confirm(decision === "approved" ? "Approve this change to the official legal name?"
      : "Reject this correction request?")) return;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await post(queuePath + "/" + item.id + "/decision", { decision, personnel_version: item.personnel_version });
      setNotice(decision === "approved" ? "Correction approved and official identity updated." : "Correction request rejected.");
      page.reload();
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : "The decision could not be recorded.");
      if (failure instanceof CorrectionError && [403, 404, 409].includes(failure.status)) page.reload();
    } finally {
      setBusy(false);
    }
  }

  return <section className="hr-panel">
    <h2>Official identity corrections</h2>
    <label>Request view<select disabled={busy} value={pendingOnly ? "pending" : "all"} onChange={event => {
      setPendingOnly(event.target.value === "pending"); setCursor(undefined); setError(""); setNotice("");
    }}><option value="pending">Pending review</option><option value="all">All requests and decisions</option></select></label>
    {error && <p role="alert">{error}</p>}
    {notice && <p role="status">{notice}</p>}
    {page.error && <p role="alert">{page.error} <button type="button" onClick={page.reload}>Retry</button></p>}
    {!page.data && !page.error && <p role="status">Loading requests...</p>}
    {page.data?.records.length === 0 && <p>No correction requests in your scope.</p>}
    <ul className="hr-records">{page.data?.records.map(item => <li key={item.id}>
      <Status state={item.state}>{item.state}{item.stale && item.state === "pending" && " · Identity changed"}</Status>
      <DialogTrigger onClose={() => setError("")} title="Review identity correction" trigger={`${item.display_name} · Request #${item.id}`}
        context={item.display_name} busy={busy} description="Approval immediately updates the legal name and requires renewed verification.">
        {error && <p role="alert">{error}</p>}
        <RequestStatus item={item} />
        <p>Requested against revision {item.revision_id ?? "not recorded"}. Current revision {item.current_revision_id ?? "not recorded"}.</p>
        <h3>Current official name</h3><Names identity={item.current} />
        <h3>Proposed official name</h3><Names identity={item.proposed} />
        {item.decided_by != null && <p>Decision recorded by HR reviewer #{item.decided_by}</p>}
        <DialogActions busy={busy}>{item.state === "pending" && <>
          <button type="button" disabled={busy || item.stale} onClick={() => void decide(item, "approved")}>Approve correction</button>
          <button data-destructive="" type="button" disabled={busy} onClick={() => void decide(item, "rejected")}>Reject correction</button>
        </>}
      </DialogActions></DialogTrigger>
    </li>)}</ul>
    {cursor && <button type="button" disabled={busy} onClick={() => setCursor(undefined)}>Latest requests</button>}
    {page.data?.next_cursor && <button type="button" disabled={busy}
      onClick={() => setCursor(page.data?.next_cursor ?? undefined)}>Older requests</button>}
  </section>;
}
