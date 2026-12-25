import { Status } from "../../components/Status";
import { DialogTrigger, DialogActions } from "../../components/ActionDialog";
import { useEffect, useState, type ReactNode, type FormEvent } from "react";
import { Link, useLocation } from "react-router-dom";
import { authFetch } from "../../api/authFetch";
import { lastEmployedDay } from "./employmentPresentation";
import "./ReportingCorrections.css";

type Interval = { starts_on: string; ends_before: string };
type Original = Interval & { id: number; episode_id: number; manager: string; subject: string; version: string };
type Notice = Interval & {
  id: number; subject: string; status: string; original?: string; proposed?: string;
  version?: string; reason?: string; evidence_reference?: string; note?: string;
  submitted_by_me?: boolean; can_review: boolean; can_withdraw: boolean; requested_at: string; decided_at?: string;
};
type Review = Interval & {
  id: number; correction_id: number; assignment_id?: number; invitation_id?: number; evaluation_id?: number;
  period_key?: string; subject: string; project_name?: string; can_resolve: boolean; outcome?: string; recorded_at?: string;
};
type Inbox = { history: Original[]; notices: Notice[]; reviews: Review[] };
type Counts = { pending: number; review_required: number; latest: string | null };
const path = "/reporting-corrections";
const interval = (value: Interval) => value.starts_on + " through " + lastEmployedDay(value.ends_before);

export function ReportingNotices() {
  const location = useLocation();
  const [counts, setCounts] = useState<Counts>();
  useEffect(() => {
    const controller = new AbortController();
    async function refresh() {
      try {
        const response = await authFetch(path + "/notifications", { signal: controller.signal });
        if (response.ok) setCounts(await response.json());
      } catch {
        if (!controller.signal.aborted) setCounts(undefined);
      }
    }
    void refresh();
    window.addEventListener("reporting-updated", refresh);
    window.addEventListener("focus", refresh);
    return () => { controller.abort(); window.removeEventListener("focus", refresh); window.removeEventListener("reporting-updated", refresh); };
  }, [location.key]);
  if (location.pathname === "/reporting-history") return null;
  return <aside className="reporting-notices">
    <Link to={location.pathname === "/hr" ? "/hr?section=inbox" : "/reporting-history"}>Reporting corrections</Link>
    {counts && <span role="status">
      {counts.latest && <Status state={counts.latest}>Latest request {counts.latest}</Status>}{" "}
      {(counts.pending > 0 || counts.review_required > 0) &&
        <Status tone="attention">{counts.pending} pending · {counts.review_required} review required</Status>}
    </span>}
  </aside>;
}

function PagedCards<T>({ rows, children }: { rows: T[]; children: (row: T) => ReactNode }) {
  const [index, setIndex] = useState(0);
  const pages = Math.ceil(rows.length / 10);
  const current = Math.min(index, Math.max(0, pages - 1));
  return <>
    {rows.slice(current * 10, current * 10 + 10).map(children)}
    {pages > 1 && <div className="hr-actions">
      <button disabled={!current} onClick={() => setIndex(current - 1)}>Previous</button>
      <span>Page {current + 1} of {pages}</span>
      <button disabled={current + 1 >= pages} onClick={() => setIndex(current + 1)}>Next</button>
    </div>}
  </>;
}

type ReportingProps = {
  home: string; record?: string; queue?: boolean;
};

export default function ReportingCorrections(props: ReportingProps) {
  return <ReportingInbox key={props.record} {...props} />;
}

function ReportingInbox({ home, record, queue = false }: ReportingProps) {
  const query = record ? "?record_id=" + encodeURIComponent(record) : "";
  const [data, setData] = useState<Inbox>();
  const [revision, setRevision] = useState(0);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    const controller = new AbortController();
    async function load() {
      try {
        const response = await authFetch(path + query, { signal: controller.signal });
        if (!response.ok) throw new Error("Reporting history unavailable. Check your access and refresh.");
        const result: Inbox = await response.json();
        if (!controller.signal.aborted) setData(result);
      } catch (failure) {
        if (!controller.signal.aborted) setError(String(failure));
      }
    }
    void load();
    return () => controller.abort();
  }, [query, revision]);

  function refresh() {
    setData(undefined);
    setRevision(v => v + 1);
  }

  async function save(suffix: string, body: object, action: string) {
    if (busy || !window.confirm(action + "? This will be recorded in the audit history.")) return;
    setBusy(true);
    setMessage("");
    setError("");
    try {
      const response = await authFetch(path + suffix, {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
      });
      const result = await response.json();
      if (!response.ok) {
        setError(result.detail?.message ?? (typeof result.detail === "string" ? result.detail :
          "Check the dates, work email and required fields."));
        if ([403, 404, 409].includes(response.status)) {
          refresh();
        }
        return;
      }
      window.dispatchEvent(new Event("reporting-updated"));
      setMessage("Recorded successfully. Status " + result.status + ".");
      refresh();
    } catch {
      setError("The result could not be confirmed. Refresh before retrying.");
    } finally {
      setBusy(false);
    }
  }
  function fields(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    return new FormData(event.currentTarget);
  }
  const [view,setView] = useState("all");
  const [status,setStatus] = useState("all");
  const notices = data?.notices.filter(item =>
    (view === "all" || (view === "review" ? item.can_review : item.submitted_by_me ?? item.can_withdraw))
    && (status === "all" || item.status === status)) ?? [];

  return <section className="reporting-review">
    <header className="hr-heading">
      <div>{home === "/hr" && <h2>{record ? "Reporting history and corrections" : "Reporting corrections"}</h2>}
        <p>Corrections cover past dates only. A different scoped HR officer must approve each change.</p>
      </div>
      <div className="hr-actions">
        {record && <Link to="/hr?section=requests&type=reporting">All reporting requests</Link>}
        {queue && <Link to="/hr?section=inbox">My history and review tasks</Link>}
        <button disabled={busy} onClick={() => { setError(""); refresh(); }}>Refresh</button>
      </div>
    </header>
    {message && <p role="status">{message}</p>}
    {error && <p role="alert">{error}</p>}
    {!data && !error && <p role="status">Loading reporting history…</p>}
    {data && <>
      {!queue && data.reviews.length > 0 && <section><h2>Downstream reviews</h2>
        <PagedCards rows={data.reviews}>{task => <article className="hr-panel" key={task.id}>
          <h3><Status tone={task.recorded_at ? "success" : "attention"}>{task.recorded_at ? "Reviewed" : "Review required"} · {task.evaluation_id ?
            "Evaluation #" + task.evaluation_id : task.assignment_id ?
              "Assignment #" + task.assignment_id : "Invitation #" + task.invitation_id}</Status></h3>
          <p>{task.subject} · {task.period_key || task.project_name} · Correction #{task.correction_id}</p>
          <p>{interval(task)}. Check the original decision in its workspace. Recording the outcome here leaves that decision unchanged.</p>
          {task.outcome && <p>{task.outcome}</p>}
          {!task.recorded_at && task.can_resolve && <DialogTrigger title="Record downstream review" trigger="Review downstream record"
            busy={busy} context={task.subject + " · Correction #" + task.correction_id}
            description="Record your review outcome. The original decision stays unchanged." onClose={() => setError("")}><form className="hr-fields" onSubmit={event => {
            const form = fields(event);
            void save("/reviews/" + task.id + "/outcome", { outcome: form.get("outcome") }, "Record review outcome");
          }}>
            <label>Review outcome<textarea name="outcome" required maxLength={500} /></label>
            {error && <p role="alert">{error}</p>}
            <DialogActions busy={busy}><button disabled={busy}>Record review outcome</button></DialogActions>
          </form></DialogTrigger>}
        </article>}</PagedCards>
      </section>}
      <section><h2>Requests and decisions</h2>
        <div className="hr-panel reporting-filters">
          <label>Responsibility<select value={view} onChange={e=>setView(e.target.value)}>
            <option value="all">All visible</option><option value="mine">Submitted by me</option><option value="review">Awaiting my review</option>
          </select></label>
          <label>Status<select value={status} onChange={e=>setStatus(e.target.value)}>
            <option value="all">All statuses</option>{["pending","approved","rejected","withdrawn","stale"].map(s=><option key={s}>{s}</option>)}
          </select></label>
        </div>
        {!notices.length && <p className="hr-panel hr-muted">{data.notices.length ? "No requests match these filters." : "No reporting correction notices."}</p>}
        <PagedCards key={view + status} rows={notices}>{item => <article className="hr-panel" key={item.id}>
          <h3>{item.subject} · <Status state={item.status}>{item.status}</Status></h3>
          <small>Request #{item.id} {item.can_review ? <Status tone="attention">Awaiting my review</Status> : item.submitted_by_me ? "· Submitted by me" : ""}</small>
          <p>{interval(item)} · {new Date(item.decided_at || item.requested_at).toLocaleString()}</p>
          {item.original && <p>Original manager {item.original} → {item.proposed}</p>}
          {item.reason && <p>Reason · {item.reason}</p>}
          {item.evidence_reference && <p>Evidence reference · {item.evidence_reference}</p>}
          {item.note && <p>Decision note · {item.note}</p>}
          {item.status === "stale" && <p>The employment record changed. Review the dates and submit a new request if necessary.</p>}
          {(item.can_review || item.can_withdraw) && <DialogTrigger title={item.can_review ? "Review reporting correction" : "Withdraw request"}
            context={item.subject + " · Request #" + item.id} busy={busy} onClose={() => setError("")}
            description={"Record your decision for " + interval(item) + ". Original assignments remain in history."}>
            <p>{item.original} → {item.proposed}</p>
            {item.reason && <p>{item.reason}</p>}
            {item.evidence_reference && <p>{item.evidence_reference}</p>}
            <form className="hr-fields" onSubmit={event => {
            const form = fields(event);
            const button = (event.nativeEvent as SubmitEvent).submitter as HTMLButtonElement;
            void save("/" + item.id + "/decision", { decision: button.value, version: item.version,
              note: form.get("note") }, button.innerText);
          }}>
            <label>Decision note<textarea name="note" maxLength={500} required /></label>
            {error && <p role="alert">{error}</p>}
            <DialogActions busy={busy}>{item.can_review && <><button className="hr-primary" disabled={busy} value="approved">Approve correction</button>
              <button data-destructive="" disabled={busy} value="rejected">Reject correction</button></>}
            {item.can_withdraw && <button data-destructive="" disabled={busy} value="withdrawn">Withdraw request</button>}</DialogActions>
          </form></DialogTrigger>}
        </article>}</PagedCards>
      </section>
      {!queue && <section><h2>{record ? "Personnel reporting history" : "My reporting history"}</h2>
        <p>These are the original records. Approved changes above apply only to their stated dates.</p>
        {!data.history.length && <p className="hr-panel hr-muted">No historical reporting assignments available.</p>}
        <PagedCards rows={data.history}>{row => <article className="hr-panel" key={row.id}>
          <h3>{row.subject} · {row.manager}</h3>
          <p>Episode #{row.episode_id} · {interval(row)}</p>
          <DialogTrigger title="Request a reporting correction" context={row.subject + " · " + row.manager}
            description={interval(row) + ". Submit a change for independent HR approval."} busy={busy} onClose={() => setError("")}>
            <form className="hr-fields" onSubmit={event => {
              const form = fields(event);
              const end = new Date(String(form.get("last")) + "T00:00:00Z");
              end.setUTCDate(end.getUTCDate() + 1);
              void save("", { assignment_id: row.id, version: row.version, starts_on: form.get("first"),
                ends_before: end.toISOString().slice(0, 10), manager_email: form.get("email"),
                reason: form.get("reason"), evidence_reference: form.get("reference") || null }, "Submit correction");
            }}>
              <label>Proposed manager work email<input name="email" type="email" required maxLength={254} /></label>
              <label>First affected day<input name="first" type="date" min={row.starts_on} max={lastEmployedDay(row.ends_before)} required /></label>
              <label>Last affected day<input name="last" type="date" min={row.starts_on} max={lastEmployedDay(row.ends_before)} required /></label>
              <label>Reason for correction<textarea name="reason" maxLength={500} required /></label>
              <label>Evidence reference (optional)<input name="reference" maxLength={200} /></label>
              {error && <p role="alert">{error}</p>}
              <DialogActions busy={busy}><button disabled={busy}>Submit correction</button></DialogActions>
            </form>
          </DialogTrigger>
        </article>}</PagedCards>
      </section>}
    </>}
  </section>;
}
