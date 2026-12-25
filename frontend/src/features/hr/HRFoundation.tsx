import { Status } from "../../components/Status";
import { ActionDialog, DialogActions, DialogTrigger } from "../../components/ActionDialog";
import { HRViewer } from "./hrViewer";
import { RecordContext } from "../../components/recordContext";
import { useContext, useCallback, useEffect, useState } from "react";
import type { FormEvent } from "react";
import { Link, useLocation, useNavigate, useSearchParams } from "react-router-dom";
import { authFetch } from "../../api/authFetch";
import { ApplicationAccess, PersonnelOnboarding, type Onboarding } from "./Onboarding";
import Timeline from "./Timeline";
import ReportingCorrections from "./ReportingCorrections";
import EmploymentLifecycle, { type Summary, type ReportingPage } from "./EmploymentLifecycle";
import ReconciliationExceptions from "./ReconciliationExceptions";
import { HRCorrectionQueue } from "./IdentityCorrections";
import OfficialIdentity, { OfficialNameFields } from "./OfficialIdentity";
import { readLegalIdentity } from "./officialName";
import { accountLabels, businessDate, businessLabel, employmentStatuses, exceptionLabels, focusHeading, type ExceptionKind } from "./employmentPresentation";

type Choice = { id: number; name: string };
type Unit = Choice & { department_id: number; is_active: boolean; version: number };
type Organization = { departments: Choice[]; titles: Choice[] };
type Personnel = {
  id: number; display_name: string; has_account: boolean; intake_reference: string | null;
  department_id: number; department_name: string; unit_id: number | null;
  unit_name: string | null; job_title_id: number | null; job_title: string | null; version: number | null;
  employment_status?: keyof typeof employmentStatuses; placement_managed?: boolean;
};
type Details = Personnel & {
  employment_episodes: { starts_on: string; ends_before: string | null }[];
  employee_number?: string;
};
type Page<T> = { records: T[]; next_cursor: number | null };
type DirectoryState = { query: string; department: string; status: string; cursors: number[] };
const initialDirectory: DirectoryState = { query: "", department: "", status: "", cursors: [0] };

class HRResponseError extends Error {
  readonly status: number;
  constructor(message: string, status: number) {
    super(message);
    this.status = status;
  }
}

async function request<T>(path: string, options?: RequestInit): Promise<T> {
  const response = await authFetch(`/hr${path}`, options);
  if (!response.ok) {
    const problem = await response.json().catch(() => null);
    const detail = problem?.detail;
    throw new HRResponseError(typeof detail === "string" ? detail : Array.isArray(detail)
      ? "Check the highlighted requirements and try again." : "The HR request failed. Try again.", response.status);
  }
  return response.json();
}

function save<T>(path: string, method: string, body: object) {
  return request<T>(path, { method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
}

function useResource<T>(path: string | null) {
  const [state, setState] = useState<{ path: string; data?: T; error?: string; status?: number }>();
  const [revision, setRevision] = useState(0);
  useEffect(() => {
    if (!path) return;
    const controller = new AbortController();
    request<T>(path, { signal: controller.signal }).then(
      data => { if (!controller.signal.aborted) setState({ path, data }); },
      error => { if (!controller.signal.aborted) setState({ path, error: message(error), status: error instanceof HRResponseError ? error.status : undefined }); },
    );
    return () => controller.abort();
  }, [path, revision]);
  return {
    ...(state?.path === path ? state : undefined),
    reload: () => { setState(undefined); setRevision(value => value + 1); },
  };
}

function message(error: unknown) {
  return error instanceof Error ? error.message : "The HR request failed. Try again.";
}

function Feedback({ error, retry }: { error?: string; retry?: () => void }) {
  return error ? <div role="alert">{error} {retry && <button type="button" onClick={retry}>Retry</button>}</div>
    : <p role="status">Loading…</p>;
}

function Pagination({ history, setHistory, next }: {
  history: number[]; setHistory: (history: number[]) => void; next: number | null;
}) {
  return <nav className="hr-actions" aria-label="Page navigation">
    <button type="button" disabled={history.length === 1} onClick={() => setHistory(history.slice(0, -1))}>Previous</button>
    <button type="button" disabled={next === null} onClick={() => { if (next !== null) setHistory([...history, next]); }}>Next</button>
  </nav>;
}

function Options({ choices }: { choices: Choice[] }) {
  return <>{choices.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}</>;
}

function ReviewPreview({ title, path, destination }: {
  title: string; path: string; destination: string;
}) {
  const queue = useResource<{
    records: { display_name: string; acknowledged?: boolean }[];
    next_cursor?: number | null; next?: { cursor: number; after_kind: string } | null;
  }>(path);
  const first = queue.data?.records?.find(item => !item.acknowledged);
  return <div>
    <Link to={destination}>{title}</Link>
    {!queue.data?.records ? <Feedback error={queue.data ? "Unable to read this queue." : queue.error} retry={queue.reload} /> :
      first ? <><Status tone="attention">Review needed</Status><span>{first.display_name}</span></> :
        <span className="hr-muted">{queue.data.next_cursor != null || queue.data.next ? "See more requests" : "No outstanding reviews"}</span>}
  </div>;
}

function Overview() {
  const organization = useResource<Organization>("/organization");
  const personnel = useResource<Page<Personnel>>("/personnel?limit=5");
  const unlinked = useResource<Page<Personnel>>("/personnel?has_account=false&limit=5");
  const upcoming = personnel.data?.records.filter(
    (person): person is Personnel & { employment_status: "scheduled" | "separation_scheduled" } =>
      person.employment_status === "scheduled" || person.employment_status === "separation_scheduled",
  );
  const checklists = unlinked.data?.records.filter(person => person.intake_reference && person.version != null);
  const departments = organization.data?.departments;
  const [chosenDepartment, setChosenDepartment] = useState("");
  const unitDepartment = chosenDepartment || String(departments?.[0]?.id ?? "");
  const units = useResource<Page<Unit>>(unitDepartment
    ? `/organization/units?department_id=${unitDepartment}&limit=5` : null);
  return <>
    <header className="hr-heading"><div><h2>Overview</h2>
      <p>Manage personnel intake, onboarding and organizational units in your assigned departments.</p></div>
      <Link className="hr-primary" to="/hr?section=new">Create pre-employment record</Link>
    </header>
    <section className="hr-panel hr-attention">
      <div className="hr-heading"><h3>Reviews in your scope</h3><Link to="/hr?section=inbox">Reporting inbox</Link></div>
      <div className="hr-queues">
        <ReviewPreview title="Identity corrections" path="/identity-corrections?pending_only=true"
          destination="/hr?section=requests&type=identity" />
        <ReviewPreview title="Classification approvals" path="/classification-requests?status=pending&view=review"
          destination="/hr?section=requests&type=classification&view=review" />
        <ReviewPreview title="Reconciliation exceptions" path="/reconciliation-exceptions"
          destination="/hr?section=requests&type=exceptions" />
      </div>
    </section>
    <div className="hr-grid">
      <section className="hr-panel">
        <div className="hr-heading"><h3>Onboarding</h3><Link to="/hr?section=onboarding">All checklists</Link></div>
        <p className="hr-muted">Up to five records without a linked account</p>
        {!checklists ? <Feedback error={unlinked.error} retry={unlinked.reload} /> :
          <ul className="hr-records">{checklists.map(person =>
            <li key={person.id}><Link to={"/hr?section=record&id=" + person.id + "&tab=onboarding"}>{person.display_name}</Link>
              <span className="hr-muted">{person.department_name}</span></li>)}
            {!checklists.length &&
              <li>No available checklists in this preview.</li>}</ul>}
      </section>
      <section className="hr-panel">
        <h3>Upcoming employment events</h3>
        <p className="hr-muted">Scheduled changes in the personnel preview</p>
        {!upcoming ? <Feedback error={personnel.error} retry={personnel.reload} /> :
          upcoming.length ? <ul className="hr-records">{upcoming.map(person =>
            <li key={person.id}><Link to={"/hr?section=employment&id=" + person.id}>{person.display_name}</Link>
              <Status state={person.employment_status}>{employmentStatuses[person.employment_status]}</Status></li>)}</ul>
            : <p>No scheduled changes in this preview.</p>}
      </section>
    </div>
    <div className="hr-grid hr-scope">
      <section className="hr-panel">
        <h3>Authorized departments</h3>
        {!departments ? <Feedback error={organization.error} retry={organization.reload} /> : <>
          <p className="hr-muted">{departments.length} assigned</p>
          {departments.length ? <ul>{departments.map(department => <li key={department.id}>{department.name}</li>)}</ul>
            : <p>No departments are assigned to your HR account.</p>}
        </>}
        {!!departments?.length && <>
          <label>Preview units by department<select value={unitDepartment}
            onChange={event => setChosenDepartment(event.target.value)}><Options choices={departments} /></select></label>
          {!units.data ? <Feedback error={units.error} retry={units.reload} /> : <>
            {units.data.records.length ? <ul>{units.data.records.map(unit => <li key={unit.id}>{unit.name}
              {" · "}{unit.is_active ? "Active" : "Inactive"}</li>)}</ul> : <p>No units recorded.</p>}
            {units.data.next_cursor !== null && <p className="hr-muted">Showing the first {units.data.records.length} units.</p>}
          </>}
        </>}
        <Link to="/hr?section=organization">Manage organizational units</Link>
      </section>
      <section className="hr-panel">
        <h3>Personnel preview</h3>
        {!personnel.data ? <Feedback error={personnel.error} retry={personnel.reload} /> : <>
          {personnel.data.records.length ? <PersonnelList records={personnel.data.records} /> :
            <p>No personnel records found in your scope.</p>}
          {personnel.data.next_cursor !== null && <p className="hr-muted">More records are available in the directory.</p>}
        </>}
        <Link to="/hr?section=personnel">Open personnel directory</Link>
      </section>
    </div>
  </>;
}

function PersonnelList({ records, directory, onboarding }: { onboarding?: boolean; records: Personnel[]; directory?: DirectoryState }) {
  return <ul className="hr-records">{records.map(record => <li key={record.id}>
    <div><Link to={`/hr?section=record&id=${record.id}${onboarding ? "&tab=onboarding" : ""}`} state={directory}>{record.display_name}</Link>
      <p className="hr-muted">{record.intake_reference && `${record.intake_reference} · `}{record.department_name}
        {record.unit_name && ` · ${record.unit_name}`}{record.job_title && ` · ${record.job_title}`}</p></div>
    <div className="hr-actions">
      {record.employment_status && <Status state={record.employment_status}>{employmentStatuses[record.employment_status]}</Status>}
      <Status tone={record.has_account ? "success" : "neutral"}>{record.has_account ? "Account linked" : "No account linked"}</Status>
    </div>
  </li>)}</ul>;
}

function Directory({ onboarding = false }: { onboarding?: boolean }) {
  const organization = useResource<Organization>("/organization");
  const location = useLocation();
  const navigate = useNavigate();
  const directory: DirectoryState = location.state ?? initialDirectory;
  const { query, department, status, cursors } = directory;
  const [search, setSearch] = useState(query);
  const departmentUnavailable = Boolean(department && organization.data &&
    !organization.data.departments.some(item => String(item.id) === department));
  const filters = new URLSearchParams({ q: query, cursor: String(cursors.at(-1)) });
  if (department) filters.set("department_id", department);
  if (status) filters.set("has_account", status);
  const result = useResource<Page<Personnel>>(departmentUnavailable ? null : `/personnel?${filters}`);
  const { data, error, reload } = result;
  const invalidPage = cursors.length > 1 && (data?.records.length === 0 || result.status === 422);

  useEffect(() => {
    if (!departmentUnavailable && !invalidPage) return;
    navigate(location.pathname + location.search, { replace: true, state: {
      query, status, department: departmentUnavailable ? "" : department, cursors: [0],
    } });
  }, [departmentUnavailable, invalidPage, navigate, location.pathname, location.search, query, status, department]);

  function update(changes: Partial<DirectoryState>) {
    navigate(location.pathname + location.search, { replace: true, state: { ...directory, ...changes } });
  }
  return <>
    <header className="hr-heading"><div><h2 ref={focusHeading} tabIndex={-1}>{onboarding ? "Onboarding" : "Personnel directory"}</h2>
      <p>{onboarding ? "Open a checklist for verification, account setup and employment. Filter by account status to find unlinked records." :
        "Only HR records in your authorized departments appear here. An account or legacy employment entry alone does not create an HR record."}</p></div>
      <Link className="hr-primary" to="/hr?section=new">Create pre-employment record</Link></header>
    <section className="hr-panel" aria-label="Personnel results">
    <form className="hr-actions" onSubmit={event => { event.preventDefault(); update({ query: search.trim(), cursors: [0] }); }}>
      <label>Search personnel<input maxLength={120} value={search} onChange={event => setSearch(event.target.value)} /></label>
      <label>Filter by department<select value={department} disabled={!organization.data} onChange={event => {
        update({ department: event.target.value, cursors: [0] });
      }}><option value="">All authorized departments</option><Options choices={organization.data?.departments ?? []} /></select></label>
      <label>Account status<select value={status} onChange={event => { update({ status: event.target.value, cursors: [0] }); }}>
        <option value="">All statuses</option><option value="false">No account linked</option><option value="true">Account linked</option>
      </select></label>
      <button>Search</button>
    </form>
    {organization.error && <Feedback error={organization.error} retry={organization.reload} />}
    {!data || invalidPage ? <Feedback error={invalidPage ? undefined : error} retry={reload} /> : <>
      {data.records.length === 0 ? <p>No personnel records found in your scope{query || department || status ? " for these filters." : "."}</p>
        : <PersonnelList records={data.records} directory={directory} onboarding={onboarding} />}
      <Pagination history={cursors} setHistory={next => update({ cursors: next })} next={data.next_cursor} />
    </>}
    </section>
  </>;
}

function PersonnelForm({ onCancel, organization, record, onSaved, onInvalidated }: {
  onCancel?: () => void; organization: Organization; record?: Details; onSaved: (record: Details) => void;
  onInvalidated?: (failure: HRResponseError) => void;
}) {
  const [department, setDepartment] = useState(String(record?.department_id ?? ""));
  const [unit, setUnit] = useState(String(record?.unit_id ?? ""));
  const [title, setTitle] = useState(String(record?.job_title_id ?? ""));
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [unitPages, setUnitPages] = useState([0]);
  const units = useResource<Page<Unit>>(department
    ? `/organization/units?department_id=${department}&limit=50&cursor=${unitPages.at(-1)}` : null);
  const activeUnits = units.data?.records.filter(item => item.is_active) ?? [];
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    const fields = new FormData(event.currentTarget);
    const officialIdentity = record ? null : readLegalIdentity(fields);
    if (officialIdentity && !officialIdentity.full_legal_name) {
      setError("Enter the full legal name before saving official identity.");
      return;
    }
    const links = { unit_id: Number(unit) || null, job_title_id: Number(title) || null };
    setError("");
    setBusy(true);
    try {
      const result = record
        ? await save<Details>(`/personnel/${record.id}`, "PATCH", { ...links, version: record.version })
        : await save<Details>("/personnel", "POST", {
          ...links, department_id: Number(department), prospect_name: String(fields.get("name")).trim(),
          ...(officialIdentity ? { official_identity: officialIdentity } : {}),
        });
      onSaved(result);
    } catch (failure) {
      if (onInvalidated && failure instanceof HRResponseError && (failure.status === 404 || failure.status === 409)) {
        onInvalidated(failure);
      } else {
        setError(message(failure));
      }
    }
    finally { setBusy(false); }
  }

  const form = <form className="hr-fields hr-panel" onSubmit={submit}>
    {!record && <>
      <h3>Prospect details</h3>
      <p className="hr-muted">Creating a personnel record does not create or activate a login.</p>
      <p className="hr-muted">Full name and department are required. SkillPool assigns an intake reference when you save.</p>
      <label>Full name<input name="name" required pattern=".*\S.*" maxLength={150} /></label>
      <details><summary>Add official legal identity</summary><OfficialNameFields /></details>
      <h3>Organization</h3>
      <label>Department<select required value={department} onChange={event => {
        setDepartment(event.target.value); setUnit(""); setUnitPages([0]);
      }}>
        <option value="">Select department</option><Options choices={organization.departments} />
      </select></label>
    </>}
    <label>Unit <small>Optional</small><select value={unit} disabled={!department || !units.data} onChange={event => setUnit(event.target.value)}>
      <option value="">No unit selected</option>
      {unit && !activeUnits.some(item => String(item.id) === unit) &&
        <option value={unit}>{unit === String(record?.unit_id) ? record?.unit_name : "Selected unit"}</option>}
      <Options choices={activeUnits} />
    </select></label>
    {department && !units.data && <Feedback error={units.error} retry={units.reload} />}
    {units.data && (unitPages.length > 1 || units.data.next_cursor !== null) &&
      <Pagination history={unitPages} setHistory={setUnitPages} next={units.data.next_cursor} />}
    <label>Job title <small>Optional</small><select value={title} onChange={event => setTitle(event.target.value)}>
      <option value="">No job title selected</option>
      {record?.job_title_id && !organization.titles.some(item => item.id === record.job_title_id) &&
        <option value={record.job_title_id}>{record.job_title} (current)</option>}
      <Options choices={organization.titles} />
    </select></label>
    {error && <p role="alert">{error}</p>}
    {record ? <DialogActions busy={busy}><button disabled={busy}>Save organization details</button></DialogActions> :
      <button className="hr-primary" disabled={busy}>{busy ? "Saving…" : "Create record"}</button>}
  </form>;
  return record && onCancel ? <ActionDialog title="Edit organization details" busy={busy} onClose={onCancel}
    description="Save these changes directly to the personnel record.">{form}</ActionDialog> : form;
}

function RecordView({ id, organization, notice, onSaved, employment, context }: {
  id: string; organization: ReturnType<typeof useResource<Organization>>;
  notice: string; onSaved: (text: string) => void; employment: boolean; context?: ExceptionKind;
}) {
  const { state } = useLocation();
  const { data, error, reload, status } = useResource<Details>(`/personnel/${encodeURIComponent(id)}`);
  const [current, setCurrent] = useState<Summary>();

  const [editing, setEditing] = useState(false);
  const [scopeLost, setScopeLost] = useState(false);
  const [conflict, setConflict] = useState("");
  const onScopeLost = useCallback(() => setScopeLost(true), []);
  const back = employment && !context
    ? `/hr?section=record&id=${encodeURIComponent(id)}`
    : context ? "/hr?section=exceptions" : "/hr?section=personnel";
  const backLabel = employment && !context ? "Back to personnel record"
    : context ? "Back to reconciliation exceptions" : "Back to personnel directory";
  const backLink = <Link to={back} state={state}>{backLabel}</Link>;
  const [params, setParams] = useSearchParams();
  const reporting = useContext(HRViewer)?.reporting_corrections_available;
  const requested = params.get("tab") ?? "";
  const restricted = !data?.intake_reference || data.version === null;
  const tab = employment ? "employment" : requested === "history" || (reporting && requested === "reporting") ||
    (!restricted && ["identity", "onboarding"].includes(requested)) ? requested : "overview";
  const identity = useResource<Summary>(tab === "onboarding" && !scopeLost
    ? "/personnel/" + encodeURIComponent(id) + "/employment" : null);
  const historyReporting = reporting && (requested === "reporting" || params.get("view") === "reporting");
  function selectTab(name: string) {
    setParams({ section: "record", id, tab: name }, { state });
  }
  if (scopeLost) return <>{backLink}<Feedback error="Record not found." /></>;
  if (!data) return <>{backLink}<Feedback error={error} retry={status === 404 ? undefined : reload} /></>;
  const job = current?.placement ?? data;
  const employmentStatus = employment ? current?.status : data.employment_status;
  const number = current?.employee_number ?? data.employee_number;
  const employmentUrl = `/hr?section=employment&id=${data.id}`;
  return <RecordContext.Provider value={[data.display_name, number || data.intake_reference].filter(Boolean).join(" · ")}>
    <div className="hr-back">{backLink}</div>
    <header className="hr-person hr-panel">
      <div className="hr-heading"><div>
        <h2 ref={focusHeading} tabIndex={-1}>{data.display_name}</h2>
        {job && <p>{[job.job_title, job.department_name, job.unit_name].filter(Boolean).join(" · ")}</p>}
      </div>{employmentStatus && <Status state={employmentStatus}>{employmentStatuses[employmentStatus]}</Status>}</div>
      <dl className="hr-facts">
        {number && <div><dt>Employee number</dt><dd>{number}</dd></div>}
        {data.intake_reference && <div><dt>Intake reference</dt><dd>{data.intake_reference}</dd></div>}
        <div><dt>Account</dt><dd><Status tone={data.has_account ? "success" : "neutral"}>{data.has_account ? "Account linked" : "No account linked"}</Status></dd></div>
      </dl>
      <nav aria-label="Personnel profile" className="hr-tabs">
        <button aria-current={tab === "overview" ? "page" : undefined} onClick={() => selectTab("overview")}>Overview</button>
        <Link to={employmentUrl} state={state} aria-current={employment ? "page" : undefined}>Manage employment</Link>
        {!restricted && <><button aria-current={tab === "identity" ? "page" : undefined} onClick={() => selectTab("identity")}>Official identity</button>
        <button aria-current={tab === "onboarding" ? "page" : undefined} onClick={() => selectTab("onboarding")}>Onboarding</button></>}
        <button aria-current={(tab === "history" || tab === "reporting") ? "page" : undefined} onClick={() => selectTab("history")}>History</button>
      </nav>
    </header>
    {conflict && <p role="alert">{conflict}</p>}
    {notice && <p role="status">{notice}</p>}
    {tab === "overview" && <>
      <ProfileSnapshot id={id} intake={!restricted} open={selectTab} />
      {!data.placement_managed && !restricted && <>
        <button type="button" onClick={() => setEditing(true)}>Edit organization details</button>
        {!editing ? null : !organization.data ? <Feedback error={organization.error} retry={organization.reload} /> :
        <PersonnelForm onCancel={() => setEditing(false)} key={`${id}-${data.version}`} organization={organization.data} record={data}
          onSaved={() => { setEditing(false); setConflict(""); onSaved("Organization details saved."); reload(); }}
          onInvalidated={failure => {
            setEditing(false);
            if (failure.status === 404) onScopeLost();
            else { setConflict(`${failure.message} Review the current organization details before saving again.`); reload(); }
          }} />}
      </>}
    </>}
    {tab === "identity" && <OfficialIdentity id={id} onChanged={reload} />}
    {tab === "onboarding" && data.version !== null && <PersonnelOnboarding id={id} version={data.version}
      officialStatus={identity.data?.identity_verification_status} employmentStatus={data.employment_status} onIdentityChanged={reload} />}
    {(tab === "history" || tab === "reporting") && <>
      {reporting && <nav className="hr-tabs" aria-label="History sections">
        <Link to={`/hr?section=record&id=${id}&tab=history`} state={state} aria-current={!historyReporting ? "page" : undefined}>Employment history</Link>
        <Link to={`/hr?section=record&id=${id}&tab=history&view=reporting`} state={state} aria-current={historyReporting ? "page" : undefined}>Reporting history</Link>
      </nav>}
      {historyReporting ? <ReportingCorrections key={id} record={id} home="/hr" /> :
        <ProfileSnapshot id={id} intake={false} history open={selectTab} />}
    </>}
    {employment && <EmploymentLifecycle onSummary={setCurrent} id={id} departments={organization.data?.departments} titles={organization.data?.titles}
      context={context} onScopeLost={onScopeLost} organizationError={organization.error} retryOrganization={organization.reload} />}
  </RecordContext.Provider>;
}

function ProfileSnapshot({ id, intake, history, open }: {
  id: string; intake: boolean; history?: boolean; open: (tab: string) => void;
}) {
  const path = "/personnel/" + encodeURIComponent(id);
  const employment = useResource<Summary>(path + "/employment");
  const onboarding = useResource<Onboarding>(intake ? path + "/onboarding" : null);
  const summary = employment.data;
  const account = onboarding.data;
  const reporting = useResource<ReportingPage>(!history && summary?.reporting_available && summary.episode
    ? path + "/employment/" + summary.episode.id + "/reporting" : null);
  const {state} = useLocation();
  if (!summary) return <Feedback error={employment.error} retry={employment.reload} />;
  const manage = <Link to={"/hr?section=employment&id=" + id} state={state}>View employment actions</Link>;
  if (history) return <>
    <div className="hr-heading"><h3>Employment timeline</h3>{manage}</div>
    <p className="hr-muted">Changes appear by effective date. Corrections use the date recorded, except reporting corrections which show the affected start date. Open employment actions for evidence and corrections.</p>
    <Timeline path={path} summary={summary} />
  </>;
  return <>
    <div className="hr-grid">
      <section className="hr-panel"><h3>Employment at a glance</h3>
        <dl className="hr-summary">
          <dt>Classification</dt><dd>{summary.episode?.classification ? businessLabel(summary.episode.classification) : "Not recorded"}</dd>
          <dt>Start date</dt><dd>{summary.episode?.starts_on ? businessDate(summary.episode.starts_on) : "Not available"}</dd>
          <dt>Reporting manager</dt><dd>{reporting.error ? <Feedback error={reporting.error} retry={reporting.reload} /> :
            reporting.data?.current ? reporting.data.current.manager_name : (reporting.path ? "No visible current assignment" :
              summary.reporting_available && summary.episode ? "Loading…" : "Not available")}</dd>
        </dl>
        {summary.pending_classification && <p><Status tone="attention">{summary.pending_classification.can_review ? "Review requested" : "Awaiting independent review"}</Status> · {summary.pending_classification.classification}</p>}
        {summary.staffing_followup && <p><Status tone="attention">Review needed</Status>{" "}Review open assignments with the project owner.</p>}
        {summary.account_followup && <p><Status tone="attention">Administrator action</Status>{" "}Ask an administrator to review account access.</p>}
        {summary.can_reconcile && <p><Status tone="attention">Review needed</Status>{" "}Confirm whether HR employment should govern staffing.</p>}
        {manage}
      </section>
      {intake && <section className="hr-panel"><h3>Onboarding progress</h3>
        {!account ? <Feedback error={onboarding.error} retry={onboarding.reload} /> : <>
          <dl className="hr-summary">
            {account.prospect_name && <><dt>Intake name</dt><dd>{account.prospect_name}</dd></>}
            <dt>Legal identity</dt><dd><Status state={summary.identity_verification_status}>{businessLabel(summary.identity_verification_status)}</Status></dd>
            <dt>Work identity</dt><dd><Status tone={account.verified ? "success" : "attention"}>{account.verified ? "Verified" : "Verification needed"}</Status></dd>
            <dt>Handoff</dt><dd><Status state={account.handoff?.state}>{account.handoff ? businessLabel(account.handoff.state) : "Not submitted"}</Status></dd>
            {account.account_status !== "no_account" && <><dt>Activation</dt><dd><Status state={account.account_status}>{accountLabels[account.account_status] ?? "Not available"}</Status></dd></>}
            <dt>Application access</dt><dd><ApplicationAccess data={account} /></dd>
          </dl>
        <div className="hr-actions">
            {summary.identity_verification_status !== "verified" && <button onClick={() => open("identity")}>Review legal identity</button>}
            <button onClick={() => open("onboarding")}>View checklist</button>
          </div>
        </>}
      </section>}
    </div>
    <section className="hr-panel"><div className="hr-heading"><h3>Recent employment activity</h3>
      <button onClick={() => open("history")}>Full timeline</button></div>
      <Timeline path={path} summary={summary} preview />
    </section>
  </>;
}

function UnitForm({ department, unit, onSaved }: { department: string; unit?: Unit; onSaved: () => void }) {
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    const form = event.currentTarget;
    const fields = new FormData(form);
    const name = String(fields.get("unitName")).trim();
    if (unit && unit.is_active !== fields.has("active") &&
      !window.confirm(`${unit.is_active ? "Deactivate" : "Reactivate"} ${unit.name}?`)) return;
    setBusy(true);
    setError("");
    try {
      if (unit) await save(`/organization/units/${unit.id}`, "PATCH", {
        name, version: unit.version, is_active: fields.has("active"),
      });
      else await save("/organization/units", "POST", { name, department_id: Number(department) });
      if (!unit) form.reset();
      setSaved(value => value + 1);
      onSaved();
    } catch (failure) { setError(message(failure)); }
    finally { setBusy(false); }
  }
  const [saved, setSaved] = useState(0);
  return <DialogTrigger key={saved} title={unit ? "Edit unit" : "Create organizational unit"} busy={busy}
    context={unit?.name || "Department #" + department} description="Saving updates the organization directory immediately."
    onClose={() => setError("")}>
    <form className="hr-actions" onSubmit={submit}>
    <label>{unit ? `Name for ${unit.name}` : "New unit name"}
      <input name="unitName" required maxLength={120} defaultValue={unit?.name} /></label>
    {unit && <label><input type="checkbox" name="active" defaultChecked={unit.is_active} /> Active</label>}
    {error && <p role="alert">{error}</p>}
    <DialogActions busy={busy}><button disabled={busy}>{unit ? "Save unit" : "Create unit"}</button></DialogActions>
  </form></DialogTrigger>;
}

function OrganizationView({ organization }: { organization: Organization }) {
  const [department, setDepartment] = useState("");
  const [cursors, setCursors] = useState([0]);
  const [notice, setNotice] = useState("");
  const { data, error, reload } = useResource<Page<Unit>>(
    department ? `/organization/units?department_id=${department}&cursor=${cursors.at(-1)}` : null,
  );
  return <>
    <header className="hr-heading"><div><h2>Organization</h2><p>View and manage units in an authorized department.</p></div></header>
    <section className="hr-panel">
    <label>Department<select value={department} onChange={event => { setDepartment(event.target.value); setCursors([0]); setNotice(""); }}>
      <option value="">Select department</option><Options choices={organization.departments} />
    </select></label>
    {notice && <p role="status">{notice}</p>}
    {department && <>

        <UnitForm key={department} department={department} onSaved={() => { setNotice("Unit created."); setCursors([0]); reload(); }} />

      {!data ? <Feedback error={error} retry={reload} /> : <>
        {data.records.length === 0 && <p>No units recorded.</p>}
        <ul className="hr-records">{data.records.map(unit => <li key={`${unit.id}-${unit.version}`}>
          <div><strong>{unit.name}</strong> <Status tone={unit.is_active ? "success" : "neutral"}>{unit.is_active ? "Active" : "Inactive"}</Status></div>

            <UnitForm department={department} unit={unit} onSaved={() => { setNotice("Unit saved."); reload(); }} />
        </li>)}</ul>
        <Pagination history={cursors} setHistory={setCursors} next={data.next_cursor} />
      </>}
    </>}
    </section>
  </>;
}

export default function HRFoundation({ section }: { section: string }) {
  const [params, setParams] = useSearchParams();
  const [notice, setNotice] = useState<{ id: number; text: string }>();
  const id = params.get("id") ?? "";
  const requestedContext = params.get("context");
  const context = requestedContext && Object.hasOwn(exceptionLabels, requestedContext)
    ? requestedContext as ExceptionKind : undefined;
  const organizable = ["new", "record", "organization", "employment"].includes(section);
  const organization = useResource<Organization>(organizable ? "/organization" : null);
  const { data, error, reload } = organization;
  if (section === "personnel") return <Directory />;
  if (section === "onboarding") return <Directory onboarding />;
  if (["requests","exceptions","identity-corrections","inbox"].includes(section)) return <Operations section={section} />;
  if (!organizable) return <Overview />;
  if (section === "record" || section === "employment") return <RecordView key={`${section}-${id}-${context}`} id={id} organization={organization} context={context}
    employment={section === "employment"}
    notice={String(notice?.id) === id ? notice?.text ?? "" : ""}
    onSaved={text => setNotice({ id: Number(id), text })} />;
  if (!data) return <Feedback error={error} retry={reload} />;
  if (!data.departments.length) return <p>No departments are assigned to your HR account.</p>;
  if (section === "organization") return <OrganizationView organization={data} />;
  return <><header className="hr-heading"><h2>Create pre-employment record</h2>
    <Link to="/hr?section=personnel">Back to personnel directory</Link></header><PersonnelForm organization={data} onSaved={record => {
    setNotice({ id: record.id, text: "Pre-employment record created." });
    setParams({ section: "record", id: String(record.id) });
  }} /></>;
}
function ClassificationQueue() {
  const organization = useResource<Organization>("/organization");
  const [status, setStatus] = useState("pending");
  const [params] = useSearchParams();
  const [view, setView] = useState(params.get("view") === "review" ? "review" : "all");
  const [department, setDepartment] = useState("");
  const [history, setHistory] = useState([0]);
  const filters = new URLSearchParams({status,view});
  if (department) filters.set("department_id",department);
  if (history.at(-1)) filters.set("before",String(history.at(-1)));
  const page = useResource<Page<{id:number;personnel_id:number;display_name:string;mine:boolean;
    status:string;classification:string;effective_on:string}>>("/classification-requests?" + filters);
  return <section className="hr-panel"><h3>Employment classification</h3>
    <div className="hr-actions">
      <label>Responsibility<select value={view} onChange={event=>{
        setView(event.target.value); setHistory([0]); if(event.target.value==="review") setStatus("pending");
      }}><option value="all">All authorized requests</option><option value="review">Awaiting my review</option>
        <option value="mine">Submitted by me</option></select></label>
      <label>Status<select disabled={view==="review"} value={status} onChange={event=>{setStatus(event.target.value);setHistory([0]);}}>
        <option value="all">All statuses</option><option value="pending">Pending</option>
        <option value="approved">Approved</option><option value="rejected">Rejected</option><option value="stale">Needs resubmission</option>
      </select></label>
      <label>Department<select value={department} onChange={event=>{setDepartment(event.target.value);setHistory([0]);}}>
        <option value="">All authorized departments</option><Options choices={organization.data?.departments ?? []} />
      </select></label>
    </div>
    {organization.error && <Feedback error={organization.error} retry={organization.reload} />}
    {!page.data ? <Feedback error={page.error} retry={page.reload}/> : <>
      {!page.data.records.length && <p>No classification requests match these filters.</p>}
      <ul className="hr-records">{page.data.records.map(item=><li key={item.id}><div>
        <Link to={"/hr?section=employment&id="+item.personnel_id}>{item.display_name}</Link>
        <p>{businessLabel(item.classification)} · {businessDate(item.effective_on)}</p></div>
        <Status state={item.status}>{item.mine ? "Submitted by me" : item.status==="pending" ? "Awaiting my review" : "Team request"} · {item.status}</Status>
      </li>)}</ul>
      <Pagination history={history} setHistory={setHistory} next={page.data.next_cursor}/>
    </>}
  </section>;
}

function Operations({section}:{section:string}) {
  const [params] = useSearchParams();
  if (section==="inbox") return <><h2>Inbox</h2><p>Private reporting decisions and manual review tasks. For other approvals, open <Link to="/hr?section=requests">Requests & Approvals</Link>.</p>
    <ReportingCorrections home="/hr" /></>;
  const category = section==="exceptions" ? "exceptions" : section==="identity-corrections" ? "identity" : params.get("type") ?? "identity";
  return <>
    <header className="hr-heading"><div><h2>Requests & Approvals</h2>
      <p>Only items within your authority appear here. A different eligible HR officer must approve a proposed change.</p></div></header>
    <nav className="hr-tabs" aria-label="Request type">
      {Object.entries({identity:"Identity corrections",classification:"Classification",reporting:"Reporting corrections",exceptions:"Reconciliation exceptions"})
        .map(([key,label])=><Link key={key} aria-current={category===key?"page":undefined} to={"/hr?section=requests&type="+key}>{label}</Link>)}
    </nav>
    {category==="classification" ? <ClassificationQueue/> : category==="exceptions" ? <ReconciliationExceptions/> :
      category==="reporting" ? <ReportingCorrections home="/hr" queue/> : <HRCorrectionQueue/>}
  </>;
}
