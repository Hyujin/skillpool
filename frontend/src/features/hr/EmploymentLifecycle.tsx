import { useEffect, useState } from "react";
import type { FormEvent } from "react";
import { authFetch } from "../../api/authFetch";
import { employmentStatuses, lastEmployedDay } from "./employmentPresentation";

type Choice = { id: number; name: string };
type Episode = { id: number; starts_on: string | null; ends_before: string | null; classification: string | null };
type Placement = {
  id: number; department_id: number; department_name: string; unit_id: number | null; unit_name: string | null;
  job_title_id: number; job_title: string; effective_on: string; ends_before: string | null;
};
type Summary = {
  as_of: string; status: keyof typeof employmentStatuses; version: string; episode: Episode | null; placement: Placement | null;
  account_followup: boolean; staffing_followup: boolean;
};
type Entry = Partial<Episode & Placement> & {
  id: number; operation?: string; recorded_at?: string; actor_id?: number | null;
  separation_category?: string; justification?: string;
};
type Action = "commence" | "move" | "separate" | "rehire";
type History = "episodes" | "placements" | "events";
type Page<T> = { records: T[]; next_cursor: number | null };
const actions: Record<Action, string> = {
  commence: "Commence employment", move: "Change placement", separate: "Separate employment", rehire: "Rehire",
};
const classifications = ["REGULAR", "PROBATIONARY", "CONTRACTUAL", "PROJECT_BASED", "INTERN"];
const categories = ["resignation", "end_of_contract", "redundancy", "termination", "retirement", "other"];
function readable(value: string) {
  return value.replaceAll("_", " ").toLowerCase();
}

async function request<T>(path: string, options?: RequestInit): Promise<T> {
  const response = await authFetch(path, options);
  const body = await response.json().catch(() => null);
  if (!response.ok) throw new Error(typeof body?.detail === "string" ? body.detail : "Check the fields and try again.");
  return body;
}

function useResource<T>(path: string | null, revision = 0) {
  const key = path ? `${path}:${revision}` : null;
  const [result, setResult] = useState<{ key: string; data?: T; error?: string }>();
  useEffect(() => {
    if (!path || !key) return;
    const controller = new AbortController();
    request<T>(path, { signal: controller.signal }).then(
      data => { if (!controller.signal.aborted) setResult({ key, data }); },
      error => { if (!controller.signal.aborted) setResult({ key, error: error.message }); },
    );
    return () => controller.abort();
  }, [path, key]);
  return result?.key === key ? result : undefined;
}

function HistoryView({ path, revision }: { path: string; revision: number }) {
  const [kind, setKind] = useState<History>("episodes");
  const [cursors, setCursors] = useState<number[]>([]);
  const before = cursors.at(-1);
  const data = useResource<Page<Entry>>(`${path}/history?kind=${kind}${before ? "&before=" + before : ""}`, revision);
  return <section className="hr-panel">
    <h3>Employment history</h3>
    <label>History view<select value={kind} onChange={event => {
      setKind(event.target.value as History); setCursors([]);
    }}>
      <option value="episodes">Employment episodes</option>
      <option value="placements">Organizational placements</option>
      <option value="events">Lifecycle events</option>
    </select></label>
    {!data?.data ? <p role={data?.error ? "alert" : "status"}>{data?.error || "Loading history…"}</p> :
      data.data.records.length ? <ul className="hr-records">{data.data.records.map(entry => <li key={entry.id}>
        {kind === "episodes" ? <span>Start {entry.starts_on}
          {entry.ends_before && ` · Last employed day ${lastEmployedDay(entry.ends_before)}`}
          {entry.classification && ` · ${readable(entry.classification)}`}</span>
          : kind === "placements" ? <div><strong>{entry.department_name} · {entry.job_title}</strong>
            {entry.unit_name && <p>{entry.unit_name}</p>}
            <p>Effective from {entry.effective_on}{entry.ends_before && ` · Ends before ${entry.ends_before}`}</p></div>
            : <div><strong>{readable(entry.operation || "")}</strong>
              <p>Effective {entry.effective_on} · Recorded {entry.recorded_at && new Date(entry.recorded_at).toLocaleString()}</p>
              {(entry.actor_id || entry.separation_category) && <p>
                {[entry.actor_id && `Actor #${entry.actor_id}`,
                  entry.separation_category && readable(entry.separation_category)].filter(Boolean).join(" · ")}
              </p>}
              {entry.justification && <p>{entry.justification}</p>}</div>}
      </li>)}</ul> : <p>No {kind} to display.</p>}
    <nav className="hr-actions" aria-label="Employment history pages">
      <button disabled={!cursors.length} onClick={() => setCursors(cursors.slice(0, -1))}>Previous</button>
      <button disabled={data?.data?.next_cursor == null} onClick={() => {
        if (data?.data?.next_cursor != null) setCursors([...cursors, data.data.next_cursor]);
      }}>Next</button>
    </nav>
  </section>;
}

function EmploymentForm({ action, summary, departments, titles, path, onSaved }: {
  action: Action; summary: Summary; departments: Choice[]; titles: Choice[]; path: string; onSaved: () => void;
}) {
  const [department, setDepartment] = useState(String(summary.placement?.department_id ?? ""));
  const [unit, setUnit] = useState(action === "move" ? String(summary.placement?.unit_id ?? "") : "");
  const [unitPages, setUnitPages] = useState([0]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const units = useResource<Page<Choice & { is_active: boolean }>>(department && action !== "separate"
    ? `/hr/organization/units?department_id=${department}&limit=50&cursor=${unitPages.at(-1)}` : null);
  const start = action === "commence" || action === "rehire";
  const current = summary.placement;

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    const fields = new FormData(event.currentTarget);
    const date = String(fields.get("date"));
    const payload = {
      version: summary.version, effective_on: date,
      ...(action === "separate" ? { category: fields.get("category"), justification: fields.get("reason") } : {
        department_id: Number(department), unit_id: Number(unit) || null, job_title_id: Number(fields.get("title")),
        ...(start && { classification: fields.get("classification") }),
      }),
    };
    const selectedUnit = unit ? units?.data?.records.find(item => String(item.id) === unit)?.name ??
      (String(current?.unit_id) === unit ? current?.unit_name : null) ?? "selected unit" : "no unit";
    const description = action === "separate" ? "Account access and project assignments stay in place."
      : `Proposed placement: ${departments.find(item => String(item.id) === department)?.name} · ${selectedUnit} · ${titles.find(item => item.id === Number(fields.get("title")))?.name}.`;
    if (!window.confirm(`${actions[action]} effective ${date}? ${description}`)) return;
    setBusy(true);
    setError("");
    try {
      await request(path + (start ? "/" + action : `/${summary.episode?.id}/${action}`), {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload),
      });
      onSaved();
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : "Unable to save employment change.");
    } finally {
      setBusy(false);
    }
  }

  return <form className="hr-panel hr-fields" onSubmit={submit}>
    <h3>{actions[action]}</h3>
    {action === "move" && current && <p>Current placement: {current.department_name} · {current.unit_name || "No unit"} · {current.job_title}</p>}
    {action === "separate" && <p>Account access and assignments are unchanged. Review access with Administration and coordinate any staffing follow-up.</p>}
    <label>{action === "separate" ? "First day no longer employed" : "Effective date"}
      <input name="date" type="date" required min={action === "commence" ? undefined : action === "rehire"
        ? summary.episode?.ends_before ?? undefined : summary.as_of} /></label>
    {action === "separate" ? <>
      <label>Separation category<select name="category" required><option value="">Select category</option>
        {categories.map(item => <option key={item} value={item}>{readable(item)}</option>)}</select></label>
      <label>Justification<input name="reason" required maxLength={500} /></label>
    </> : <>
      <label>Employment department<select value={department} required onChange={event => {
        setDepartment(event.target.value); setUnit(""); setUnitPages([0]);
      }}><option value="">Select department</option>{departments.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}</select></label>
      <label>Employment unit<select value={unit} disabled={!units?.data} onChange={event => setUnit(event.target.value)}>
        <option value="">No unit</option>
        {unit && !units?.data?.records.some(item => item.is_active && String(item.id) === unit) &&
          <option value={unit}>{String(current?.unit_id) === unit ? current?.unit_name : "Selected unit"}</option>}
        {units?.data?.records.filter(item => item.is_active).map(item => <option key={item.id} value={item.id}>{item.name}</option>)}</select></label>
      {units?.error && <p role="alert">{units.error}</p>}
      {(unitPages.length > 1 || units?.data?.next_cursor != null) && <div className="hr-actions">
        <button type="button" disabled={unitPages.length === 1} onClick={() => setUnitPages(unitPages.slice(0, -1))}>Previous units</button>
        <button type="button" disabled={units?.data?.next_cursor == null} onClick={() => {
          if (units?.data?.next_cursor != null) setUnitPages([...unitPages, units.data.next_cursor]);
        }}>Next units</button>
      </div>}
      <label>Employment job title<select name="title" required defaultValue={current?.job_title_id ?? ""}>
        <option value="">Select job title</option>{titles.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}</select></label>
      {start && <label>Classification<select name="classification" required><option value="">Select classification</option>
        {classifications.map(item => <option key={item} value={item}>{readable(item)}</option>)}</select></label>}
    </>}
    {error && <p role="alert">{error}</p>}
    <button className="hr-primary" disabled={busy}>{busy ? "Saving…" : actions[action]}</button>
  </form>;
}

export default function EmploymentLifecycle({ id, departments, titles }: {
  id: string; departments: Choice[]; titles: Choice[];
}) {
  const path = `/hr/personnel/${encodeURIComponent(id)}/employment`;
  const [revision, setRevision] = useState(0);
  const [action, setAction] = useState<Action>();
  const [notice, setNotice] = useState("");
  const result = useResource<Summary>(path, revision);
  const summary = result?.data;
  const available: Action[] = summary?.status === "pre_employment" ? ["commence"]
    : summary?.status === "separated" ? ["rehire"] : summary?.status === "active" ? ["move", "separate"]
      : summary?.status === "separation_scheduled" ? ["move"] : [];
  return <>
    <section className="hr-panel">
      <h3>Employment</h3>
      {notice && <p role="status">{notice}</p>}
      {!summary ? <p role={result?.error ? "alert" : "status"}>{result?.error || "Loading employment…"}</p> : <>
        <p><strong>{employmentStatuses[summary.status]}</strong> · As of {summary.as_of}</p>
        {summary.episode && <p>{summary.episode.starts_on && `Start ${summary.episode.starts_on}`}
          {summary.episode.ends_before && ` · First day no longer employed ${summary.episode.ends_before}`}
          {summary.episode.classification && ` · ${readable(summary.episode.classification)}`}</p>}
        {summary.placement && <p>{summary.status === "scheduled" ? "Scheduled placement" :
          summary.status === "separated" ? "Last placement" : "Current placement"}: {summary.placement.department_name}
          {" · "}{summary.placement.job_title}{summary.placement.unit_name && ` · ${summary.placement.unit_name}`}</p>}
        {summary.account_followup && <p>Administrator follow-up: review linked account access.</p>}
        {summary.staffing_followup && <p>Staffing follow-up: review potentially overlapping project assignments with the responsible manager.</p>}
        <div className="hr-actions">
          {available.map(item => <button key={item} type="button" aria-pressed={action === item}
            onClick={() => setAction(item)}>{actions[item]}</button>)}
          <button type="button" onClick={() => { setRevision(revision+1); setAction(undefined); }}>Refresh employment</button>
        </div>
      </>}
    </section>
    {summary && action && available.includes(action) && <EmploymentForm key={action} action={action} summary={summary}
      departments={departments} titles={titles} path={path} onSaved={() => {
        setNotice("Employment change saved."); setAction(undefined); setRevision(revision+1);
      }} />}
    {summary && <HistoryView key={revision} path={path} revision={revision} />}
  </>;
}
