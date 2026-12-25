import { Status } from "../../components/Status";
import { ActionDialog, DialogActions, DialogTrigger } from "../../components/ActionDialog";
import { HRActor } from "./HRActor";
import { useEffect, useState } from "react";
import type { FormEvent } from "react";
import { Link, useLocation } from "react-router-dom";
import ClassificationHistory, { type ClassificationPeriod } from "./ClassificationHistory";
import { authFetch } from "../../api/authFetch";
import { businessLabel, businessDate, employmentStatuses, exceptionLabels, lastEmployedDay, type ExceptionKind } from "./employmentPresentation";

type Choice = { id: number; name: string };
type Episode = { id: number; starts_on: string | null; ends_before: string | null; classification: string | null };
type Placement = {
  id: number; department_id: number; department_name: string; unit_id: number | null; unit_name: string | null;
  job_title_id: number; job_title: string; effective_on: string; ends_before: string | null;
};
export type Summary = {
  can_manage?: boolean;
  classification_periods?: ClassificationPeriod[];
  pending_classification?: {
    id: number; effective_on: string; classification: string; reason: string; can_review: boolean;
  };
  employee_number?: string;
  identity_verification_status: "unavailable" | "unrecorded" | "unverified" | "rejected" | "verified";
  as_of: string; status: keyof typeof employmentStatuses; version: string; episode: Episode | null; placement: Placement | null;
  account_followup: boolean; staffing_followup: boolean;
  employment_authority?: "legacy" | "hr" | null; can_reconcile?: boolean;
  resignation_notice_available?: boolean; notice_received_on?: string | null;
  offboarding_pending?: number | null; offboarding_complete?: number | null;
  offboarding_open_assignments?: number | null;
  legacy_employment_conflict?: boolean;
  date_corrections_available?: boolean;
  historical_corrections_available?: boolean;
  classification_corrections_available?: boolean;
  reporting_available?: boolean;
  reporting_corrections_available?: boolean;
  employment_access_available?: boolean;
};
export type Entry = Partial<Episode & Placement> & {
  classification_periods?: ClassificationPeriod[]; notice_received_on?: string;
  initial_placement_missing?: boolean;
  id: number; operation?: string; recorded_at?: string; actor_id?: number | null;
  separation_category?: string; justification?: string;
  previous_ends_before?: string; corrected_ends_before?: string; reason?: string;
  episode_id?: number; kind?: string;
  original?: CorrectionValues; corrected?: CorrectionValues;
};
type CorrectionValues = {
  episode?: { starts_on: string; classification?: string | null };
  placement?: { effective_on: string; department_name: string; unit_name: string | null; job_title: string };
  category?: string;
};
type HistoricalKind = "commencement" | "initial-placement" | "placement" | "category" | "classification";
type Action = "commence" | "move" | "separate" | "rehire" | "resignation-notice";
type History = "episodes" | "placements" | "events" | "corrections" | "historical_corrections";
type Page<T> = { records: T[]; next_cursor: number | null };
const actions: Record<Action, string> = {
  commence: "Start employment", move: "Change department or position", separate: "End employment", rehire: "Rehire",
  "resignation-notice": "Record resignation notice",
};
const classifications = ["REGULAR", "PROBATIONARY", "CONTRACTUAL", "PROJECT_BASED", "INTERN"];
const categories = ["resignation", "end_of_contract", "redundancy", "termination", "retirement", "other"];
function readable(value: string) {
  return value.replaceAll("_", " ").toLowerCase();
}

class EmploymentRequestError extends Error {
  readonly status: number;
  readonly code?: string;
  constructor(message: string, status: number, code?: string) {
    super(message);
    this.status = status;
    this.code = code;
  }
}

type Invalidated = (failure: EmploymentRequestError) => void;

function handleFailure(failure: unknown, onInvalidated: Invalidated, setError: (message: string) => void) {
  if (failure instanceof EmploymentRequestError && (failure.status === 404 || failure.status === 409)) {
    onInvalidated(failure);
  } else {
    setError(failure instanceof Error ? failure.message : "Unable to save the employment change.");
  }
}

async function request<T>(path: string, options?: RequestInit): Promise<T> {
  const response = await authFetch(path, options);
  const body = await response.json().catch(() => null);
  if (!response.ok) throw new EmploymentRequestError(
    typeof body?.detail === "string" ? body.detail
      : typeof body?.detail?.message === "string" ? body.detail.message
      : "Check the fields and try again.", response.status, body?.detail?.code,
  );
  return body;
}

function useResource<T>(path: string | null, revision = 0) {
  const key = path ? `${path}:${revision}` : null;
  const [result, setResult] = useState<{ key: string; data?: T; error?: string; status?: number }>();
  useEffect(() => {
    if (!path || !key) return;
    const controller = new AbortController();
    request<T>(path, { signal: controller.signal }).then(
      data => { if (!controller.signal.aborted) setResult({ key, data }); },
      error => { if (!controller.signal.aborted) setResult({
        key, error: error.message, status: error instanceof EmploymentRequestError ? error.status : undefined,
      }); },
    );
    return () => controller.abort();
  }, [path, key]);
  return result?.key === key ? result : undefined;
}

function correctionValues(value?: CorrectionValues, kind?: string) {
  if (value?.category) return readable(value.category);
  if (kind === "classification") {
    return value?.episode?.classification ? readable(value.episode.classification) : "Unrecorded";
  }
  const placement = value?.placement;
  return placement ? [value.episode?.starts_on, placement.effective_on, placement.department_name,
    placement.unit_name, placement.job_title].filter(Boolean).join(" · ") : "";
}

function HistoryView({ path, initialKind, canCorrect, onSelect, historical, canEditPlacement, canCorrectClassification,
  asOf, onScopeLost, onNavigate, onReporting }: {
  path: string; initialKind: History; canCorrect: boolean; historical: boolean; canEditPlacement: boolean;
  canCorrectClassification: boolean; asOf: string;
  onSelect: (entry: Entry, kind: HistoricalKind | "date", trigger: HTMLButtonElement) => void;
  onScopeLost?: () => void;
  onNavigate: () => void;
  onReporting?: (episodeId: number) => void;
}) {
  const [kind, setKind] = useState<History>(initialKind);
  const [cursors, setCursors] = useState<number[]>([]);
  const [revision, setRevision] = useState(0);
  const before = cursors.at(-1);
  const data = useResource<Page<Entry>>(`${path}/history?kind=${kind}${before ? "&before=" + before : ""}`, revision);
  const status = data?.status;
  useEffect(() => {
    if (status === 404) onScopeLost?.();
  }, [status, onScopeLost]);
  return <section className="hr-panel">
    <h3>Employment history</h3>
    <p className="hr-muted">Choose the original record to correct an error. Prior values remain in the audit history.</p>
    <label>History view<select value={kind} onChange={event => {
      onNavigate(); setKind(event.target.value as History); setCursors([]);
    }}>
      <option value="episodes">Employment periods</option>
      <option value="placements">Department and position history</option>
      <option value="events">Employment events</option>
      {canCorrect && <option value="corrections">Separation date corrections</option>}
      {historical && <option value="historical_corrections">Historical corrections</option>}
    </select></label>
    {data?.error && status !== 404 && <button type="button" onClick={() => setRevision(value => value + 1)}>
      Retry history
    </button>}
    {!data?.data ? <p role={data?.error ? "alert" : "status"}>{data?.error || "Loading history…"}</p> :
      data.data.records.length ? <ul className="hr-records">{data.data.records.map(entry => <li key={entry.id}>
        {kind === "episodes" ? <div><span>Start {entry.starts_on}
          {entry.ends_before && ` · Last employed day ${lastEmployedDay(entry.ends_before)}`}
          {entry.classification && ` · ${readable(entry.classification)}`}</span>
          {onReporting && <button type="button" onClick={() => onReporting(entry.id)}>Reporting history</button>}
          {canCorrect && entry.ends_before && <button type="button" onClick={event => onSelect(entry, "date", event.currentTarget)}>
            Correct separation date
          </button>}
          {historical && canEditPlacement && entry.starts_on && <button type="button"
            onClick={event => onSelect(entry, "commencement", event.currentTarget)}>
            Correct commencement
          </button>}
          {historical && canEditPlacement && entry.starts_on && entry.initial_placement_missing &&
            <button type="button" onClick={event => onSelect(entry, "initial-placement", event.currentTarget)}>
              Repair missing initial placement
            </button>}
          {canCorrectClassification && <button type="button"
            onClick={event => onSelect(entry, "classification", event.currentTarget)}>
            Correct classification
          </button>}</div>
          : kind === "placements" ? <div><strong>{entry.department_name} · {entry.job_title}</strong>
            {entry.unit_name && <p>{entry.unit_name}</p>}
            <p><Status tone={entry.effective_on && entry.effective_on > asOf ? "info" : "neutral"}>{entry.effective_on && entry.effective_on > asOf ? "Scheduled for" : "Effective from"} {entry.effective_on}
              {entry.ends_before && ` · Ends before ${entry.ends_before}`}</Status></p>
            {historical && canEditPlacement && entry.episode_id && <button type="button"
              onClick={event => onSelect(entry, "placement", event.currentTarget)}>
              Correct placement
            </button>}</div>
            : kind === "corrections" ? <div><Status tone="success">Separation date corrected</Status>
              <p>{entry.previous_ends_before} → {entry.corrected_ends_before}</p>
              <p>{entry.reason}</p>
              <p><HRActor id={entry.actor_id!} /> · {entry.recorded_at && new Date(entry.recorded_at).toLocaleString()}</p>
            </div> : kind === "historical_corrections" ? <div><Status tone="success">{readable(entry.kind || "")} correction</Status>
              <p>Original: {correctionValues(entry.original, entry.kind)}</p>
              <p>Corrected: {correctionValues(entry.corrected, entry.kind)}</p>
              <p>{entry.reason}</p>
              <p><HRActor id={entry.actor_id!} /> · {entry.recorded_at && new Date(entry.recorded_at).toLocaleString()}</p>
            </div> : <div><strong>{readable(entry.operation || "")}</strong>
              <p>Effective {entry.effective_on} · Recorded {entry.recorded_at && new Date(entry.recorded_at).toLocaleString()}</p>
              {(entry.actor_id || entry.separation_category) && <p>
                {[entry.actor_id && "HR decision",
                  entry.separation_category && readable(entry.separation_category)].filter(Boolean).join(" · ")}
              </p>}
              {entry.justification && <p>{entry.justification}</p>}
              {historical && canEditPlacement && entry.operation === "separated" && entry.actor_id &&
                <button type="button" onClick={event => onSelect(entry, "category", event.currentTarget)}>Correct separation category</button>}</div>}
      </li>)}</ul> : <p>No {kind} to display.</p>}
    <nav className="hr-actions" aria-label="Employment history pages">
      <button disabled={!cursors.length} onClick={() => {
        onNavigate(); setCursors(cursors.slice(0, -1));
      }}>Previous</button>
      <button disabled={data?.data?.next_cursor == null} onClick={() => {
        if (data?.data?.next_cursor != null) {
          onNavigate(); setCursors([...cursors, data.data.next_cursor]);
        }
      }}>Next</button>
    </nav>
  </section>;
}

function HistoricalCorrectionForm({ entry, kind, path, version, departments, titles, onSaved, onCancel, onInvalidated }: {
  entry: Entry; kind: HistoricalKind; path: string; version: string; departments: Choice[]; titles: Choice[];
  onSaved: () => void; onCancel: () => void; onInvalidated: Invalidated;
}) {
  const [department, setDepartment] = useState(String(entry.department_id ?? ""));
  const [title, setTitle] = useState(String(entry.job_title_id ?? ""));
  const [unit, setUnit] = useState(String(entry.unit_id ?? ""));
  const [unitPages, setUnitPages] = useState([0]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [initial, setInitial] = useState<Entry>();
  const [loading, setLoading] = useState(kind === "commencement" && !entry.initial_placement_missing);
  useEffect(() => {
    if (kind !== "commencement" || entry.initial_placement_missing) return;
    const controller = new AbortController();
    async function loadPlacement() {
      let before: number | null = null;
      do {
        const url = path + "/history?kind=placements" + (before ? "&before=" + before : "");
        const page: Page<Entry> = await request(url, { signal: controller.signal });
        if (controller.signal.aborted) return;
        const placement = page.records.find(row => row.episode_id === entry.id && row.effective_on === entry.starts_on);
        if (placement) {
          setDepartment(String(placement.department_id ?? ""));
          setTitle(String(placement.job_title_id ?? ""));
          setUnit(String(placement.unit_id ?? ""));
          setInitial(placement);
          return;
        }
        before = page.next_cursor;
      } while (before);
    }
    void loadPlacement().catch(() => {
      if (!controller.signal.aborted) setError("Could not load the initial placement. Review the values before submitting.");
    }).finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [entry, kind, path]);
  const units = useResource<Page<Choice & { is_active: boolean }>>(
    department && (kind === "placement" || kind === "commencement" || kind === "initial-placement")
    ? `/hr/organization/units?department_id=${department}&limit=50&cursor=${unitPages.at(-1)}` : null);
  const heading = { commencement: "Correct commencement", placement: "Correct placement",
    "initial-placement": "Repair missing initial placement",
    category: "Correct separation category", classification: "Correct classification" }[kind];
  const episode = entry.episode_id ?? entry.id;
  const suffix = kind === "placement" ? `placements/${entry.id}/correction`
    : kind === "category" ? "separation-category-correction" : `${kind}-correction`;
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const fields = new FormData(event.currentTarget);
    if (busy || loading || !window.confirm("Save this correction and retain the original values in history?")) return;
    setBusy(true);
    setError("");
    try {
      await request(`${path}/${episode}/${suffix}`, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ version, reason: fields.get("reason"),
          ...(kind === "category" ? { category: fields.get("category") } :
            kind === "classification" ? { classification: fields.get("classification") } : {
            effective_on: fields.get("date"), department_id: Number(department),
            unit_id: Number(unit) || null, job_title_id: Number(fields.get("title")),
            ...(kind === "commencement" ? {
              placement_effective_on: fields.get("placement_date"), placement_confirmed: fields.has("confirmed"),
            } : {}),
          }),
        }),
      });
      onSaved();
    } catch (failure) {
      handleFailure(failure, onInvalidated, setError);
    } finally {
      setBusy(false);
    }
  }
  return <ActionDialog title={heading} busy={busy} onClose={onCancel} context={`Episode #${episode}`} description="Saving applies this correction immediately and retains the original in history.">
    <form onSubmit={submit}>
    <p>Recorded values · {[entry.starts_on, entry.effective_on, entry.classification, entry.separation_category,
      initial?.department_name || entry.department_name, initial?.unit_name || entry.unit_name, initial?.job_title || entry.job_title].filter(Boolean).join(" · ") || "See episode history"}</p>
    {loading && <p role="status">Loading initial placement…</p>}
    {!loading && (kind === "category" ? <label>Corrected separation category<select name="category" required defaultValue="">
      <option value="">Select category</option>
      {categories.map(item => <option key={item} value={item}>{readable(item)}</option>)}
    </select></label> : kind === "classification" ? <label>Corrected classification
      <select name="classification" required defaultValue="">
        <option value="">Select classification</option>
        {classifications.filter(item => item !== entry.classification).map(item =>
          <option key={item} value={item}>{readable(item)}</option>)}
      </select>
    </label> : <>
      <label>{kind === "commencement" ? "Corrected commencement date" : "Corrected placement date"}
        <input name="date" type="date" required readOnly={kind === "initial-placement"}
          defaultValue={kind !== "placement" ? entry.starts_on ?? "" : entry.effective_on} /></label>
      {kind === "initial-placement" && <p>The recorded commencement date will stay unchanged.</p>}
      <label>Placement department<select required value={department} onChange={event => {
        setDepartment(event.target.value); setUnit(""); setUnitPages([0]);
      }}><option value="">Select department</option>{departments.map(item =>
        <option key={item.id} value={item.id}>{item.name}</option>)}</select></label>
      <label>Placement unit<select value={unit} disabled={!units?.data} onChange={event => setUnit(event.target.value)}>
        <option value="">No unit</option>
        {unit && !units?.data?.records.some(item => item.is_active && String(item.id) === unit) &&
          <option value={unit}>{entry.unit_name || "Selected unit"}</option>}
        {units?.data?.records.filter(item => item.is_active).map(item =>
          <option key={item.id} value={item.id}>{item.name}</option>)}</select></label>
      {units?.error && <p role="alert">{units.error}</p>}
      {unitPages.length > 1 && <button type="button" onClick={() => setUnitPages(unitPages.slice(0, -1))}>Previous units</button>}
      {units?.data?.next_cursor != null && <button type="button" onClick={() => {
        const next = units.data?.next_cursor;
        if (next != null) setUnitPages([...unitPages, next]);
      }}>Next units</button>}
      <label>Placement job title<select name="title" required value={title} onChange={event => setTitle(event.target.value)}>
        <option value="">Select job title</option>{titles.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}
      </select></label>
      {kind === "commencement" && <>
        <label>Initial placement effective date<input name="placement_date" type="date" defaultValue={entry.effective_on ?? entry.starts_on ?? ""} required /></label>
        <label><input name="confirmed" type="checkbox" required /> I verified the initial organizational placement.</label>
      </>}
    </>)}
    <label>Correction reason<textarea name="reason" required maxLength={500} /></label>
    {error && <p role="alert">{error}</p>}
    <DialogActions busy={busy}><button disabled={busy || loading}>Save historical correction</button></DialogActions>
    </form>
  </ActionDialog>;
}

function DateCorrectionForm({ entry, path, version, onSaved, onCancel, onInvalidated }: {
  entry: Entry; path: string; version: string; onSaved: () => void; onCancel: () => void; onInvalidated: Invalidated;
}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const fields = new FormData(event.currentTarget);
    if (busy || !window.confirm("Correct this separation date? The original date and reason will be retained in history.")) return;
    setBusy(true);
    setError("");
    try {
      await request(`${path}/${entry.id}/separation-date-correction`, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ version, effective_on: fields.get("date"), reason: fields.get("reason") }),
      });
      onSaved();
    } catch (failure) {
      handleFailure(failure, onInvalidated, setError);
    } finally {
      setBusy(false);
    }
  }
  return <ActionDialog title="Correct separation date" busy={busy} onClose={onCancel} context={`Episode #${entry.id}`} description="Saving corrects the separation date immediately and preserves the original.">
    <form onSubmit={submit}>
    <p>Recorded first day no longer employed: {entry.ends_before}</p>
    <label>Correct first day no longer employed<input name="date" defaultValue={entry.ends_before ?? ""} type="date" required /></label>
    <label>Correction reason<textarea name="reason" required maxLength={500} /></label>
    {error && <p role="alert">{error}</p>}
    <DialogActions busy={busy}><button disabled={busy}>Save correction</button></DialogActions>
    </form>
  </ActionDialog>;
}

function EmploymentForm({ onCancel, action, summary, departments, titles, path, onSaved, onInvalidated }: {
  onCancel: () => void; action: Action; summary: Summary; departments: Choice[]; titles: Choice[]; path: string;
  onSaved: () => void; onInvalidated: Invalidated;
}) {
  const [department, setDepartment] = useState(String(summary.placement?.department_id ?? ""));
  const [unit, setUnit] = useState(action === "move" ? String(summary.placement?.unit_id ?? "") : "");
  const [unitPages, setUnitPages] = useState([0]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [separationDate,setSeparationDate]=useState("");
  const [dependencyRevision,setDependencyRevision]=useState(0);
  const notice = action === "resignation-notice";
  const ending = action === "separate" || notice;
  const dependencies=useResource<{blocked:boolean;restricted_dependencies:boolean;dependencies:{
    assignment_id:number;episode_id:number;personnel_id:number;employee_name:string;effective_on:string;ends_before:string|null;
  }[]}>(ending && summary.employment_access_available && separationDate
    ? `${path}/${summary.episode?.id}/separation-dependencies?effective_on=${separationDate}` : null,dependencyRevision);
  const units = useResource<Page<Choice & { is_active: boolean }>>(department && !ending
    ? `/hr/organization/units?department_id=${department}&limit=50&cursor=${unitPages.at(-1)}` : null);
  const start = action === "commence" || action === "rehire";
  const current = summary.placement;

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    if (ending && summary.employment_access_available && (!dependencies?.data || dependencies.data.blocked)) return;
    const fields = new FormData(event.currentTarget);
    const date = String(fields.get("date"));
    const payload = {
      version: summary.version, effective_on: date,
      ...(ending ? {
        ...(notice ? { received_on: fields.get("received") } : { category: fields.get("category") }),
        justification: fields.get("reason"),
      } : {
        department_id: Number(department), unit_id: Number(unit) || null, job_title_id: Number(fields.get("title")),
        ...(start && { classification: fields.get("classification") }),
      }),
    };
    const selectedUnit = unit ? units?.data?.records.find(item => String(item.id) === unit)?.name ??
      (String(current?.unit_id) === unit ? current?.unit_name : null) ?? "selected unit" : "no unit";
    const description = ending ? summary.employment_access_available
      ? "Application access ends on the effective separation date. Review project handovers."
      : "This records the separation date. Account access and project assignments stay in place."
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
      if (failure instanceof EmploymentRequestError && failure.code==="REPORTING_DEPENDENCIES") {
        setError(failure.message); setDependencyRevision(value=>value+1);
      } else handleFailure(failure, onInvalidated, setError);
    } finally {
      setBusy(false);
    }
  }

  return <ActionDialog title={actions[action]} busy={busy} onClose={onCancel} context={summary.employee_number}>
    <form onSubmit={submit}>
    <p className="hr-muted">{employmentStatuses[summary.status]} · {summary.as_of}</p>
    <p>{{
      commence: "Start employment on the selected date. Account activation is separate.",
      move: "Change department, unit or position. This updates staffing visibility from the effective date.",
      separate: "End the current employment period. This does not delete the employee’s history.",
      rehire: "Start a new employment period. An administrator must review account reactivation.",
      "resignation-notice": "This also schedules the end of employment. Check the last working date with the employee.",
    }[action]} Saving records the decision directly.</p>
    {action === "move" && current && <p>Current placement: {current.department_name} · {current.unit_name || "No unit"} · {current.job_title}</p>}
    {ending && <p>{summary.employment_access_available
      ? "Application access ends on the effective date. Resolve any reporting relationships before separation."
      : "Account access and assignments are unchanged. Review access with Administration and coordinate any staffing follow-up."}</p>}
    {notice && <label>Notice received on<input name="received" type="date" required max={summary.as_of} /></label>}
    <label>{ending ? "First day no longer employed" : "Effective date"}
      <input name="date" type="date" required onChange={ending ? event=>setSeparationDate(event.target.value):undefined} min={action === "commence" ? undefined : action === "rehire"
        ? summary.episode?.ends_before ?? undefined : summary.as_of} /></label>
    {ending ? <>
      {dependencies?.error && <p role="alert">{dependencies.error} <button type="button"
        onClick={()=>setDependencyRevision(value=>value+1)}>Retry dependency review</button></p>}
      {dependencies?.data?.blocked && <section aria-label="Blocking reporting dependencies">
        <p role="alert">Resolve reporting relationships before this separation.</p>
        {dependencies.data.restricted_dependencies && <p>Additional dependencies require another scoped HR actor.</p>}
        <ul>{dependencies.data.dependencies.map(dependency=><li key={dependency.assignment_id}>
          <Link to={`/hr?section=employment&id=${dependency.personnel_id}`}>{dependency.employee_name}</Link>
          {" · Effective "}{dependency.effective_on}{dependency.ends_before && ` · Ends before ${dependency.ends_before}`}
        </li>)}</ul>
      </section>}
      {!notice && <label>Separation category<select name="category" required><option value="">Select category</option>
        {categories.map(item => <option key={item} value={item}>{readable(item)}</option>)}</select></label>}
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
    <DialogActions busy={busy}><button className="hr-primary" disabled={busy || Boolean(ending && summary.employment_access_available &&
      (!dependencies?.data || dependencies.data.blocked))}>{busy ? "Saving…" : actions[action]}</button></DialogActions>
    </form>
  </ActionDialog>;
}

export type ReportingEntry = {
  corrections?: { id: number; starts_on: string; ends_before: string; manager_name: string }[];
  id: number; reporting_manager_id: number; manager_name: string; effective_on: string;
  ends_before: string | null; recorded_by: number; recorded_at: string; reason: string;
  terminated_on?: string; termination_reason?: string;
};
export type ReportingPage = {
  version: string; as_of: string; earliest_effective_on: string; ends_before: string | null;
  can_assign: boolean; current: ReportingEntry | null; records: ReportingEntry[];
  managers: Choice[]; next_cursor: number | null; next_manager_cursor: number | null;
  can_end?: boolean;
};

function ClassificationPanel({ summary, path, onSaved, onInvalidated }: {
  summary: Summary; path: string; onSaved: (message: string) => void; onInvalidated: Invalidated;
}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const periods = summary.classification_periods ?? [];
  const last = periods.at(-1);
  const pending = summary.pending_classification;
  const active = summary.status === "active" || summary.status === "separation_scheduled";
  const endpoint = `${path}/${summary.episode?.id}/classification-requests`;
  async function save(fields?: FormData, approved?: boolean) {
    const action = fields ? "Submit" : approved ? "Approve" : "Reject";
    if (busy || !window.confirm(`${action} this classification change?`)) return;
    setBusy(true);
    setError("");
    try {
      await request(fields ? endpoint : `${endpoint}/${pending?.id}/decision`, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ version: summary.version, ...(fields ? {
          effective_on: fields.get("effective"), classification: fields.get("target"), reason: fields.get("reason"),
        } : { approved }) }),
      });
      onSaved(fields ? "Classification submitted for independent HR review." :
        approved ? "Classification change approved." : "Classification change rejected.");
    } catch (failure) {
      handleFailure(failure, onInvalidated, setError);
    } finally {
      setBusy(false);
    }
  }
  return <section className="hr-panel">
    <ClassificationHistory periods={periods} today={summary.as_of} />
    {pending ? <>
      <p><Status tone="attention">{pending.can_review ? "Awaiting my review" : "Awaiting another HR reviewer"}</Status>{" "}Pending change to {readable(pending.classification)} from {pending.effective_on}</p>
      <p>{pending.reason}</p>
      {pending.can_review ? <DialogTrigger onClose={() => setError("")} title="Review classification change" busy={busy}
        description={`Apply or reject the proposed change to ${readable(pending.classification)} from ${pending.effective_on}.`}>
        <p>{pending.reason}</p>
        {error && <p role="alert">{error}</p>}
        <DialogActions busy={busy}>
        <button disabled={busy} onClick={() => void save(undefined, true)}>Approve classification change</button>
        <button data-destructive="" disabled={busy} onClick={() => void save(undefined, false)}>Reject classification change</button>
      </DialogActions></DialogTrigger> : <p>Waiting for a different scoped HR reviewer.</p>}
    </> : active && summary.can_manage !== false && last?.classification && <DialogTrigger onClose={() => setError("")} title="Change employment classification" busy={busy} context={`Current classification · ${readable(last.classification)}`}><form className="hr-fields" onSubmit={event => {
      event.preventDefault();
      void save(new FormData(event.currentTarget));
    }}>

      <p>Choose today or later, after {last.starts_on} and before separation. A different HR reviewer must approve by the effective date.</p>
      <label>New classification<select name="target" required defaultValue="">
        <option value="">Select classification</option>
        {classifications.filter(item => item !== last.classification).map(item =>
          <option key={item} value={item}>{readable(item)}</option>)}
      </select></label>
      <label>Classification effective date<input type="date" name="effective" required min={summary.as_of}
        max={last.ends_before ? lastEmployedDay(last.ends_before) : undefined} /></label>
      <label>Classification change reason<textarea name="reason" required maxLength={500} /></label>
      {error && <p role="alert">{error}</p>}
      <DialogActions busy={busy}><button disabled={busy}>Submit classification change</button></DialogActions>
    </form></DialogTrigger>}
    {error && <p role="alert">{error}</p>}
  </section>;
}

function ReportingPanel({ path, episodeId, onSaved, onConflict }: {
  path: string; episodeId: number; onSaved: () => void; onConflict: (message: string) => void;
}) {
  const endpoint = `${path}/${episodeId}/reporting`;
  const [assigning, setAssigning] = useState(false);
  const [effective, setEffective] = useState("");
  const [search, setSearch] = useState("");
  const [dateDraft, setDateDraft] = useState("");
  const [searchDraft, setSearchDraft] = useState("");
  const [manager, setManager] = useState("");
  const [reason, setReason] = useState("");
  const [historyCursors, setHistoryCursors] = useState<number[]>([]);
  const [managerCursors, setManagerCursors] = useState<number[]>([]);
  const [revision, setRevision] = useState(0);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [ending,setEnding]=useState<ReportingEntry>();
  const [endDate,setEndDate]=useState("");
  const [endReason,setEndReason]=useState("");
  const query = new URLSearchParams();
  if (effective) query.set("effective_on", effective);
  if (search) query.set("q", search);
  if (historyCursors.length) query.set("before", String(historyCursors.at(-1)));
  if (managerCursors.length) query.set("manager_after", String(managerCursors.at(-1)));
  const resource = useResource<ReportingPage>(`${endpoint}?${query}`, revision);
  const page = resource?.data;
  const date = effective || page?.earliest_effective_on || "";
  const dateChanged = Boolean(dateDraft && dateDraft !== date);
  const selectedManager = !dateChanged && page?.managers.some(option => String(option.id) === manager);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!page?.can_assign || !selectedManager || busy || !reason.trim()) return;
    if (!window.confirm("Record this prospective reporting-manager assignment?")) return;
    setBusy(true);
    setError("");
    try {
      await request(endpoint, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ version: page.version, effective_on: date,
          reporting_manager_id: Number(manager), reason: reason.trim() }),
      });
      onSaved();
    } catch (failure) {
      const message = failure instanceof Error ? failure.message : "Unable to assign reporting manager.";
      if (failure instanceof EmploymentRequestError && failure.status === 409) {
        onConflict(message);
      } else {
        setError(message);
      }
    } finally {
      setBusy(false);
    }
  }

  async function endAssignment(event:FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!page || !ending || busy || !endDate || !endReason.trim()) return;
    if (!window.confirm(`End this reporting relationship effective ${endDate}?`)) return;
    setBusy(true); setError("");
    try {
      await request(`${endpoint}/${ending.id}/end`,{method:"POST",headers:{"Content-Type":"application/json"},
        body:JSON.stringify({version:page.version,effective_on:endDate,reason:endReason.trim()})});
      onSaved();
    } catch (failure) {
      const message=failure instanceof Error ? failure.message : "Unable to end reporting assignment.";
      if (failure instanceof EmploymentRequestError && failure.status===409) onConflict(message);
      else setError(message);
    } finally {setBusy(false);}
  }

  return <section className="hr-panel">
    <h3>Reporting hierarchy</h3>
    {resource?.error && <><p role="alert">{resource.error}</p>
      <button onClick={() => setRevision(value => value + 1)}>Retry reporting history</button></>}
    {!page && !resource?.error && <p role="status">Loading reporting history…</p>}
    {page && <>
      <p>Current reporting manager: <Status tone={page.current ? "success" : "neutral"}>{page.current?.manager_name ?? "No visible current assignment"}</Status></p>
      {page.records.length ? <ul className="hr-records">{page.records.map(entry => <li key={entry.id}>
          <strong>{entry.corrections?.length ? "Originally recorded · " : ""}{entry.manager_name}</strong>
          {entry.corrections?.map(change => <p key={change.id}>
            <Status tone="success">Approved correction #{change.id}</Status> · {change.manager_name} from {change.starts_on} through {lastEmployedDay(change.ends_before)}
          </p>)}
        <p><Status tone={entry.effective_on > page.as_of ? "info" : "neutral"}>{entry.effective_on > page.as_of ? "Scheduled for" : "Effective from"} {entry.effective_on}
          {entry.ends_before && ` · Ends before ${entry.ends_before}`}</Status></p>
        <p>{entry.reason}</p>
        <p>Recorded by <HRActor id={entry.recorded_by} /> · {new Date(entry.recorded_at).toLocaleString()}</p>
        {entry.terminated_on && <p>Reporting end {entry.terminated_on} · {entry.termination_reason}</p>}
        {page.can_end && !entry.terminated_on && (!entry.ends_before || entry.ends_before>page.as_of) &&
          <button type="button" onClick={()=>{setEnding(entry);setEndDate(entry.effective_on>page.as_of
            ? entry.effective_on : page.as_of);setEndReason("");setError("");}}>End reporting assignment</button>}
      </li>)}</ul> : <p>No reporting history in your scope.</p>}
      <nav className="hr-actions" aria-label="Reporting history pages">
        <button disabled={!historyCursors.length} onClick={() => setHistoryCursors(value => value.slice(0, -1))}>Previous</button>
        <button disabled={page.next_cursor == null} onClick={() => {
          if (page.next_cursor != null) setHistoryCursors(value => [...value, page.next_cursor!]);
        }}>Next</button>
      </nav>
      {ending && <ActionDialog title="End reporting assignment" busy={busy}
        description="End the relationship on the specified date. Earlier assignments remain in history."
        onClose={() => { setEnding(undefined); setEndReason(""); setError(""); }}>
        <form onSubmit={endAssignment}>
        <h4>End reporting assignment · {ending.manager_name}</h4>
        <label>First day without this reporting manager<input type="date" required value={endDate}
          min={ending.effective_on>page.as_of ? ending.effective_on : page.as_of}
          onChange={event=>setEndDate(event.target.value)} /></label>
        <label>Reporting end justification<textarea required maxLength={500} value={endReason}
          onChange={event=>setEndReason(event.target.value)} /></label>
        {error && <p role="alert">{error}</p>}
        <DialogActions busy={busy}><button disabled={busy || !endReason.trim()}>Confirm reporting end</button></DialogActions>
      </form></ActionDialog>}
      {page.can_assign && <button type="button" onClick={() => setAssigning(true)}>Change reporting manager</button>}
    </>}
    {assigning && <ActionDialog title="Change reporting manager" busy={busy}
        context={`Current manager · ${page?.current?.manager_name ?? "No visible assignment"}`}
        onClose={() => { setAssigning(false); setManager(""); setReason(""); setDateDraft(""); setSearchDraft(""); setEffective(""); setSearch(""); setManagerCursors([]); setError(""); }}>
        {resource?.error && <p role="alert">{resource.error} <button onClick={() => setRevision(value => value + 1)}>Retry</button></p>}
        {!page && !resource?.error && <p role="status">Loading eligible managers…</p>}
        {page && !page.can_assign && <p role="alert">Assignment is unavailable for this record.</p>}
        {page?.can_assign && <form className="hr-fields" onSubmit={submit}>
        <p>This assignment applies from the effective date and may affect future performance reviews. Past changes require independent approval.</p>
        <label>Reporting effective date<input type="date" required value={dateDraft || date} min={page.earliest_effective_on}
          max={page.ends_before ? lastEmployedDay(page.ends_before) : undefined} onChange={event => {
            setDateDraft(event.target.value); setManager("");
          }} /></label>
        <label>Find eligible managers<input value={searchDraft} onChange={event => setSearchDraft(event.target.value)} /></label>
        <button type="button" onClick={() => {
          setEffective(dateDraft || date); setSearch(searchDraft); setManager(""); setManagerCursors([]);
        }}>Find managers</button>
        <label>Reporting manager<select required disabled={dateChanged} value={manager} onChange={event => setManager(event.target.value)}>
          <option value="">Select an eligible manager</option>
          {page.managers.map(option => <option key={option.id} value={option.id}>{option.name}</option>)}
        </select></label>
        {!page.managers.length && <p>No eligible managers in your scope for this date.</p>}
        <nav className="hr-actions" aria-label="Eligible manager pages">
          <button type="button" disabled={!managerCursors.length} onClick={() => {
            setManager(""); setManagerCursors(value => value.slice(0, -1));
          }}>Previous managers</button>
          <button type="button" disabled={page.next_manager_cursor == null} onClick={() => {
            if (page.next_manager_cursor != null) {
              setManager(""); setManagerCursors(value => [...value, page.next_manager_cursor!]);
            }
          }}>Next managers</button>
        </nav>
        <label>Reporting justification<textarea value={reason} required maxLength={500}
          onChange={event => setReason(event.target.value)} /></label>
        {error && <p role="alert">{error}</p>}
        <DialogActions busy={busy}><button disabled={busy || !selectedManager || !reason.trim()}>Save reporting assignment</button></DialogActions>
      </form>}
    </ActionDialog>}
  </section>;
}

function ReportingHistoryLink({ id }: { id: string }) {
  const { state } = useLocation();
  return <Link state={state} to={`/hr?section=record&id=${encodeURIComponent(id)}&tab=history&view=reporting`}>
    Review historical reporting corrections
  </Link>;
}

export default function EmploymentLifecycle({ id, departments, titles, context, onScopeLost, organizationError, retryOrganization, onSummary }: {
  onSummary?: (value: Summary | undefined) => void;
  id: string; departments?: Choice[]; titles?: Choice[]; context?: ExceptionKind; onScopeLost?: () => void;
  organizationError?: string; retryOrganization?: () => void;
}) {
  const path = `/hr/personnel/${encodeURIComponent(id)}/employment`;
  const [revision, setRevision] = useState(0);
  const [action, setAction] = useState<Action>();
  const [reportingEpisode, setReportingEpisode] = useState<number>();
  const [selection, setSelection] = useState<{
    entry: Entry; kind: HistoricalKind | "date"; version: string; trigger: HTMLButtonElement;
  }>();
  const [notice, setNotice] = useState("");
  const [reconciling, setReconciling] = useState(false);
  const [reconciliationError, setReconciliationError] = useState("");
  const result = useResource<Summary>(path, revision);
  const summary = result?.data;
  useEffect(() => { onSummary?.(summary); }, [summary, onSummary]);
  const status = result?.status;
  useEffect(() => {
    if (status === 404) onScopeLost?.();
  }, [status, onScopeLost]);
  const canEditPlacement = Boolean(departments && titles);
  const currentSelection = summary && selection?.version === summary.version ? selection : undefined;

  function refresh(message = "") {
    setSelection(undefined);
    setAction(undefined);
    setReconciliationError(message);
    setRevision(value => value + 1);
  }

  function invalidated(failure: EmploymentRequestError) {
    if (failure.status === 404 && onScopeLost) {
      onScopeLost();
      return;
    }
    setNotice("");
    refresh(failure.status === 409
      ? `${failure.message} Review the current record and confirm the action again.` : failure.message);
  }

  function cancelCorrection() {
    currentSelection?.trigger.focus({ preventScroll: true });
    setSelection(undefined);
  }
  const available: Action[] = summary?.status === "pre_employment" ? ["commence"]
    : summary?.status === "separated" ? ["rehire"] : summary?.status === "active" ? ["move", "separate"]
      : summary?.status === "separation_scheduled" ? ["move"] : [];
  if (summary?.status === "active" && summary.resignation_notice_available) available.push("resignation-notice");
  const actionsAvailable = summary?.can_manage === false ? [] : available.filter(item => canEditPlacement || item === "separate" || item === "resignation-notice");
  const identityRequired = summary?.status === "pre_employment" || summary?.status === "separated";
  const identityVerified = summary?.identity_verification_status === "verified";
  const identityMessages = {
    unavailable: "Official identity verification is unavailable. Contact an administrator, then refresh employment.",
    unrecorded: "Record the official legal identity and verify it in the Official identity section of the personnel record.",
    unverified: "Verify the current legal identity revision in the Official identity section of the personnel record.",
    rejected: "The current legal identity verification was rejected. Review the evidence and verify the current revision in the Official identity section of the personnel record.",
    verified: "The current official legal identity is verified.",
  };
  const initialKind: History = context === "history_corrected"
    ? summary?.historical_corrections_available ? "historical_corrections"
      : summary?.date_corrections_available ? "corrections" : "events"
    : "episodes";

  async function reconcile() {
    if (!summary?.can_reconcile || reconciling) return;
    setReconciling(true);
    setReconciliationError("");
    setNotice("");
    try {
      await request(`${path}/reconcile`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ version: summary.version }),
      });
      setNotice("HR employment authority confirmed.");
      refresh();
    } catch (failure) {
      handleFailure(failure, invalidated, setReconciliationError);
    } finally {
      setReconciling(false);
    }
  }
  return <>
    <section className="hr-panel">
      <h3>Employment</h3>
      <p className="hr-muted">Choose an action to review its effective date and impact before saving.</p>
      {context && <p>Review context: {exceptionLabels[context]}</p>}
      {organizationError && <p role="alert">Organization choices unavailable. {organizationError}{" "}
        <button type="button" onClick={retryOrganization}>Retry organization</button></p>}
      {reconciliationError && <p role="alert">{reconciliationError}</p>}
      {notice && <p role="status">{notice}</p>}
      {result?.error && status !== 404 && <button type="button" onClick={() => refresh()}>Retry employment</button>}
      {!summary ? <p role={result?.error ? "alert" : "status"}>{result?.error || "Loading employment…"}</p> : <>
        <p>{!onSummary && <><Status state={summary.status}>{employmentStatuses[summary.status]}</Status> · </>}As of {businessDate(summary.as_of)}</p>
        {!onSummary && summary.employee_number && <p>Employee number: <strong>{summary.employee_number}</strong></p>}
        {summary.reporting_corrections_available && <p>
          <ReportingHistoryLink id={id} />
        </p>}
        {summary.employment_authority && <p>Employment source: <Status tone={summary.employment_authority === "hr" ? "success" : "neutral"}>{
          summary.employment_authority === "hr" ? "Verified HR employment" : "Legacy employment record"
        }</Status></p>}
        {summary.legacy_employment_conflict && <p><Status tone="attention">The legacy status differs from verified HR employment.</Status> Review the discrepancy.</p>}
        {summary.episode && <p>{summary.episode.starts_on && `Start ${summary.episode.starts_on}`}
          {summary.episode.ends_before && ` · First day no longer employed ${summary.episode.ends_before}`}
          {summary.episode.classification && ` · ${businessLabel(summary.episode.classification)}`}</p>}
        {summary.placement && <p><Status tone={summary.status === "scheduled" ? "info" : summary.status === "separated" ? "neutral" : "success"}>{summary.status === "scheduled" ? "Scheduled placement" :
          summary.status === "separated" ? "Last placement" : "Current placement"}</Status>: {summary.placement.department_name}
          {" · "}{summary.placement.job_title}{summary.placement.unit_name && ` · ${summary.placement.unit_name}`}</p>}
        {summary.account_followup && <p><Status tone="attention">Administrator follow-up</Status>: review linked account access.</p>}
        {summary.notice_received_on && <p><Status tone="success">Resignation notice received</Status> {summary.notice_received_on}.</p>}
        {summary.offboarding_pending != null && <p>Project handovers: <Status tone={summary.offboarding_pending ? "attention" : "neutral"}>{summary.offboarding_pending} pending</Status>,
          {" "}<Status tone={summary.offboarding_complete ? "success" : "neutral"}>{summary.offboarding_complete} complete</Status>. Open assignments: {summary.offboarding_open_assignments}.</p>}
        {summary.staffing_followup && <p><Status tone="attention">Staffing follow-up</Status>: review potentially overlapping project assignments with the responsible manager.</p>}
        {identityRequired && <p id="employment-identity-prerequisite">
          <Status tone={identityVerified ? "success" : "attention"}>{identityVerified ? "Verified" : "Identity required"}</Status>{" "}{identityVerified
          ? identityMessages.verified
          : `${summary.status === "separated" ? "Rehire" : "Commencement"} requires verified official legal identity. ${identityMessages[summary.identity_verification_status] ?? identityMessages.unavailable}`}</p>}
        <div className="hr-actions">
          {summary.can_manage !== false && summary.can_reconcile && <DialogTrigger title="Confirm HR employment authority" busy={reconciling}
            description="Confirm you verified the employment dates. Staffing and Performance will use HR employment from now on.">
            {reconciliationError && <p role="alert">{reconciliationError}</p>}
            <DialogActions busy={reconciling}><button type="button" onClick={reconcile} disabled={reconciling}>
              Use verified HR employment
            </button></DialogActions>
          </DialogTrigger>}
          {actionsAvailable.map(item => <button key={item} type="button" aria-pressed={action === item}
            disabled={identityRequired && !identityVerified}
            aria-describedby={identityRequired ? "employment-identity-prerequisite" : undefined}
            onClick={() => { setSelection(undefined); setAction(action === item ? undefined : item); }}>{actions[item]}</button>)}
          <button type="button" onClick={() => refresh()}>Refresh employment</button>
        </div>
      </>}
    </section>
    {summary && action && actionsAvailable.includes(action) && (!identityRequired || identityVerified) && <EmploymentForm onCancel={() => setAction(undefined)} key={action} action={action} summary={summary}
      departments={departments ?? []} titles={titles ?? []} path={path} onInvalidated={invalidated} onSaved={() => {
        setNotice("Employment change saved."); refresh();
      }} />}
    {summary?.classification_periods && <ClassificationPanel key={summary.version} summary={summary}
      path={path} onInvalidated={invalidated} onSaved={message => { setNotice(message); refresh(); }} />}
    {summary?.reporting_available && (reportingEpisode ?? summary.episode?.id) != null &&
      <ReportingPanel key={`${reportingEpisode ?? summary.episode?.id}-${revision}`} path={path}
        episodeId={(reportingEpisode ?? summary.episode?.id)!}
        onSaved={() => { setNotice("Reporting assignment saved."); refresh(); }}
        onConflict={message => { setNotice(""); refresh(`${message} Review the current reporting record and confirm again.`); }} />}
    {summary && <HistoryView key={`history-${revision}`} path={path} initialKind={initialKind}
      canCorrect={summary.can_manage !== false && Boolean(summary.date_corrections_available)} canEditPlacement={summary.can_manage !== false && canEditPlacement}
      canCorrectClassification={summary.can_manage !== false && Boolean(summary.classification_corrections_available)} asOf={summary.as_of}
      historical={Boolean(summary.historical_corrections_available)} onScopeLost={onScopeLost}
      onReporting={summary.reporting_available ? setReportingEpisode : undefined}
      onNavigate={() => setSelection(undefined)}
      onSelect={(entry, kind, trigger) => {
        setAction(undefined);
        setSelection({ entry, kind, trigger, version: summary.version });
      }} />}
    {currentSelection?.kind === "date" && <DateCorrectionForm key={`date-${currentSelection.entry.id}`}
      path={path} entry={currentSelection.entry} version={currentSelection.version}
      onCancel={cancelCorrection} onInvalidated={invalidated} onSaved={() => {
        setNotice("Separation date corrected."); refresh();
      }} />}
    {currentSelection && currentSelection.kind !== "date" &&
      (currentSelection.kind === "category" || currentSelection.kind === "classification" || canEditPlacement) &&
      <HistoricalCorrectionForm key={`${currentSelection.kind}-${currentSelection.entry.id}`}
        entry={currentSelection.entry} kind={currentSelection.kind} version={currentSelection.version}
        path={path} departments={departments ?? []} titles={titles ?? []}
        onCancel={cancelCorrection} onInvalidated={invalidated} onSaved={() => {
          setNotice("Historical correction saved."); refresh();
        }} />}
  </>;
}
