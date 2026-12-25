import { Status } from "../../components/Status";
import { ActionDialog, DialogActions } from "../../components/ActionDialog";
import { useEffect, useState } from "react";
import type { FormEvent } from "react";
import { Link } from "react-router-dom";
import { authFetch } from "../../api/authFetch";
import { exceptionLabels as labels, type ExceptionKind } from "./employmentPresentation";

type Cursor = { cursor: number; after_kind: ExceptionKind };
type Item = {
  personnel_id: number; display_name: string; kind: ExceptionKind; acknowledged: boolean;
  acknowledged_at: string | null; version: string;
};
type Page = { records: Item[]; next: Cursor | null };
const endpoint = "/hr/reconciliation-exceptions";

export default function ReconciliationExceptions() {
  const [pages, setPages] = useState<(Cursor | null)[]>([null]);
  const [result, setResult] = useState<Page>();
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [selected, setSelected] = useState<Item>();
  const [revision, setRevision] = useState(0);
  const [busy, setBusy] = useState(false);
  const page = pages.at(-1);
  useEffect(() => {
    const controller = new AbortController();
    const query = page ? `?cursor=${page.cursor}&after_kind=${page.after_kind}` : "";
    authFetch(endpoint + query, { signal: controller.signal }).then(async response => {
      const body = await response.json().catch(() => null);
      if (!response.ok) throw new Error(body?.detail || "Unable to load reconciliation exceptions.");
      if (!controller.signal.aborted) setResult(body);
    }).catch(failure => {
      if (!controller.signal.aborted) setError(failure.message);
    });
    return () => controller.abort();
  }, [page, revision]);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!selected || busy) return;
    const reason = String(new FormData(event.currentTarget).get("reason")).trim();
    if (!reason) { setError("Enter a review note."); return; }
    setBusy(true);
    setError("");
    try {
      const response = await authFetch(`${endpoint}/${selected.personnel_id}/${selected.kind}/acknowledge`, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ version: selected.version, reason }),
      });
      const body = await response.json().catch(() => null);
      if (response.status === 404 || response.status === 409) {
        setError(body?.detail || "The exception changed. Review the refreshed queue before trying again.");
        refresh();
        return;
      }
      if (!response.ok) throw new Error(body?.detail || "Unable to record reconciliation review.");
      setSelected(undefined);
      setNotice("Review recorded. Any outstanding action stays visible until resolved in its source workflow.");
      refresh();
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : "Unable to record reconciliation review.");
    } finally {
      setBusy(false);
    }
  }

  function refresh() {
    setResult(undefined);
    setSelected(undefined);
    setRevision(value => value + 1);
  }

  function changePage(next: (Cursor | null)[]) {
    setSelected(undefined);
    setResult(undefined);
    setError("");
    setPages(next);
  }

  return <section className="hr-panel">
    <h2>Reconciliation exceptions</h2>
    {notice && <p role="status">{notice}</p>}
    {error && <p role="alert">{error} <button type="button" onClick={() => {
      setError(""); refresh();
    }}>Refresh</button></p>}
    {!result && !error && <p role="status">Loading exceptions…</p>}
    {result && !result.records.length && <p>No reconciliation exceptions in your scope.</p>}
    {!!result?.records.length && <ul className="hr-records">{result.records.map(item =>
      <li key={`${item.personnel_id}-${item.kind}`}>
        <div><Link aria-describedby={`exception-${item.personnel_id}-${item.kind}`}
          to={`/hr?section=employment&id=${item.personnel_id}&context=${item.kind}`}>{item.display_name}</Link>
          <p id={`exception-${item.personnel_id}-${item.kind}`}>{labels[item.kind]}</p>
          {!item.acknowledged && <Status tone="attention">Review required</Status>}
          {item.acknowledged && <p><Status tone="success">Review recorded</Status>{item.acknowledged_at &&
            ` · ${new Date(item.acknowledged_at).toLocaleString()}`}</p>}
        </div>
        {!item.acknowledged && <button type="button" disabled={busy} onClick={() => {
          setError(""); setSelected(item);
        }}>Record review</button>}
      </li>)}</ul>}
    {selected && <ActionDialog title={labels[selected.kind]} context={selected.display_name} busy={busy}
      description={labels[selected.kind] + ". Record your review without changing employment history."}
      onClose={() => setSelected(undefined)}><form onSubmit={submit}>
      {error && <p role="alert">{error}</p>}
      <label>Review note<textarea name="reason" required maxLength={500} /></label>
      <DialogActions busy={busy}><button disabled={busy}>Save review</button></DialogActions>
    </form></ActionDialog>}
    <nav className="hr-actions" aria-label="Exception pages">
      {pages.length > 1 && <button disabled={busy} onClick={() => changePage(pages.slice(0, -1))}>Previous</button>}
      {result?.next && <button disabled={busy} onClick={() => changePage([...pages, result.next])}>Next</button>}
    </nav>
  </section>;
}
