import { useEffect, useState } from "react";
import type { FormEvent } from "react";
import { authFetch } from "../../api/authFetch";

type Handoff = {
  id: number; version: number; state: string; reason?: string | null; submitted_at: string; verification_id: number;
};
type Verification = { id: number; work_email: string };
type Onboarding = {
  version: number; prospect_name: string | null; verified: boolean; verification: Verification | null;
  handoff: Handoff | null; account_status: string;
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
const accountLabels: Record<string, string> = {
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
  return { busy, error, run };
}

function LoadState({ error, retry }: { error?: string; retry: () => void }) {
  return error ? <p role="alert">{error} <button type="button" onClick={retry}>Retry</button></p>
    : <p role="status">Loading…</p>;
}

function label(reason?: string | null) {
  return reason && reason in reasons ? reasons[reason as keyof typeof reasons] : "";
}

export function PersonnelOnboarding({ id, version, onIdentityChanged }: {
  id: string; version: number; onIdentityChanged: () => void;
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
    <ol className="hr-steps" aria-label="Onboarding progress">
      <li><strong>Personnel record</strong><span>Created</span></li>
      <li><strong>Identity verification</strong><span>{identityVerified ? "Verified" : "Verification required"}</span></li>
      <li><strong>Account handoff</strong><span>{state ? state[0].toUpperCase() + state.slice(1) : "Not submitted"}</span>
        {label(handoff?.reason) && <small>{label(handoff?.reason)}</small>}</li>
      <li><strong>Administrator review</strong><span>{supersededHandoff || pendingNeedsVerification ? "Cannot be approved" : state === "pending" ? "Awaiting decision" :
        handoff?.state === "linked" ? "Approved" : "See handoff history"}</span></li>
      <li><strong>Account linkage</strong><span>{linked ? "Linked" : "No account linked"}</span></li>
      <li><strong>Account activation</strong><span>{linked ? accountLabels[data.account_status] : "No account to activate"}</span></li>
    </ol>
    {supersededHandoff && <p role="status">
      This handoff uses a superseded verification. Return or cancel it before resubmitting.
    </p>}
    {pendingNeedsVerification && <p role="status">
      This pending handoff requires renewed identity verification. Return or cancel it before resubmitting.
    </p>}
    <p className="hr-muted"><strong>Employment status</strong> is separate from account activation. See Employment history above.</p>
    {!linked && <>
      <form className="hr-fields" onSubmit={event => {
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
        <button disabled={action.busy}>Save identity correction</button>
      </form>
      <form className="hr-fields" onSubmit={verify}>
        <h4>Verify identity</h4>
        <label>Verified work email<input name="email" inputMode="email" required maxLength={255}
          defaultValue={data.verification?.work_email} /></label>
        <label>Verification method<select name="method"><option value="in_person">In person</option>
          <option value="approved_record">Approved record</option></select></label>
        <label>Opaque evidence reference (required for approved records)
          <input name="evidence" maxLength={60} autoComplete="off" /></label>
        <label><span><input type="checkbox" name="confirmed" required /> I verified this name and work email</span></label>
        <button disabled={action.busy}>Record verification</button>
      </form>
      <div className="hr-actions">
        {(!state || state === "returned" || state === "cancelled") && <button type="button" disabled={action.busy || !canSubmit}
          onClick={() => void action.run(async () => {
            await mutation(path + "/handoffs", { version: data.version, verification_id: data.verification?.id });
            refresh();
          })}>{state ? "Resubmit handoff" : "Submit account handoff"}</button>}
        {handoff?.state === "pending" && <button type="button" disabled={action.busy} onClick={() => {
          if (!window.confirm("Cancel this pending account handoff?")) return;
          void action.run(async () => {
            await mutation(path + `/handoffs/${handoff.id}/cancel`, { version: handoff.version });
            refresh();
          });
        }}>Cancel handoff</button>}
      </div>
    </>}
    {action.error && <p role="alert">{action.error}</p>}
    <h4>Handoff history</h4>
    {history.value ? <>
      {!history.value.records.length && <p>No account handoffs recorded.</p>}
      <ul>{[...history.value.records, ...older].map(entry => <li key={entry.id}>
        {new Date(entry.submitted_at).toLocaleDateString()} · {entry.state} {label(entry.reason)}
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
  const [selected, setSelected] = useState<number>();
  const [reason, setReason] = useState("identity_mismatch");
  const [notice, setNotice] = useState("");
  const [code, setCode] = useState("");
  const [discovery, setDiscovery] = useState("");
  const lookup = useAction();
  const action = useAction();
  const queue = useData<Page<Review>>(`${administration}?cursor=${cursor}`);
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
    <h2>Pending account handoffs</h2>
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
      {!queue.value.records.length && <p>No pending handoffs on this page.</p>}
      <ul>{queue.value.records.map(entry => <li key={entry.id}>
        <button type="button" onClick={() => { setCode(""); setSelected(entry.id); }}>
          Review {entry.prospect_name} · {entry.department} · {entry.intake_reference}
        </button>
      </li>)}</ul>
      {cursor > 0 && <button type="button" onClick={() => setCursor(0)}>First page</button>}
      {queue.value.next_cursor !== null && <button type="button"
        onClick={() => setCursor(queue.value?.next_cursor ?? 0)}>Next page</button>}
    </>}
    {selected && (!record ? <LoadState error={detail.error} retry={detail.reload} /> : <div>
      <h3>{record.prospect_name}</h3>
      <p>{record.work_email} · {record.department}</p>
      {record.candidate_id && <p>Matching employee account #{record.candidate_id}</p>}
      <p>{!record.verification_current ? "Verification is stale. Return the handoff for correction."
        : record.match === "eligible" ? "Name and verified email match an eligible account. Independently confirm identity before linking."
          : record.match === "none" ? "No account uses the verified work email." : "Account or identity conflict. Return for correction."}</p>
      <div className="account-actions">
        {record.verification_current && record.match_issue && record.match_issue !== "stale_verification" && <p>{{
          ambiguous: "More than one account matches the verified email.",
          already_linked: "This account is already linked to a personnel record.",
          identity_mismatch: "The verified name differs from the name on the matching account.",
          ineligible_account: "The matching account is inactive, pending activation, or has an incompatible role.",
        }[record.match_issue]}</p>}
        {record.verification_current && record.match === "eligible" && <button type="button" disabled={action.busy}
          onClick={() => decide("link")}>Confirm identity and link account</button>}
        {record.verification_current && record.match === "none" && <button type="button" disabled={action.busy}
          onClick={() => decide("provision")}>Provision Employee account</button>}
        <label>Decision reason<select value={reason} onChange={event => setReason(event.target.value)}>
          {Object.entries(reasons).map(([value, text]) => <option key={value} value={value}>{text}</option>)}
        </select></label>
        <button type="button" disabled={action.busy} onClick={() => decide("return")}>Return for correction</button>
        <button type="button" disabled={action.busy} onClick={() => decide("reject")}>Reject handoff</button>
      </div>
    </div>)}
    {action.error && <p role="alert">{action.error} <button type="button" onClick={detail.reload}>Refresh details</button></p>}
  </div>;
}
