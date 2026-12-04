import { useEffect, useId, useRef, useState, type FormEvent } from "react";
import { authFetch } from "../../api/authFetch";
import "./PerformanceWorkspace.css";

type Track = "employee" | "manager" | "project";
type Rating = number | null;
type Criterion = { key: string; label: string; weight: number };
type Assessment = { criteria: Record<string, { rating?: Rating; evidence?: string }>; comments?: string; development?: string };
type Summary = {
  id: number; track: Track; period_key: string; period_start: string; period_end: string;
  subject_name: string; project_name: string | null; status: string; mine: boolean;
  final_score: string | number | null; supersedes_id: number | null; late?: boolean | null;
  version: number; discardable?: boolean;
};
type Evaluation = Summary & {
  can_review: boolean; criteria: Criterion[]; reviewer_name: string;
  employment_review_required?: boolean;
  annual_wait_until: string | null;
  overdue?: boolean;
  today?: string;
  submission_deadline?: string | null;
  submission?: { late: boolean; original_deadline: string; submitted_at: string } | null;
  schedule?: Record<string, [string, string]> | null;
  in_window_actions?: string[] | null;
  reviewer_authority: string; self_assessment: Assessment | null;
  review: { ratings: Record<string, Rating>; reasons: Record<string, string>; comments: string; development?: string } | null;
  response: string | null; final_decision: string | null;
  discussion: { kind: string; completed: boolean; scheduled_at?: string; meeting_url?: string; notes: string } | null;
  audit: { action: string; actor_id: number; occurred_at: string; details: {
    reason?: string; discussion?: { kind: string; notes: string } | null; previous_waiver_reason?: string;
  } }[];
};
type Options = {
  today: string; tracks: Track[]; admin: boolean;
  projects: { id: number; name: string; post_project: boolean }[];
  assignments: { id: number; name: string }[];
  quarterly_assignments?: { id: number; name: string }[];
  periods: { key: string; calendar?: "fiscal"; year: number; quarter: number; individual: boolean; individual_tracks?: Track[]; project_ids: number[];
    closes_on?: string; submission_deadline?: string }[];
  employment_warning: string | null;
};
type Cycle = { cycle_key: string; is_open: boolean; reason: string; occurred_at: string; actor_id: number };

async function request<T>(path: string, method?: string, body?: object, signal?: AbortSignal): Promise<T> {
  const response = await authFetch(`/performance${path}`, {
    method, signal, ...(body && { headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }),
  });
  if (response.status === 204) return undefined as T;
  const data = await response.json().catch(() => null);
  if (!response.ok) {
    const detail = data?.detail;
    throw new Error(typeof detail === "string" ? detail : detail?.[0]?.msg ?? "The evaluation request could not be completed.");
  }
  return data as T;
}

const title = (value: string) => value.replaceAll("_", " ").toLowerCase().replace(/^./, first => first.toUpperCase());
const reviewerAuthorityLabels: Record<string, string> = {
  designated_reviewer: "Administrator-designated reviewer",
  reporting_manager: "Reporting manager",
  project_manager: "Project manager",
  line_manager: "Line manager",
  area_head: "Area Head of Delivery",
};
const periodName = (key: string) => {
  if (key.startsWith("FY")) {
    const [year, quarter, assignment] = key.split("-");
    return `${year} ${quarter === "Q4" ? "annual (Q4)" : quarter}${assignment ? " ? Project contribution" : ""}`;
  }
  return key.endsWith("-Q4") ? `${key.slice(0, 4)} annual (Q4)` : key.includes("-Q") ? key : "Post-project";
};
const outcome = (rating: Rating | undefined) => rating === null ? "Not applicable" : rating ?? "Unrated";
const inputRating = (value: string) => value === "na" ? null : Number(value);
const ratingValue = (value: Rating | undefined) => value === null ? "na" : value === undefined || value === 0 ? "" : String(value);
const note = (value: string) => value.trim() || undefined;
const daysUntil = (today: string, end: string) => (Date.parse(end) - Date.parse(today)) / 86_400_000;
function closureMessage(today: string, end: string) {
  const days = daysUntil(today, end);
  if (days < 0) return `Cycle closed on ${end} (Asia/Manila).`;
  if (days === 0) return "Cycle closes today (Asia/Manila).";
  return `Cycle closes on ${end} (Asia/Manila), in ${days} ${days === 1 ? "day" : "days"}.`;
}

function ScoreSelect({ label, value, onChange, required }: {
  label: string; value: Rating | undefined; required?: boolean; onChange: (value: Rating) => void;
}) {
  return <label>{label}<select required={required} value={ratingValue(value)} onChange={event => onChange(inputRating(event.target.value))}>
    <option value="">Select a rating</option>
    <option value="1">1 — Does not meet expectations</option>
    <option value="2">2 — Partly meets expectations</option>
    <option value="3">3 — Meets expectations</option>
    <option value="4">4 — Exceeds expectations</option>
    <option value="5">5 — Consistently exceeds expectations</option>
    <option value="na">Not applicable</option>
  </select></label>;
}

function StartForm({ options, submit, busy }: {
  options: Options; submit: (body: object) => void; busy: boolean;
}) {
  const [track, setTrack] = useState<Track>(options.tracks[0]);
  const [mode, setMode] = useState("recurring");
  const [periodKey, setPeriodKey] = useState("");
  const [projectId, setProjectId] = useState("");
  const post = mode === "post";
  const quarterlyAssignment = mode === "assignment";
  const periods = options.periods.filter(item => track === "project"
    ? item.project_ids.includes(Number(projectId))
    : quarterlyAssignment ? item.calendar === "fiscal" : (item.individual_tracks?.includes(track) ?? item.individual));
  const selectedPeriod = periods.find(item => item.key === periodKey);
  const choices = track === "project" ? options.projects.filter(item => post
    ? item.post_project : options.periods.some(period => period.project_ids.includes(item.id)))
    : quarterlyAssignment ? options.quarterly_assignments ?? [] : options.assignments;
  const validSource = !(track === "project" || post || quarterlyAssignment) || choices.some(item => item.id === Number(projectId));
  function start(event: FormEvent) {
    event.preventDefault();
    if (!validSource || (!post && !selectedPeriod)) return;
    submit({ track, post_project: post, ...(!post && { year: selectedPeriod?.year, quarter: selectedPeriod?.quarter, calendar: selectedPeriod?.calendar }),
      ...(track === "project" && { project_id: Number(projectId) }),
      ...(track === "employee" && (post || quarterlyAssignment) && { assignment_id: Number(projectId) }) });
  }
  return <form className="performance-form" onSubmit={start}>
    <h3>Start evaluation</h3>
    <div className="performance-fields">
      <label>Evaluation track<select value={track} onChange={event => {
        setTrack(event.target.value as Track); setMode("recurring"); setProjectId("");
      }}>{options.tracks.map(item => <option key={item} value={item}>{title(item)}</option>)}</select></label>
      {track !== "manager" && <label>Review type<select value={mode} onChange={event => {
        setMode(event.target.value); setProjectId("");
      }}><option value="recurring">Quarterly or annual</option>{track === "employee" && <option value="assignment">Quarterly project contribution</option>}<option value="post">Post-project</option></select></label>}
      {(track === "project" || post || quarterlyAssignment) && <label>{track === "project" ? "Project" : quarterlyAssignment ? "Project assignment" : "Completed assignment"}
        <select aria-label={track === "project" ? "Project" : quarterlyAssignment ? "Project assignment" : "Completed assignment"} required
          value={projectId} onChange={event => setProjectId(event.target.value)}>
          <option value="">Select</option>
          {choices.map(item => (
            <option key={item.id} value={item.id}>{item.name} (#{item.id})</option>
          ))}
        </select></label>}
      {!post && <label>Review period<select value={selectedPeriod?.key ?? ""} required disabled={!periods.length}
        onChange={event => setPeriodKey(event.target.value)}>
        <option value="">Select an open period</option>
        {periods.map(item => <option key={item.key} value={item.key}>{periodName(item.key)}</option>)}
      </select></label>}
    </div>
    {!post && !quarterlyAssignment && track !== "project" && options.employment_warning && <p>{options.employment_warning} Contact your administrator.</p>}
    {!post && !periods.length && (track !== "project" || validSource) && <p>No open review periods are available for this track.</p>}
    {selectedPeriod?.closes_on && <p>{closureMessage(options.today, selectedPeriod.closes_on)}
      {selectedPeriod.submission_deadline && options.today > selectedPeriod.submission_deadline &&
        " Submissions are recorded as late."}</p>}
    {(post || quarterlyAssignment || track === "project") && !choices.length && <p>No eligible {track === "project" ? "projects" : quarterlyAssignment ? "project assignments" : "completed assignments"} have an open review cycle.</p>}
    <button type="submit" disabled={busy || !validSource || (!post && !selectedPeriod)}>Start draft</button>
  </form>;
}

function DiscussionForm({ track, submit, busy, late }: {
  track: Track; submit: (action: string, extra: object) => void; busy: boolean; late: boolean;
}) {
  const [kind, setKind] = useState(track === "project" ? "consultation" : "in_person");
  const [at, setAt] = useState("");
  const [completed, setCompleted] = useState(false);
  const [notes, setNotes] = useState("");
  const [url, setUrl] = useState("");
  return <form className="performance-form" onSubmit={event => {
    event.preventDefault();
    submit("discussion", { discussion: { kind, scheduled_at: kind !== "exception" && at ? new Date(at).toISOString() : null,
      meeting_url: kind === "external_video" ? note(url) : undefined, completed: kind !== "exception" && completed, notes } });
  }}>
    <h3>{track === "project" ? "Line Manager consultation" : "One-on-one discussion"}</h3>
    <div className="performance-fields">
      {(track === "employee" || late) && <label>Discussion type<select value={kind} onChange={event => setKind(event.target.value)}>
        {track === "project" ? <option value="consultation">Consultation</option>
          : <><option value="in_person">In person</option><option value="external_video">External video</option></>}
        <option value="exception">No one-on-one meeting required</option>
      </select></label>}
      {kind !== "exception" && <label>Meeting time (your local time)<input type="datetime-local" value={at}
        onChange={event => setAt(event.target.value)} /></label>}
      {kind === "external_video" && <label>External meeting link<input type="url" value={url} onChange={event => setUrl(event.target.value)} /></label>}
      {kind !== "exception" && <label className="performance-checkbox">
        <input type="checkbox" checked={completed} onChange={event => setCompleted(event.target.checked)} /> Completed
      </label>}
    </div>
    <label>{kind === "exception" ? "Waiver reason" : "Discussion notes"}<textarea required maxLength={4000} value={notes}
      onChange={event => setNotes(event.target.value)} /></label>
    <button disabled={busy} type="submit">Record discussion</button>
  </form>;
}

function EvaluationForm({ record, submit, busy }: {
  record: Evaluation; submit: (action: string, body?: object) => void; busy: boolean;
}) {
  const [criteria, setCriteria] = useState(record.self_assessment?.criteria ?? {});
  const [ratings, setRatings] = useState<Record<string, Rating | undefined>>(record.review?.ratings ??
    Object.fromEntries(Object.entries(criteria).map(([key, item]) => [key, item.rating])));
  const [reasons, setReasons] = useState<Record<string, string>>(record.review?.reasons ?? {});
  const [comments, setComments] = useState((record.mine ? record.self_assessment?.comments : record.review?.comments) ?? "");
  const [development, setDevelopment] = useState((record.mine ? record.self_assessment?.development : record.review?.development) ?? "");
  const [editingReview, setEditingReview] = useState(false);
  const [message, setMessage] = useState("");
  const available = (action: string) => record.in_window_actions?.includes(action) ?? true;
  const late = record.submission?.late ?? false;
  const needsCounterremarks = late && record.track !== "manager" && !record.response;
  const discussed = record.discussion?.completed || record.discussion?.kind === "exception";
  const canRespond = record.mine && available("respond") && (needsCounterremarks
    ? discussed && ["ADJUSTMENT_PENDING_RESPONSE", "FINAL_REVIEW"].includes(record.status)
    : record.status === "ADJUSTMENT_PENDING_RESPONSE");
  const author = record.mine && record.status === "DRAFT" && available("save");
  const reviewer = record.can_review && available("review") && (record.status === "UNDER_REVIEW" || (record.status === "FINAL_REVIEW" && editingReview));
  const self = record.self_assessment;
  const requireComments = author || reviewer;
  const assessment = () => ({ criteria, comments, development: note(development) });
  return <article className="performance-detail" aria-busy={busy}>
    {record.employment_review_required && <p role="status">
      This evaluation period needs review against verified employment dates. The existing evaluation is retained.
    </p>}
    <h3>{record.project_name ?? record.subject_name} · {periodName(record.period_key)}</h3>
    <p>{record.period_start} to {record.period_end} · {title(record.status)}</p>
    {late && record.submission && <p><strong>Submitted late.</strong> Original deadline {record.submission.original_deadline}.
      {" Submitted "}{new Date(record.submission.submitted_at).toLocaleString(undefined, { timeZone: "Asia/Manila" })} (Asia/Manila).</p>}
    {record.today && record.schedule?.closure && record.status !== "FINALIZED_LOCKED" &&
      <p>{closureMessage(record.today, record.schedule.closure[1])}</p>}
    {author && record.today && record.submission_deadline && record.today > record.submission_deadline &&
      <p>The original submission deadline was {record.submission_deadline}. Submitting now will be recorded as late.</p>}
    {late && record.status !== "FINALIZED_LOCKED" && <p>{
      record.status === "DRAFT" ? "Next: Submit the revised self-assessment."
        : !record.review ? "Next: Assigned reviewer assesses the submission."
          : record.track !== "manager" && !discussed ? "Next: Record the required discussion or waiver."
            : needsCounterremarks ? "Next: The author records counterremarks or acknowledges the review."
              : "Next: The assigned reviewer records final approval."
    }</p>}
    <p>{reviewerAuthorityLabels[record.reviewer_authority] ?? title(record.reviewer_authority)} · {record.reviewer_name}</p>
    {record.schedule && <details><summary>Fiscal review schedule</summary><ul>{Object.entries(record.schedule).map(([phase, [start, end]]) =>
      <li key={phase}>{title(phase)} ? {start} to {end}</li>)}</ul></details>}
    {record.overdue && <p>This evaluation is overdue and remains unfinished.</p>}
    {record.schedule && !record.in_window_actions?.length && record.status !== "FINALIZED_LOCKED" && <p>No scheduled review actions are open for this evaluation.</p>}
    {!record.schedule && record.period_key.endsWith("-Q4") &&
      <p>Assess the full review year using documented work and prior quarterly evidence. Use the applicable project period for a partial-year project.</p>}
    {record.annual_wait_until && <p>Annual submission and finalization open after {record.annual_wait_until}, unless a performance administrator approves an exception.</p>}
    {record.supersedes_id && <p>Amendment to evaluation #{record.supersedes_id}</p>}
    {record.final_score !== null && <p><strong>Final score {record.final_score} / 5</strong></p>}
    <form className="performance-form" onSubmit={event => {
      event.preventDefault();
      if (author) submit("submit", { assessment: assessment() });
      if (reviewer) submit("review", { review: { ratings, reasons: Object.fromEntries(Object.entries(reasons).filter(
        ([, value]) => value.trim())), comments, development: note(development) } });
    }}>
      {record.criteria.map(item => {
        const value = criteria[item.key];
        const changed = reviewer && ratings[item.key] !== value?.rating;
        return <fieldset key={item.key} disabled={busy}>
          <legend>{item.label} · {item.weight}%</legend>
          {author ? <>
            <ScoreSelect label="Self-rating" value={value?.rating} required onChange={rating => setCriteria({
              ...criteria, [item.key]: { rating, evidence: value?.evidence ?? "" },
            })} />
            <label>Evidence, accomplishments, or N/A justification<textarea required maxLength={4000}
              value={value?.evidence ?? ""} onChange={event => setCriteria({
                ...criteria, [item.key]: { rating: value?.rating, evidence: event.target.value },
              })} /></label>
          </> : value && <><p>Self-rating · {outcome(value.rating)}</p><p>{value.evidence}</p></>}
          {reviewer && <ScoreSelect label="Reviewer rating" value={ratings[item.key]} required
            onChange={rating => setRatings({ ...ratings, [item.key]: rating })} />}
          {changed && <label>Adjustment justification<textarea required maxLength={4000}
            value={reasons[item.key] ?? ""} onChange={event => setReasons({ ...reasons, [item.key]: event.target.value })} /></label>}
          {record.review && <p>Reviewer rating · {outcome(record.review.ratings[item.key])}
            {record.review.reasons[item.key] && ` · ${record.review.reasons[item.key]}`}</p>}
        </fieldset>;
      })}
      {self && !author && <p>Assessment comments · {self.comments}{self.development && ` · Development: ${self.development}`}</p>}
      {requireComments && <>
        <label>Overall comments<textarea required disabled={busy} maxLength={4000} value={comments} onChange={event => setComments(event.target.value)} /></label>
        <label>Development recommendations<textarea disabled={busy} maxLength={4000} value={development} onChange={event => setDevelopment(event.target.value)} /></label>
        <div className="performance-actions">
          {author && <button type="button" disabled={busy} onClick={() => submit("save", { assessment: assessment() })}>Save draft</button>}
          <button type="submit" disabled={busy || (author && Boolean(record.annual_wait_until))}>{author ? "Submit assessment" : "Submit reviewer ratings"}</button>
        </div>
      </>}
    </form>
    {record.review && <p>Reviewer comments · {record.review.comments}{record.review.development && ` · Development: ${record.review.development}`}</p>}
    {record.discussion?.kind === "exception" && <p>No one-on-one meeting required · {record.discussion.notes}</p>}
    {record.discussion && record.discussion.kind !== "exception" && <p>Discussion · {title(record.discussion.kind)}{record.discussion.completed && " · Completed"}
      {record.discussion.scheduled_at && ` · ${new Date(record.discussion.scheduled_at).toLocaleString()}`}
      {record.discussion.meeting_url && <> · <a href={record.discussion.meeting_url} target="_blank" rel="noreferrer">Open meeting link</a></>}
      {" · "}{record.discussion.notes}</p>}
    {record.track === "employee" && !record.discussion && !author && <p>No discussion has been recorded.</p>}
    {record.response && <p>Author response · {record.response}</p>}
    {record.final_decision && <p>Final decision · {record.final_decision}</p>}
    {record.can_review && available("discussion") && record.track !== "manager" &&
      ["UNDER_REVIEW", "ADJUSTMENT_PENDING_RESPONSE", "FINAL_REVIEW"].includes(record.status) &&
      <DiscussionForm track={record.track} submit={submit} busy={busy} late={late} />}
    {record.can_review && available("begin_review") && record.status === "SUBMITTED" &&
      <button type="button" disabled={busy} onClick={() => submit("begin_review")}>Begin review</button>}
    {(canRespond ||
      (record.can_review && ["SUBMITTED", "UNDER_REVIEW", "FINAL_REVIEW", "FINALIZED_LOCKED"].includes(record.status))) && <div className="performance-form">
      <label>Comments for the next action<textarea disabled={busy} maxLength={4000} value={message}
        onChange={event => setMessage(event.target.value)} /></label>
      <div className="performance-actions">
        {canRespond &&
          <button type="button" disabled={busy || !note(message)} onClick={() => submit("respond", { note: message })}>
            {late ? "Record counterremarks or acknowledgment" : "Respond to adjustments"}
          </button>}
        {record.can_review && available("return") && ["SUBMITTED", "UNDER_REVIEW"].includes(record.status) &&
          <button type="button" disabled={busy || !note(message)} onClick={() => submit("return", { note: message })}>Return for revision</button>}
        {record.can_review && available("finalize") && record.status === "FINAL_REVIEW" &&
          <button type="button" disabled={busy || !note(message) || editingReview || Boolean(record.annual_wait_until) || needsCounterremarks}
            onClick={() => submit("finalize", { note: message })}>Finalize and lock</button>}
        {record.can_review && available("review") && record.status === "FINAL_REVIEW" &&
          <button type="button" disabled={busy} onClick={() => setEditingReview(value => !value)}>
            {editingReview ? "Cancel rating revision" : "Revise reviewer ratings"}
          </button>}
        {record.can_review && available("amend") && record.status === "FINALIZED_LOCKED" &&
          <button type="button" disabled={busy || !note(message)} onClick={() => submit("amend", { note: message })}>Start amendment</button>}
      </div>
    </div>}
    <details><summary>Review history</summary>
      <ol>{record.audit.map((event, index) => {
        const waiver = event.details.discussion?.kind === "exception" ? event.details.discussion.notes : null;
        const previous = event.details.previous_waiver_reason;
        const label = waiver ? previous ? "One-on-one waiver revised" : "One-on-one waived"
          : previous ? "One-on-one waiver withdrawn" : title(event.action);
        return <li key={index}>{label} · {new Date(event.occurred_at).toLocaleString()}
          {(waiver || previous) && ` · Employee #${event.actor_id}`}
          {waiver && ` · ${waiver}`}
          {previous && ` · Previous waiver reason: ${previous}`}
          {event.details.reason && ` · ${event.details.reason}`}</li>;
      })}</ol>
    </details>
  </article>;
}

function CycleAdministration({ today, busy, run, notify, refreshOptions }: {
  today: string; busy: boolean; run: (operation: () => Promise<void>) => Promise<void>;
  notify: (message: string) => void; refreshOptions: () => Promise<void>;
}) {
  const [scope, setScope] = useState("recurring");
  const [year, setYear] = useState(today.slice(0, 4));
  const [quarter, setQuarter] = useState(String(Math.ceil(Number(today.slice(5, 7)) / 3)));
  const [project, setProject] = useState("");
  const [reason, setReason] = useState("");
  const [cycles, setCycles] = useState<Cycle[]>();
  const [evaluation, setEvaluation] = useState("");
  const [exception, setException] = useState("");
  const [phase, setPhase] = useState("self_evaluation");
  const [until, setUntil] = useState("");
  const [fiscalId, setFiscalId] = useState("");
  const [fiscalReason, setFiscalReason] = useState("");
  const loadCycles = async () => setCycles(await request<Cycle[]>("/administration/cycles"));
  const key = scope === "recurring" ? `${year}-Q${quarter}` : `project-${project}`;
  const isOpen = cycles?.some(cycle => cycle.cycle_key === key && cycle.is_open);
  const validCycle = scope === "recurring" ? Number(year) >= 2000 && Number(year) <= 2200
    && new Date(Date.UTC(Number(year), (Number(quarter) - 1) * 3, 1)).toISOString().slice(0, 10) <= today
    : Number(project) > 0;
  function changeCycle(open: boolean) {
    void run(async () => {
      await request("/administration/cycles", "PUT", {
        ...(scope === "recurring" ? { year: Number(year), quarter: Number(quarter) } : { project_id: Number(project) }),
        is_open: open, reason,
      });
      setReason("");
      await Promise.all([refreshOptions(), loadCycles()]);
      notify(open ? "Review cycle opened." : "Review cycle closed.");
    });
  }
  return <>
    <form className="performance-form" onSubmit={event => event.preventDefault()}>
      <h3>Legacy and post-project review cycles</h3>
      <p>Fiscal quarters open automatically. These controls apply to legacy and post-project cycles.</p>
      <label>Cycle type<select value={scope} onChange={event => setScope(event.target.value)}>
        <option value="recurring">Quarterly or annual</option><option value="project">Post-project</option>
      </select></label>
      {scope === "recurring" ? <div className="performance-fields">
        <label>Cycle year<input type="number" min={2000} max={2200} value={year} onChange={event => setYear(event.target.value)} /></label>
        <label>Cycle quarter<select value={quarter} onChange={event => setQuarter(event.target.value)}>
          <option value="1">Q1</option><option value="2">Q2</option><option value="3">Q3</option><option value="4">Q4 · Annual</option>
        </select></label>
      </div> : <label>Cycle project ID<input type="number" min={1} value={project} onChange={event => setProject(event.target.value)} /></label>}
      <label>Cycle change reason<textarea required maxLength={4000} value={reason} onChange={event => setReason(event.target.value)} /></label>
      <div className="performance-actions">
        <button type="button" disabled={busy || !validCycle || !note(reason) || isOpen} onClick={() => changeCycle(true)}>Open cycle</button>
        <button type="button" disabled={busy || !validCycle || !note(reason) || isOpen === false} onClick={() => changeCycle(false)}>Close cycle</button>
        <button type="button" disabled={busy} onClick={() => void run(loadCycles)}>Load cycle status</button>
      </div>
      {cycles && (cycles.length ? <ul>{cycles.map(cycle => <li key={cycle.cycle_key}>
        {cycle.cycle_key.startsWith("project-") ? `Post-project #${cycle.cycle_key.slice(8)}` : periodName(cycle.cycle_key)}
        {cycle.is_open ? " · Open" : " · Closed"} · {cycle.reason}
      </li>)}</ul> : <p>No review cycles have been opened.</p>)}
    </form>
    <form className="performance-form" onSubmit={event => {
      event.preventDefault();
      void run(async () => {
        await request(`/administration/evaluations/${Number(evaluation)}/early-annual-approval`, "POST", { reason: exception });
        setException("");
        notify("Early annual review exception recorded.");
      });
    }}>
      <h3>Early annual review exception</h3>
      <label>Annual evaluation ID<input required type="number" min={1} value={evaluation} onChange={event => setEvaluation(event.target.value)} /></label>
      <label>Exception reason<textarea required maxLength={4000} value={exception} onChange={event => setException(event.target.value)} /></label>
      <button type="submit" disabled={busy || !note(exception)}>Approve early annual review</button>
    </form>
    <form className="performance-form" onSubmit={event => {
      event.preventDefault();
      void run(async () => {
        await request(`/administration/evaluations/${Number(fiscalId)}/fiscal-deadline-exception`, "POST",
          { phase, until, reason: fiscalReason });
        setFiscalReason("");
        notify("Fiscal deadline exception recorded.");
      });
    }}>
      <h3>Fiscal deadline exception</h3>
      <label>Fiscal evaluation ID<input required type="number" min={1} value={fiscalId} onChange={event => setFiscalId(event.target.value)} /></label>
      <label>Review phase<select value={phase} onChange={event => setPhase(event.target.value)}>
        <option value="self_evaluation">Self-evaluation</option><option value="discussion">Discussion</option>
        <option value="counterremarks">Counterremarks and approval</option>
      </select></label>
      <label>Revised deadline<input required type="date" min={today} value={until} onChange={event => setUntil(event.target.value)} /></label>
      <label>Fiscal exception reason<textarea required maxLength={4000} value={fiscalReason} onChange={event => setFiscalReason(event.target.value)} /></label>
      <button type="submit" disabled={busy || !note(fiscalReason)}>Extend deadline</button>
    </form>
  </>;
}

function Administration({ run, busy, notify, today, refreshOptions }: {
  run: (operation: () => Promise<void>) => Promise<void>; busy: boolean; notify: (message: string) => void;
  today: string; refreshOptions: () => Promise<void>;
}) {
  const [scope, setScope] = useState("projects");
  const [subject, setSubject] = useState("");
  const [reviewer, setReviewer] = useState("");
  const [evaluationId, setEvaluationId] = useState("");
  const [replacement, setReplacement] = useState("");
  const [reason, setReason] = useState("");
  const [track, setTrack] = useState<Track>("employee");
  const [template, setTemplate] = useState<{ version: number; criteria: Criterion[] }>();
  const total = template?.criteria.reduce((sum, row) => sum + row.weight, 0);
  return <details><summary>Performance administration</summary>
    <CycleAdministration today={today} busy={busy} run={run} notify={notify} refreshOptions={refreshOptions} />
    <form className="performance-form" onSubmit={event => {
      event.preventDefault();
      void run(async () => {
        await request(`/administration/${scope}/${Number(subject)}/reviewer`, "PUT", { reviewer_id: Number(reviewer) });
        notify("Reviewer designation saved.");
      });
    }}>
      <label>Reviewer scope<select value={scope} onChange={event => { setScope(event.target.value); setSubject(""); }}>
        <option value="projects">Project · Area Head of Delivery</option><option value="individuals">Individual · Quarterly reviewer</option>
      </select></label>
      <label>{scope === "projects" ? "Project ID" : "Assessment author employee ID"}<input type="number" min={1} required value={subject}
        onChange={event => setSubject(event.target.value)} /></label>
      <label>Reviewer employee ID<input type="number" min={1} required value={reviewer} onChange={event => setReviewer(event.target.value)} /></label>
      <button type="submit" disabled={busy}>Designate reviewer</button>
    </form>
    <form className="performance-form" onSubmit={event => {
      event.preventDefault();
      void run(async () => {
        const id = Number(evaluationId);
        const metadata = await request<{ version: number }>(`/administration/evaluations/${id}/metadata`);
        await request(`/${id}/actions`, "POST", { action: "reassign", version: metadata.version,
          reviewer_id: Number(replacement), note: reason });
        notify("Reviewer reassigned. Previous decisions are recorded in the evaluation history.");
      });
    }}>
      <h3>Reassign an open evaluation</h3>
      <label>Evaluation ID<input required type="number" min={1} value={evaluationId} onChange={event => setEvaluationId(event.target.value)} /></label>
      <label>Replacement reviewer employee ID<input required type="number" min={1} value={replacement}
        onChange={event => setReplacement(event.target.value)} /></label>
      <label>Reassignment reason<textarea required maxLength={4000} value={reason} onChange={event => setReason(event.target.value)} /></label>
      <button type="submit" disabled={busy}>Reassign open evaluation</button>
    </form>
    <form className="performance-form" onSubmit={event => {
      event.preventDefault();
      if (!template) return;
      void run(async () => {
        const result = await request<{ version: number }>(`/administration/templates/${track}`, "POST", { criteria: template.criteria });
        setTemplate({ ...template, version: result.version });
        notify(`Published template version ${result.version}.`);
      });
    }}>
      <h3>Evaluation templates</h3>
      <label>Template track<select value={track} onChange={event => { setTemplate(undefined); setTrack(event.target.value as Track); }}>
        {(["employee", "manager", "project"] as const).map(value => <option key={value} value={value}>{title(value)}</option>)}
      </select></label>
      <button type="button" disabled={busy} onClick={() => void run(async () => {
        setTemplate(await request(`/administration/templates/${track}`));
      })}>Load current template</button>
      {template && <>
        <p>Current version {template.version}. Weight total {total}%.</p>
        {template.criteria.map((item, index) => {
          const update = (values: Partial<Criterion>) => setTemplate({
            ...template, criteria: template.criteria.map((criterion, position) => position === index ? { ...criterion, ...values } : criterion),
          });
          return <fieldset key={index}>
            <legend>Criterion {index + 1}</legend>
            <div className="performance-fields">
              <label>Key<input required pattern="[a-z][a-z0-9_]{0,39}" value={item.key} onChange={event => update({ key: event.target.value })} /></label>
              <label>Label<input required value={item.label} maxLength={200} onChange={event => update({ label: event.target.value })} /></label>
              <label>Weight<input required type="number" min={1} max={100} value={item.weight}
                onChange={event => update({ weight: Number(event.target.value) })} /></label>
            </div>
            <button type="button" disabled={template.criteria.length === 1} onClick={() => setTemplate({
              ...template, criteria: template.criteria.filter((_, position) => position !== index),
            })}>Remove criterion</button>
          </fieldset>;
        })}
        <div className="performance-actions">
          <button type="button" disabled={template.criteria.length >= 20} onClick={() => setTemplate({
            ...template, criteria: [...template.criteria, { key: "", label: "", weight: 1 }],
          })}>Add criterion</button>
          <button type="submit" disabled={busy || total !== 100}>Publish new version</button>
        </div>
      </>}
    </form>
  </details>;
}

function DiscardConfirmation({ item, cancel, confirm }: {
  item: Summary; cancel: () => void; confirm: () => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const cancelButton = useRef<HTMLButtonElement>(null);
  const heading = useId();
  const description = useId();
  useEffect(() => {
    const element = dialog.current;
    const trigger = document.activeElement;
    if (element && !element.open) {
      if (typeof element.showModal === "function") element.showModal();
      else element.open = true;
      cancelButton.current?.focus();
    }
    return () => {
      if (element?.open && typeof element.close === "function") element.close();
      if (trigger instanceof HTMLElement && trigger.isConnected) trigger.focus();
    };
  }, []);
  return <dialog ref={dialog} className="performance-discard-dialog" aria-labelledby={heading} aria-describedby={description}
    onCancel={event => { event.preventDefault(); cancel(); }}>
    <h3 id={heading}>Discard draft?</h3>
    <p id={description}>{periodName(item.period_key)} · Draft #{item.id}. You will no longer be able to edit or submit this draft.</p>
    <div className="performance-actions">
      <button type="button" ref={cancelButton} onClick={cancel}>Cancel</button>
      <button type="button" className="performance-danger" onClick={confirm}>Discard draft</button>
    </div>
  </dialog>;
}

export default function PerformanceWorkspace() {
  const [options, setOptions] = useState<Options>();
  const [summaries, setSummaries] = useState<Summary[]>();
  const [record, setRecord] = useState<Evaluation>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const [retry, setRetry] = useState(0);
  const [discardTarget, setDiscardTarget] = useState<Summary>();
  const discarding = useRef(false);
  const myEvaluationsHeading = useRef<HTMLHeadingElement>(null);
  const reportError = (failure: unknown) => setError(failure instanceof Error ? failure.message : "An evaluation request failed.");
  useEffect(() => {
    const controller = new AbortController();
    void Promise.allSettled([request<Options>("/options", undefined, undefined, controller.signal),
      request<Summary[]>("", undefined, undefined, controller.signal)]).then(([data, list]) => {
      if (controller.signal.aborted) return;
      if (data.status === "fulfilled") setOptions(data.value);
      if (list.status === "fulfilled") setSummaries(list.value);
      if (data.status === "rejected") reportError(data.reason);
      else if (list.status === "rejected") reportError(list.reason);
    });
    return () => controller.abort();
  }, [retry]);

  async function run(operation: () => Promise<void>) {
    setBusy(true); setError(""); setMessage("");
    try { await operation(); } catch (failure) { reportError(failure); } finally { setBusy(false); }
  }
  async function open(id: number) {
    setRecord(undefined);
    setRecord(await request<Evaluation>(`/${id}`));
  }
  async function refreshOptions() {
    setOptions(await request<Options>("/options"));
  }
  async function refresh(id: number) {
    const list = await request<Summary[]>("");
    setSummaries(list);
    if (list.some(item => item.id === id)) await open(id);
    else setRecord(undefined);
    setMessage("Evaluation updated.");
  }
  async function discard(item: Summary) {
    if (discarding.current) return;
    discarding.current = true;
    setDiscardTarget(undefined);
    try {
      await run(async () => {
        try {
          await request(`/${item.id}/actions`, "POST", { action: "discard", version: item.version });
        } catch (failure) {
          // A stale action may mean that another session submitted or discarded this draft.
          try {
            const list = await request<Summary[]>("");
            setSummaries(list);
            if (record?.id === item.id) {
              const latest = list.find(summary => summary.id === item.id);
              if (!latest) setRecord(undefined);
              else if (latest.version !== record.version) await open(item.id);
            }
          } catch { /* Preserve the original action error if refresh also fails. */ }
          throw failure;
        }
        setSummaries(list => list?.filter(summary => summary.id !== item.id));
        setRecord(selected => selected?.id === item.id ? undefined : selected);
        setMessage("Draft discarded.");
      });
    } finally {
      discarding.current = false;
      myEvaluationsHeading.current?.focus();
    }
  }
  return <section className="performance-workspace" aria-label="Performance evaluations">
    <h2>Performance evaluations</h2>
    {error && <p role="alert">{error} {(!options || !summaries) && <button type="button" onClick={() => { setError(""); setRetry(value => value + 1); }}>Retry</button>}</p>}
    {message && <p role="status">{message}</p>}
    {!options && !error && <p role="status">Loading evaluations…</p>}
    {options && options.tracks.length > 0 && <StartForm options={options} busy={busy} submit={body => void run(async () => {
      const result = await request<{ id: number }>("", "POST", body).catch(async failure => {
        await refreshOptions();
        throw failure;
      });
      await refreshOptions();
      await refresh(result.id);
    })} />}
    {options?.admin && <Administration today={options.today} busy={busy} run={run} notify={setMessage} refreshOptions={refreshOptions} />}
    {summaries && <div className="performance-lists">
      {[true, false].map(mine => <section key={String(mine)}>
        <h3 ref={mine ? myEvaluationsHeading : undefined} tabIndex={mine ? -1 : undefined}>
          {mine ? "My evaluations" : "Assigned reviews"}
        </h3>
        {summaries.filter(item => item.mine === mine).length ? <ul>
          {summaries.filter(item => item.mine === mine).map(item => <li key={item.id} className="performance-actions">
            <button type="button" disabled={busy} onClick={() => void run(() => open(item.id))}>
              {item.project_name ?? item.subject_name} · {periodName(item.period_key)} · {title(item.status)}{item.late ? " · Submitted late" : ""} · #{item.id}
            </button>
            {mine && item.discardable && <button type="button" className="performance-danger" disabled={busy}
              aria-label={`Discard draft #${item.id}`} onClick={() => setDiscardTarget(item)}>Discard draft</button>}
          </li>)}
        </ul> : <p>{mine ? "No evaluations yet." : "No assigned reviews."}</p>}
      </section>)}
    </div>}
    {discardTarget && <DiscardConfirmation item={discardTarget} cancel={() => setDiscardTarget(undefined)}
      confirm={() => void discard(discardTarget)} />}
    {record && <EvaluationForm key={`${record.id}:${record.version}`} record={record} busy={busy}
      submit={(action, body) => void run(async () => {
        const result = await request<{ id: number }>(`/${record.id}/actions`, "POST", { action, version: record.version, ...body });
        await refresh(result.id);
      })} />}
  </section>;
}
