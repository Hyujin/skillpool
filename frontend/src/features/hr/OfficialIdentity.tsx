import { Status } from "../../components/Status";
import { DialogTrigger, DialogActions } from "../../components/ActionDialog";
import { HRActor } from "./HRActor";
import { useEffect, useState, type FormEvent } from "react";
import { authFetch } from "../../api/authFetch";

import { nameFields, readLegalIdentity, type LegalIdentity } from "./officialName";

type Revision = LegalIdentity & { id: number; previous_id: number | null; recorded_by: number; recorded_at: string };
type Evidence = { method: string; outcome: "verified" | "rejected"; reviewed_by: number; reviewed_at: string };
type Page = { version: number; current: Revision | null; evidence: Evidence | null; revisions: Revision[]; next_cursor: number | null };

export function OfficialNameFields({ current, required = false }: { current?: LegalIdentity | null; required?: boolean }) {
  return <fieldset className="hr-fields">
    <legend>Official legal name</legend>
    <p className="hr-muted">Enter the name as documented, in its original order. For a mononym, enter the full name and leave the components blank.</p>
    {nameFields.map(([name, label, length]) => <label key={name}>{label}
      <input name={name} maxLength={length} required={required && name === "full_legal_name"} defaultValue={current?.[name] ?? ""} />
    </label>)}
  </fieldset>;
}

export default function OfficialIdentity({ id, onChanged }: { id: string; onChanged: () => void }) {
  const path = "/hr/personnel/" + encodeURIComponent(id) + "/official-identity";
  const [page, setPage] = useState<Page>();
  const [before, setBefore] = useState<number>();
  const [revision, refresh] = useState(0);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    authFetch(path + (before ? "?before=" + before : ""), { signal: controller.signal }).then(async response => {
      const value = await response.json();
      if (!response.ok) throw new Error(value.detail || "Unable to load official identity.");
      if (!controller.signal.aborted) setPage(value);
    }).catch(failure => {
      if (!controller.signal.aborted) setError(failure.message);
    });
    return () => controller.abort();
  }, [path, before, revision]);

  async function save(event: FormEvent<HTMLFormElement>, verify: boolean) {
    event.preventDefault();
    if (!page || busy) return;
    const fields = new FormData(event.currentTarget);
    const values = verify ? {
      revision_id: page.current?.id, method: fields.get("method"), outcome: fields.get("outcome"),
    } : { identity: readLegalIdentity(fields) };
    if (!window.confirm(verify ? "Record this verification decision for the displayed revision?"
      : "Save the official name? A material change requires renewed verification.")) return;
    setBusy(true);
    setError("");
    try {
      const response = await authFetch(path + (verify ? "/verification" : ""), {
        method: verify ? "POST" : "PUT", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ version: page.version, ...values }),
      });
      const value = await response.json();
      if (!response.ok) {
        if (response.status === 404 || response.status === 409) {
          setPage(undefined);
          if (response.status === 409) {
            setBefore(undefined);
            refresh(current => current + 1);
          }
        }
        throw new Error(typeof value.detail === "string" ? value.detail : "Check the official identity fields and try again.");
      }
      onChanged();
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : "Unable to save official identity.");
    } finally {
      setBusy(false);
    }
  }

  return <section className="hr-panel">
    <h3>Official identity</h3>
    <p>Official identity is separate from the intake and account display name.</p>
    {error && <p role="alert">{error} {!page && <button type="button" onClick={() => {
      setError(""); refresh(value => value + 1);
    }}>Retry official identity</button>}</p>}
    {!page && !error && <p role="status">Loading official identity...</p>}
    {page && <>
      {page.current && <p>Current legal name: <strong>{page.current.full_legal_name}</strong></p>}
      <p>Official verification: <Status state={page.evidence?.outcome ?? "unverified"}>{page.evidence?.outcome === "verified" ? "Verified"
        : page.evidence?.outcome === "rejected" ? "Rejected" : "Verification required"}</Status></p>
      {page.evidence && <p>{page.evidence.method.replaceAll("_", " ")} by <HRActor id={page.evidence.reviewed_by} />
        {" on "}{new Date(page.evidence.reviewed_at).toLocaleString()}</p>}
      <DialogTrigger title={page.current ? "Edit legal name" : "Record legal name"} busy={busy}
        description="Saving changes the official name immediately. Material changes require renewed verification." onClose={() => setError("")}>
      <form key={page.version} className="hr-fields" onSubmit={event => void save(event, false)}>
        <OfficialNameFields current={page.current} required />
        {error && <p role="alert">{error}</p>}
        <DialogActions busy={busy}><button disabled={busy}>Save official identity</button></DialogActions>
      </form></DialogTrigger>
      {page.current && <DialogTrigger title="Verify legal identity" busy={busy} context={page.current.full_legal_name}
        description="Record the verification decision for the current revision." onClose={() => setError("")}>
      <form key={"verify-" + page.version} className="hr-fields" onSubmit={event => void save(event, true)}>
        <h4>Review current legal identity</h4>
        <label>Evidence type<select name="method" required>
          <option value="in_person">In person</option><option value="approved_record">Approved record</option>
        </select></label>
        <label>Verification outcome<select name="outcome" defaultValue="" required>
          <option value="">Select outcome</option><option value="verified">Verified</option><option value="rejected">Rejected</option>
        </select></label>
        {error && <p role="alert">{error}</p>}
        <DialogActions busy={busy}><button disabled={busy}>Record official verification</button></DialogActions>
      </form></DialogTrigger>}
      <h4>Identity revision history</h4>
      {page.revisions.length ? <ul>{page.revisions.map(item => <li key={item.id}>
        <strong>{item.full_legal_name}</strong>
        <dl>{nameFields.slice(1).map(([name, label]) => item[name] && <div key={name}><dt>{label}</dt><dd>{item[name]}</dd></div>)}</dl>
        <p>Revision {item.id} by <HRActor id={item.recorded_by} /> on {new Date(item.recorded_at).toLocaleString()}</p>
      </li>)}</ul> : <p>No official identity has been recorded.</p>}
      {before && <button type="button" disabled={busy} onClick={() => { setPage(undefined); setBefore(undefined); }}>Latest revisions</button>}
      {page.next_cursor != null && <button type="button" disabled={busy} onClick={() => {
        setPage(undefined); setBefore(page.next_cursor ?? undefined);
      }}>Older revisions</button>}
    </>}
  </section>;
}
