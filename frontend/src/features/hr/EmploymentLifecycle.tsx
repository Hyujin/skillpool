import { useEffect, useState } from "react";
import type { FormEvent } from "react";
import { authFetch } from "../../api/authFetch";
import { employmentStatuses, exceptionLabels, focusHeading, lastEmployedDay, type ExceptionKind } from "./employmentPresentation";

type Choice = { id: number; name: string };
type Episode = { id: number; starts_on: string | null; ends_before: string | null; classification: string | null };
type Placement = {
  id: number; department_id: number; department_name: string; unit_id: number | null; unit_name: string | null;
  job_title_id: number; job_title: string; effective_on: string; ends_before: string | null;
};
type Summary = {
  employee_number?: string;
  as_of: string; status: keyof typeof employmentStatuses; version: string; episode: Episode | null; placement: Placement | null;
  account_followup: boolean; staffing_followup: boolean;
  employment_authority?: "legacy" | "hr" | null; can_reconcile?: boolean;
  resignation_notice_available?: boolean; notice_received_on?: string | null;
  offboarding_pending?: number | null; offboarding_complete?: number | null;
  offboarding_open_assignments?: number | null;
  legacy_employment_conflict?: boolean;
  date_corrections_available?: boolean;
  historical_corrections_available?: boolean;
};
type Entry = Partial<Episode & Placement> & {
  id: number; operation?: string; recorded_at?: string; actor_id?: number | null;
  separation_category?: string; justification?: string;
  previous_ends_before?: string; corrected_ends_before?: string; reason?: string;
  episode_id?: number; kind?: string;
  original?: CorrectionValues; corrected?: CorrectionValues;
};
type CorrectionValues = {
  episode?: { starts_on: string };
  placement?: { effective_on: string; department_name: string; unit_name: string | null; job_title: string };
  category?: string;
};
type HistoricalKind = "commencement" | "placement" | "category";
type Action = "commence" | "move" | "separate" | "rehire" | "resignation-notice";
type History = "episodes" | "placements" | "events" | "corrections" | "historical_corrections";
type Page<T> = { records: T[]; next_cursor: number | null };
const actions: Record<Action, string> = {
  commence: "Commence employment", move: "Change placement", separate: "Separate employment", rehire: "Rehire",
  "resignation-notice": "Record resignation notice",
};
const classifications = ["REGULAR", "PROBATIONARY", "CONTRACTUAL", "PROJECT_BASED", "INTERN"];
const categories = ["resignation", "end_of_contract", "redundancy", "termination", "retirement", "other"];
function readable(value: string) {
  return value.replaceAll("_", " ").toLowerCase();
}

class EmploymentRequestError extends Error {
  readonly status: number;
  constructor(message: string, status: number) {
    super(message);
    this.status = status;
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
    typeof body?.detail === "string" ? body.detail : "Check the fields and try again.", response.status,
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

function correctionValues(value?: CorrectionValues) {
  if (value?.category) return readable(value.category);
  const placement = value?.placement;
  return placement ? [value.episode?.starts_on, placement.effective_on, placement.department_name,
    placement.unit_name, placement.job_title].filter(Boolean).join(" · ") : "";
}

function HistoryView({ path, initialKind, canCorrect, onSelect, historical, canEditPlacement, onScopeLost, onNavigate }: {
  path: string; initialKind: History; canCorrect: boolean; historical: boolean; canEditPlacement: boolean;
  onSelect: (entry: Entry, kind: HistoricalKind | "date", trigger: HTMLButtonElement) => void;
  onScopeLost?: () => void;
  onNavigate: () => void;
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
    <label>History view<select value={kind} onChange={event => {
      onNavigate(); setKind(event.target.value as History); setCursors([]);
    }}>
      <option value="episodes">Employment episodes</option>
      <option value="placements">Organizational placements</option>
      <option value="events">Lifecycle events</option>
      {canCorrect && <option value="corrections">Separation date corrections</option>}
      {historical && <option value="historical_corrections">Commencement, placement and category corrections</option>}
    </select></label>
    {data?.error && status !== 404 && <button type="button" onClick={() => setRevision(value => value + 1)}>
      Retry history
    </button>}
    {!data?.data ? <p role={data?.error ? "alert" : "status"}>{data?.error || "Loading history…"}</p> :
      data.data.records.length ? <ul className="hr-records">{data.data.records.map(entry => <li key={entry.id}>
        {kind === "episodes" ? <div><span>Start {entry.starts_on}
          {entry.ends_before && ` · Last employed day ${lastEmployedDay(entry.ends_before)}`}
          {entry.classification && ` · ${readable(entry.classification)}`}</span>
          {canCorrect && entry.ends_before && <button type="button" onClick={event => onSelect(entry, "date", event.currentTarget)}>
            Correct separation date
          </button>}
          {historical && canEditPlacement && entry.starts_on && <button type="button"
            onClick={event => onSelect(entry, "commencement", event.currentTarget)}>
            Correct commencement
          </button>}</div>
          : kind === "placements" ? <div><strong>{entry.department_name} · {entry.job_title}</strong>
            {entry.unit_name && <p>{entry.unit_name}</p>}
            <p>Effective from {entry.effective_on}{entry.ends_before && ` · Ends before ${entry.ends_before}`}</p>
            {historical && canEditPlacement && entry.episode_id && <button type="button"
              onClick={event => onSelect(entry, "placement", event.currentTarget)}>
              Correct placement
            </button>}</div>
            : kind === "corrections" ? <div><strong>Separation date corrected</strong>
              <p>{entry.previous_ends_before} → {entry.corrected_ends_before}</p>
              <p>{entry.reason}</p>
              <p>Actor #{entry.actor_id} · {entry.recorded_at && new Date(entry.recorded_at).toLocaleString()}</p>
            </div> : kind === "historical_corrections" ? <div><strong>{readable(entry.kind || "")} correction</strong>
              <p>Original: {correctionValues(entry.original)}</p><p>Corrected: {correctionValues(entry.corrected)}</p>
              <p>{entry.reason}</p>
              <p>Actor #{entry.actor_id} · {entry.recorded_at && new Date(entry.recorded_at).toLocaleString()}</p>
            </div> : <div><strong>{readable(entry.operation || "")}</strong>
              <p>Effective {entry.effective_on} · Recorded {entry.recorded_at && new Date(entry.recorded_at).toLocaleString()}</p>
              {(entry.actor_id || entry.separation_category) && <p>
                {[entry.actor_id && `Actor #${entry.actor_id}`,
                  entry.separation_category && readable(entry.separation_category)].filter(Boolean).join(" · ")}
              </p>}
              {entry.justification && <p>{entry.justification}</p>}
              {historical && entry.operation === "separated" && entry.actor_id &&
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
  const [unit, setUnit] = useState(String(entry.unit_id ?? ""));
  const [unitPages, setUnitPages] = useState([0]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const units = useResource<Page<Choice & { is_active: boolean }>>(department && kind !== "category"
    ? `/hr/organization/units?department_id=${department}&limit=50&cursor=${unitPages.at(-1)}` : null);
  const heading = { commencement: "Correct commencement", placement: "Correct placement",
    category: "Correct separation category" }[kind];
  const episode = entry.episode_id ?? entry.id;
  const suffix = kind === "placement" ? `placements/${entry.id}/correction`
    : kind === "commencement" ? "commencement-correction" : "separation-category-correction";
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const fields = new FormData(event.currentTarget);
    if (busy || !window.confirm("Save this correction and retain the original values in history?")) return;
    setBusy(true);
    setError("");
    try {
      await request(`${path}/${episode}/${suffix}`, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ version, reason: fields.get("reason"),
          ...(kind === "category" ? { category: fields.get("category") } : {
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
  return <form className="hr-panel hr-fields" onSubmit={submit}>
    <h3 ref={focusHeading} tabIndex={-1}>{heading}</h3>
    {kind === "category" ? <label>Corrected separation category<select name="category" required defaultValue="">
      <option value="">Select category</option>
      {categories.map(item => <option key={item} value={item}>{readable(item)}</option>)}
    </select></label> : <>
      <label>{kind === "commencement" ? "Corrected commencement date" : "Corrected placement date"}
        <input name="date" type="date" required defaultValue={entry.effective_on} /></label>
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
      <label>Placement job title<select name="title" required defaultValue={entry.job_title_id ?? ""}>
        <option value="">Select job title</option>{titles.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}
      </select></label>
      {kind === "commencement" && <>
        <label>Initial placement effective date<input name="placement_date" type="date" required /></label>
        <label><input name="confirmed" type="checkbox" required /> I verified the initial organizational placement.</label>
      </>}
    </>}
    <label>Correction reason<textarea name="reason" required maxLength={500} /></label>
    {error && <p role="alert">{error}</p>}
    <button disabled={busy}>Save historical correction</button>
    <button type="button" disabled={busy} onClick={onCancel}>Cancel</button>
  </form>;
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
  return <form className="hr-panel hr-fields" onSubmit={submit}>
    <h3 ref={focusHeading} tabIndex={-1}>Correct separation date</h3>
    <p>Recorded first day no longer employed: {entry.ends_before}</p>
    <label>Correct first day no longer employed<input name="date" type="date" required /></label>
    <label>Correction reason<textarea name="reason" required maxLength={500} /></label>
    {error && <p role="alert">{error}</p>}
    <button disabled={busy}>Save correction</button>
    <button type="button" disabled={busy} onClick={onCancel}>Cancel</button>
  </form>;
}

function EmploymentForm({ action, summary, departments, titles, path, onSaved, onInvalidated }: {
  action: Action; summary: Summary; departments: Choice[]; titles: Choice[]; path: string;
  onSaved: () => void; onInvalidated: Invalidated;
}) {
  const [department, setDepartment] = useState(String(summary.placement?.department_id ?? ""));
  const [unit, setUnit] = useState(action === "move" ? String(summary.placement?.unit_id ?? "") : "");
  const [unitPages, setUnitPages] = useState([0]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const notice = action === "resignation-notice";
  const ending = action === "separate" || notice;
  const units = useResource<Page<Choice & { is_active: boolean }>>(department && !ending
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
    const description = ending ? "This records the separation date. Account access and project assignments stay in place."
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
      handleFailure(failure, onInvalidated, setError);
    } finally {
      setBusy(false);
    }
  }

  return <form className="hr-panel hr-fields" onSubmit={submit}>
    <h3>{actions[action]}</h3>
    {action === "move" && current && <p>Current placement: {current.department_name} · {current.unit_name || "No unit"} · {current.job_title}</p>}
    {ending && <p>Account access and assignments are unchanged. Review access with Administration and coordinate any staffing follow-up.</p>}
    {notice && <label>Notice received on<input name="received" type="date" required max={summary.as_of} /></label>}
    <label>{ending ? "First day no longer employed" : "Effective date"}
      <input name="date" type="date" required min={action === "commence" ? undefined : action === "rehire"
        ? summary.episode?.ends_before ?? undefined : summary.as_of} /></label>
    {ending ? <>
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
    <button className="hr-primary" disabled={busy}>{busy ? "Saving…" : actions[action]}</button>
  </form>;
}

export default function EmploymentLifecycle({ id, departments, titles, context, onScopeLost, organizationError, retryOrganization }: {
  id: string; departments?: Choice[]; titles?: Choice[]; context?: ExceptionKind; onScopeLost?: () => void;
  organizationError?: string; retryOrganization?: () => void;
}) {
  const path = `/hr/personnel/${encodeURIComponent(id)}/employment`;
  const [revision, setRevision] = useState(0);
  const [action, setAction] = useState<Action>();
  const [selection, setSelection] = useState<{
    entry: Entry; kind: HistoricalKind | "date"; version: string; trigger: HTMLButtonElement;
  }>();
  const [notice, setNotice] = useState("");
  const [reconciling, setReconciling] = useState(false);
  const [reconciliationError, setReconciliationError] = useState("");
  const result = useResource<Summary>(path, revision);
  const summary = result?.data;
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
    currentSelection?.trigger.focus();
    setSelection(undefined);
  }
  const available: Action[] = summary?.status === "pre_employment" ? ["commence"]
    : summary?.status === "separated" ? ["rehire"] : summary?.status === "active" ? ["move", "separate"]
      : summary?.status === "separation_scheduled" ? ["move"] : [];
  if (summary?.status === "active" && summary.resignation_notice_available) available.push("resignation-notice");
  const actionsAvailable = available.filter(item => canEditPlacement || item === "separate" || item === "resignation-notice");
  const initialKind: History = context === "history_corrected"
    ? summary?.historical_corrections_available ? "historical_corrections"
      : summary?.date_corrections_available ? "corrections" : "events"
    : "episodes";

  async function reconcile() {
    if (!summary?.can_reconcile || reconciling || !window.confirm(
      "Confirm you verified the employment dates. Staffing and Performance will use HR employment from now on.",
    )) return;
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
      {context && <p>Review context: {exceptionLabels[context]}</p>}
      {organizationError && <p role="alert">Organization choices unavailable. {organizationError}{" "}
        <button type="button" onClick={retryOrganization}>Retry organization</button></p>}
      {reconciliationError && <p role="alert">{reconciliationError}</p>}
      {notice && <p role="status">{notice}</p>}
      {result?.error && status !== 404 && <button type="button" onClick={() => refresh()}>Retry employment</button>}
      {!summary ? <p role={result?.error ? "alert" : "status"}>{result?.error || "Loading employment…"}</p> : <>
        <p><strong>{employmentStatuses[summary.status]}</strong> · As of {summary.as_of}</p>
        {summary.employee_number && <p>Employee number: <strong>{summary.employee_number}</strong></p>}
        {summary.employment_authority && <p>Employment source: {
          summary.employment_authority === "hr" ? "Verified HR employment" : "Legacy employment record"
        }</p>}
        {summary.legacy_employment_conflict && <p>The legacy status differs from verified HR employment. Review the discrepancy.</p>}
        {summary.episode && <p>{summary.episode.starts_on && `Start ${summary.episode.starts_on}`}
          {summary.episode.ends_before && ` · First day no longer employed ${summary.episode.ends_before}`}
          {summary.episode.classification && ` · ${readable(summary.episode.classification)}`}</p>}
        {summary.placement && <p>{summary.status === "scheduled" ? "Scheduled placement" :
          summary.status === "separated" ? "Last placement" : "Current placement"}: {summary.placement.department_name}
          {" · "}{summary.placement.job_title}{summary.placement.unit_name && ` · ${summary.placement.unit_name}`}</p>}
        {summary.account_followup && <p>Administrator follow-up: review linked account access.</p>}
        {summary.notice_received_on && <p>Resignation notice received {summary.notice_received_on}.</p>}
        {summary.offboarding_pending != null && <p>Project handovers: {summary.offboarding_pending} pending,
          {" "}{summary.offboarding_complete} complete. Open assignments: {summary.offboarding_open_assignments}.</p>}
        {summary.staffing_followup && <p>Staffing follow-up: review potentially overlapping project assignments with the responsible manager.</p>}
        <div className="hr-actions">
          {summary.can_reconcile && <button type="button" onClick={reconcile} disabled={reconciling}>
            Confirm HR employment authority
          </button>}
          {actionsAvailable.map(item => <button key={item} type="button" aria-pressed={action === item}
            onClick={() => { setSelection(undefined); setAction(item); }}>{actions[item]}</button>)}
          <button type="button" onClick={() => refresh()}>Refresh employment</button>
        </div>
      </>}
    </section>
    {summary && action && actionsAvailable.includes(action) && <EmploymentForm key={action} action={action} summary={summary}
      departments={departments ?? []} titles={titles ?? []} path={path} onInvalidated={invalidated} onSaved={() => {
        setNotice("Employment change saved."); refresh();
      }} />}
    {summary && <HistoryView key={`history-${revision}`} path={path} initialKind={initialKind}
      canCorrect={Boolean(summary.date_corrections_available)} canEditPlacement={canEditPlacement}
      historical={Boolean(summary.historical_corrections_available)} onScopeLost={onScopeLost}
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
      (currentSelection.kind === "category" || canEditPlacement) &&
      <HistoricalCorrectionForm key={`${currentSelection.kind}-${currentSelection.entry.id}`}
        entry={currentSelection.entry} kind={currentSelection.kind} version={currentSelection.version}
        path={path} departments={departments ?? []} titles={titles ?? []}
        onCancel={cancelCorrection} onInvalidated={invalidated} onSaved={() => {
          setNotice("Historical correction saved."); refresh();
        }} />}
  </>;
}
