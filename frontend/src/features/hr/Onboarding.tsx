import { businessDate, businessLabel, employmentStatuses } from "./employmentPresentation";
import { Status } from "../../components/Status";
import { ActionDialog, DialogActions, DialogTrigger } from "../../components/ActionDialog";
import { useEffect, useState } from "react";
import type { FormEvent } from "react";
import { authFetch } from "../../api/authFetch";

type Handoff = {
  id: number; version: number; state: string; reason?: string | null; submitted_at: string; verification_id: number;
};
type Verification = { id: number; work_email: string };
export type Onboarding = {
  version: number; prospect_name: string | null; verified: boolean; verification: Verification | null;
  handoff: Handoff | null; account_status: string;
  legal_verification_required?: boolean; commencement_on?: string | null;
  access_code?: string | null; scheduled_access_code?: string | null;
};
type Review = Handoff & {
  prospect_name: string; work_email: string; department: string; intake_reference: string;
  verification_current: boolean; match?: "none" | "eligible" | "conflict"; candidate_id?: number;
  match_issue?: "ambiguous" | "already_linked" | "identity_mismatch" | "ineligible_account" | "stale_verification" | null;
};
type Page<T> = { records: T[]; next_cursor: number | null };

const administration = "/administration/account-handoffs";
const reasons = {
  identity_mismatch: "Identity mismatch",
  account_conflict: "Account conflict",
  incomplete_details: "Incomplete details",
  other_policy: "Other policy reason",
};
export const accountLabels: Record<string, string> = {
  no_account: "No account linked", pending_activation: "Pending activation",
  active: "Active account", inactive: "Inactive account",
};

async function request<T>(path: string, options?: RequestInit): Promise<T> {
  const response = await authFetch(path, options);
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    throw new Error(typeof body?.detail === "string" ? body.detail : "Check the submitted fields and try again.");
  }
  return response.json();
}

function mutation<T>(path: string, body: object, method = "POST") {
  return request<T>(path, { method, body: JSON.stringify(body), headers: { "Content-Type": "application/json" } });
}

function useData<T>(path: string | null) {
  const [state, setState] = useState<{ path: string; value?: T; error?: string }>();
  const [revision, setRevision] = useState(0);
  useEffect(() => {
    if (!path) return;
    const controller = new AbortController();
    request<T>(path, { signal: controller.signal }).then(
      value => { if (!controller.signal.aborted) setState({ path, value }); },
      error => { if (!controller.signal.aborted) setState({ path, error: String(error.message) }); },
    );
    return () => controller.abort();
  }, [path, revision]);
  return { ...(state?.path === path ? state : undefined), reload: () => {
    setState(undefined);
    setRevision(value => value + 1);
  } };
}

function useAction() {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function run(action: () => Promise<void>) {
    if (busy) return;
    setBusy(true);
    setError("");
    try { await action(); }
    catch (failure) { setError(failure instanceof Error ? failure.message : "Unable to save changes."); }
    finally { setBusy(false); }
  }
  return { busy, error, run, clearError: () => setError("") };
}

function LoadState({ error, retry }: { error?: string; retry: () => void }) {
  return error ? <p role="alert">{error} <button type="button" onClick={retry}>Retry</button></p>
    : <p role="status">Loading…</p>;
}

function label(reason?: string | null) {
  return reason && reason in reasons ? reasons[reason as keyof typeof reasons] : "";
}

export function ApplicationAccess({ data }: { data: Onboarding }) {
  if (data.account_status === "no_account") return <Status tone="attention">Account linkage required</Status>;
  if (data.account_status === "pending_activation") return <Status tone="attention">Activation required</Status>;
  if (data.access_code === "ELIGIBLE") return <Status state={data.access_code}>Eligible</Status>;
  if (data.scheduled_access_code === "ELIGIBLE" && data.commencement_on) {
    return <Status tone="info">Scheduled for {data.commencement_on}</Status>;
  }
  const labels: Record<string, string> = {
    REACTIVATION_REQUIRED: "Administrator reactivation required",
    ACCOUNT_INACTIVE: "Account disabled",
    EMPLOYMENT_INELIGIBLE: "Employment ineligible",
    ACCOUNT_CLASSIFICATION_REQUIRED: "Account classification review required",
  };
  return <Status state={data.access_code}>{labels[data.access_code ?? ""] ?? "Check employment access"}</Status>;
}

export function PersonnelOnboarding({ id, version, employmentStatus, officialStatus, onIdentityChanged }: {
  id: string; version: number; employmentStatus?: keyof typeof employmentStatuses; officialStatus?: string; onIdentityChanged: () => void;
}) {
  const path = `/hr/personnel/${encodeURIComponent(id)}/onboarding`;
  const status = useData<Onboarding>(path);
  const history = useData<Page<Handoff>>(path + "/history");
  const [older, setOlder] = useState<Handoff[]>([]);
  const [next, setNext] = useState<number | null>();
  const action = useAction();
  const data = status.value;
  if (!data) return <section><h3>Onboarding</h3><LoadState error={status.error} retry={status.reload} /></section>;
  const handoff = data.handoff;
  const state = handoff?.state;
  const linked = data.account_status !== "no_account";
  const identityVerified = data.verified && data.version === version;
  const pendingNeedsVerification = state === "pending" && !identityVerified;
  const supersededHandoff = handoff?.state === "pending" && identityVerified && data.verification &&
    handoff.verification_id !== data.verification.id;
  const canSubmit = identityVerified && (!state || state === "cancelled"
    || (state === "returned" && handoff?.verification_id !== data.verification?.id));
  const refresh = () => { status.reload(); history.reload(); setOlder([]); setNext(undefined); };

  function verify(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const fields = new FormData(event.currentTarget);
    void action.run(async () => {
      await mutation(path + "/verification", { version: data?.version, work_email: fields.get("email"),
        method: fields.get("method"), evidence_reference: fields.get("evidence") || null,
        identity_confirmed: fields.has("confirmed") });
      refresh();
    });
  }

  return <section className="hr-panel hr-onboarding">
    <h3>Onboarding</h3>
    <p className="hr-muted">Identity, account setup and employment can progress independently.</p>
    <div className="hr-milestones" role="group" aria-label="Onboarding progress">
      <section><h4>Personnel preparation</h4><ul className="hr-steps">
      <li><strong>Personnel record</strong><Status tone="success">Created</Status></li>
      <li><strong>Official identity</strong><Status state={officialStatus}>{officialStatus === "verified" ? "Verified legal identity" : businessLabel(officialStatus)}</Status></li>
      <li><strong>Work identity verification</strong>
        <Status tone={identityVerified ? "success" : "attention"}>{identityVerified ? "Verified" : "Verification required"}</Status>
        {!identityVerified && data.legal_verification_required && <small>Blocked until legal identity is verified</small>}
      </li>
      </ul></section>
      <section><h4>Account administration</h4><ul className="hr-steps">
      <li><strong>Account handoff</strong>
        <Status state={state}>{state ? businessLabel(state) : "Not submitted"}</Status>
        {!linked && canSubmit && <small>Ready for HR submission</small>}
        {label(handoff?.reason) && <small>{label(handoff?.reason)}</small>}</li>
      <li><strong>Administrator review</strong>
        {supersededHandoff || pendingNeedsVerification ? <Status tone="attention">Cannot be approved</Status>
          : state === "pending" ? <Status state={state}>Awaiting decision</Status>
          : state === "linked" ? <Status state={state}>Approved</Status>
          : <Status>No current approval</Status>}</li>
      <li><strong>Account linkage</strong><Status tone={linked ? "success" : "neutral"}>{linked ? "Linked" : "No account linked"}</Status></li>
      <li><strong>Account activation</strong>
        <Status state={data.account_status}>{linked ? accountLabels[data.account_status] ?? "Unavailable" : "No account to activate"}</Status></li>
      </ul></section>
      <section><h4>Employment and access</h4><ul className="hr-steps">
      <li><strong>Employment commencement</strong>
        <Status state={employmentStatus}>{employmentStatus ? employmentStatuses[employmentStatus] : "Check the employment record"}
          {data.commencement_on && " · " + businessDate(data.commencement_on)}</Status></li>
      <li><strong>Application access</strong><ApplicationAccess data={data} /></li>
      </ul></section>
    </div>
    {supersededHandoff && <p role="status">
      This handoff uses a superseded verification. Return or cancel it before resubmitting.
    </p>}
    {pendingNeedsVerification && <p role="status">
      This pending handoff requires renewed identity verification. Return or cancel it before resubmitting.
    </p>}
    {data.legal_verification_required && <p>Verify the current official legal identity in Official identity before recording work identity.</p>}
    {!linked && !identityVerified && <p>Account handoff requires current work identity verification. Open Verify work identity after completing any official identity checks.</p>}
    {state === "returned" && <p>Address the Administrator's return reason and record renewed work identity verification before resubmitting.</p>}
    {state === "pending" && <p>Administrator review is pending. The Administrator must provision or independently match and link the account.</p>}
    {data.account_status === "pending_activation" && <p>The Administrator issues the activation code. The account holder completes activation using the secure activation process.</p>}
    {data.commencement_on && <p>Employment is scheduled for {businessDate(data.commencement_on)}. Access on that date depends on activation, employment eligibility and any required Administrator authorization.</p>}
    <p className="hr-muted">Account activation alone does not grant access. Review the start date under Manage employment.</p>
    {!linked && <div className="hr-actions">
      <DialogTrigger onClose={action.clearError} title="Correct intake details" description="Update the intake name. Changes require renewed work identity verification." busy={action.busy}><form className="hr-fields" onSubmit={event => {
        event.preventDefault();
        const fields = new FormData(event.currentTarget);
        void action.run(async () => {
          await mutation(path + "/identity", { version: data.version, prospect_name: fields.get("name") }, "PATCH");
          onIdentityChanged();
          refresh();
        });
      }}>
        <h4>Correct prospect details</h4>
        <label>Full name<input name="name" required maxLength={150} defaultValue={data.prospect_name ?? ""} /></label>
        {action.error && <p role="alert">{action.error}</p>}
        <DialogActions busy={action.busy}><button disabled={action.busy}>Save identity correction</button></DialogActions>
      </form></DialogTrigger>
      <DialogTrigger onClose={action.clearError} title="Verify work identity" description="Record verification to enable a handoff for Administrator review." busy={action.busy}><form className="hr-fields" onSubmit={verify}>
        <h4>Verify identity</h4>
        <label>Verified work email<input name="email" inputMode="email" required maxLength={255}
          defaultValue={data.verification?.work_email} /></label>
        <label>Verification method<select name="method"><option value="in_person">In person</option>
          <option value="approved_record">Approved record</option></select></label>
        <label>Evidence reference code (required for approved records)
          <input name="evidence" maxLength={60} autoComplete="off" /></label>
        <label><span><input type="checkbox" name="confirmed" required /> I verified this name and work email</span></label>
        {action.error && <p role="alert">{action.error}</p>}
        <DialogActions busy={action.busy}><button disabled={action.busy || data.legal_verification_required}>Record verification</button></DialogActions>
      </form></DialogTrigger>
      <div className="hr-actions">
        {(!state || state === "returned" || state === "cancelled") && <DialogTrigger onClose={action.clearError}
          title={state ? "Resubmit handoff" : "Submit account handoff"} busy={action.busy || !canSubmit}
          context={data.verification?.work_email} description="Send this verified identity to an Administrator for account creation or linkage.">
          {action.error && <p role="alert">{action.error}</p>}
          <DialogActions busy={action.busy}><button type="button" disabled={action.busy || !canSubmit}
          onClick={() => void action.run(async () => {
            await mutation(path + "/handoffs", { version: data.version, verification_id: data.verification?.id });
            refresh();
          })}>Send for review</button></DialogActions></DialogTrigger>}
        {handoff?.state === "pending" && <DialogTrigger onClose={action.clearError} title="Cancel handoff" busy={action.busy}
          description="Remove the pending handoff from Administrator review. Its history will be retained.">
          {action.error && <p role="alert">{action.error}</p>}
          <DialogActions busy={action.busy}><button type="button" disabled={action.busy} onClick={() => {
          void action.run(async () => {
            await mutation(path + `/handoffs/${handoff.id}/cancel`, { version: handoff.version });
            refresh();
          });
        }}>Confirm cancellation</button></DialogActions></DialogTrigger>}
      </div>
    </div>}
    {action.error && <p role="alert">{action.error}</p>}
    <h4>Handoff history</h4>
    {history.value ? <>
      {!history.value.records.length && <p>No account handoffs recorded.</p>}
      <ul>{[...history.value.records, ...older].map(entry => <li key={entry.id}>
        {new Date(entry.submitted_at).toLocaleDateString()} · <Status state={entry.state}>{businessLabel(entry.state)}</Status> {label(entry.reason)}
      </li>)}</ul>
      {(next === undefined ? history.value.next_cursor : next) != null && <button type="button" disabled={action.busy}
        onClick={() => void action.run(async () => {
          const result = await request<Page<Handoff>>(path + `/history?before=${next ?? history.value?.next_cursor}`);
          setOlder([...older, ...result.records]); setNext(result.next_cursor);
        })}>Load older handoffs</button>}
    </> : <LoadState error={history.error} retry={history.reload} />}
  </section>;
}

export function AccountHandoffReview() {
  const [cursor, setCursor] = useState(0);
  const [completed, setCompleted] = useState(false);
  const [selected, setSelected] = useState<number>();
  const [reason, setReason] = useState("identity_mismatch");
  const [notice, setNotice] = useState("");
  const [code, setCode] = useState("");
  const [discovery, setDiscovery] = useState("");
  const lookup = useAction();
  const action = useAction();
  const queue = useData<Page<Review>>(`${administration}?cursor=${cursor}${completed ? "&completed=true" : ""}`);
  const detail = useData<Review>(selected ? `${administration}/${selected}` : null);
  const record = detail.value;

  function decide(operation: "link" | "provision" | "return" | "reject") {
    if (!record) return;
    const confirmation = {
      link: "Have you independently verified that this account belongs to the prospect? Confirm to link it.",
      provision: "Provision an Employee account and issue an activation code for the verified work email?",
      return: "Return this handoff to HR for correction?",
      reject: "Reject this handoff? This decision is final.",
    };
    if (!window.confirm(confirmation[operation])) return;
    setCode("");
    setNotice("");
    void action.run(async () => {
      const body = operation === "link" ? { employee_id: record.candidate_id, identity_confirmed: true }
        : operation === "provision" ? {} : { action: operation, reason };
      const result = await mutation<{ activation_token?: string; state: string }>(
        `${administration}/${record.id}/${operation === "return" || operation === "reject" ? "review" : operation}`,
        { version: record.version, ...body },
      );
      setCode(result.activation_token ?? "");
      setNotice(`Handoff ${result.state}.`);
      setSelected(undefined);
      setCursor(0);
      queue.reload();
    });
  }

  return <div className="hr-fields">
    <h2>{completed ? "Account handoff history" : "Pending account handoffs"}</h2>
    <p>HR submits handoffs after verifying a personnel record and work identity. Review the request before creating or linking an account.</p>
    <label>Handoff view<select value={completed ? "history" : "pending"} onChange={event => {
      setCompleted(event.target.value === "history"); setSelected(undefined); setCursor(0);
    }}><option value="pending">Pending review</option><option value="history">Completed handoffs</option></select></label>
    <details>
      <summary>Check an existing account</summary>
      <form className="hr-actions" onSubmit={event => {
        event.preventDefault();
        const fields = new FormData(event.currentTarget);
        setDiscovery("");
        void lookup.run(async () => {
          const result = await mutation<{ state: "no_match" | "ambiguous" | "linked" | "available" | "ineligible" }>(
            `${administration}/account-discovery`, { work_email: String(fields.get("email")).trim() },
          );
          setDiscovery({
            no_match: "No account matches this email.",
            ambiguous: "Multiple accounts match this email. Resolve the conflict before linking.",
            linked: "The matching account is already linked.",
            available: "An unlinked employee account matches. Use a verified handoff to confirm ownership.",
            ineligible: "The matching account is ineligible for an existing-employee handoff.",
          }[result.state]);
        });
      }}>
        <label>Exact account email<input name="email" inputMode="email" required maxLength={254} /></label>
        <button disabled={lookup.busy}>Check account</button>
      </form>
      {lookup.error && <p role="alert">{lookup.error}</p>}
      {discovery && <p role="status">{discovery}</p>}
    </details>
    {notice && <p role="status">{notice}</p>}
    {code && <div>
      <label>Activation code<input readOnly value={code} /></label>
      <p>Share this code through the established secure activation process.</p>
      <button type="button" onClick={() => setCode("")}>Hide activation code</button>
    </div>}
    {!queue.value ? <LoadState error={queue.error} retry={queue.reload} /> : <>
      {!queue.value.records.length && <p>{completed ? "No completed handoffs found." : "No pending handoffs. New verified requests from HR appear here."}</p>}
      <ul>{queue.value.records.map(entry => <li key={entry.id}>
        {!completed && <Status state={entry.state}>Awaiting Administrator review</Status>}{" "}
        {completed ? <p>{entry.prospect_name} / {entry.department} / {entry.intake_reference} / <Status state={entry.state}>{entry.state}</Status></p> : <button type="button" onClick={() => { setCode(""); setReason("identity_mismatch"); setSelected(entry.id); }}>
          Review {entry.prospect_name} · {entry.department} · {entry.intake_reference}
        </button>}
      </li>)}</ul>
      {cursor > 0 && <button type="button" onClick={() => setCursor(0)}>First page</button>}
      {queue.value.next_cursor !== null && <button type="button"
        onClick={() => setCursor(queue.value?.next_cursor ?? 0)}>Next page</button>}
    </>}
    {selected && <ActionDialog title="Review account handoff" context={record?.prospect_name ?? "Request #" + selected}
      busy={action.busy} onClose={() => { action.clearError(); setSelected(undefined); }}
      description="Provision or link the verified account, or return the request to HR. Rejection is final.">
      {action.error && <p role="alert">{action.error} <button type="button" onClick={detail.reload}>Refresh details</button></p>}
      {!record ? <LoadState error={detail.error} retry={detail.reload} /> : <div>
      <h3>{record.prospect_name}</h3>
      <p>{record.work_email} · {record.department}</p>
      {record.candidate_id && <p>Matching employee account #{record.candidate_id}</p>}
      <p><Status tone={record.verification_current && (record.match === "none" || record.match === "eligible") ? "info" : "attention"}>
          {record.verification_current && (record.match === "none" || record.match === "eligible") ? "Review required" : "Blocked"}</Status>{" "}
          {!record.verification_current ? "Verification is stale. Return the handoff for correction."
        : record.match === "eligible" ? "Name and verified email match an eligible account. Independently confirm identity before linking."
          : record.match === "none" ? "No account uses the verified work email." : "Account or identity conflict. Return for correction."}</p>
      <div className="action-fields">
        {record.verification_current && record.match_issue && record.match_issue !== "stale_verification" && <p>{{
          ambiguous: "More than one account matches the verified email.",
          already_linked: "This account is already linked to a personnel record.",
          identity_mismatch: "The verified name differs from the name on the matching account.",
          ineligible_account: "The matching account is inactive, pending activation, or has an incompatible role.",
        }[record.match_issue]}</p>}
        <label>Decision reason<select value={reason} onChange={event => setReason(event.target.value)}>
          {Object.entries(reasons).map(([value, text]) => <option key={value} value={value}>{text}</option>)}
        </select></label>
        <DialogActions busy={action.busy}>
        {record.verification_current && record.match === "eligible" && <button type="button" disabled={action.busy}
          onClick={() => decide("link")}>Confirm identity and link account</button>}
        {record.verification_current && record.match === "none" && <button type="button" disabled={action.busy}
          onClick={() => decide("provision")}>Provision Employee account</button>}
        <button type="button" disabled={action.busy} onClick={() => decide("return")}>Return for correction</button>
        <button data-destructive="" type="button" disabled={action.busy} onClick={() => decide("reject")}>Reject handoff</button>
        </DialogActions>
      </div>
    </div>}
    </ActionDialog>}
  </div>;
}
