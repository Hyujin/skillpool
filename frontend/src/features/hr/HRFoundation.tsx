import { useCallback, useEffect, useState } from "react";
import type { FormEvent } from "react";
import { Link, useLocation, useNavigate, useSearchParams } from "react-router-dom";
import { authFetch } from "../../api/authFetch";
import { PersonnelOnboarding } from "./Onboarding";
import EmploymentLifecycle from "./EmploymentLifecycle";
import ReconciliationExceptions from "./ReconciliationExceptions";
import { HRCorrectionQueue } from "./IdentityCorrections";
import OfficialIdentity, { OfficialNameFields } from "./OfficialIdentity";
import { readLegalIdentity } from "./officialName";
import { employmentStatuses, exceptionLabels, focusHeading, lastEmployedDay, type ExceptionKind } from "./employmentPresentation";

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

function Overview() {
  const organization = useResource<Organization>("/organization");
  const personnel = useResource<Page<Personnel>>("/personnel?limit=5");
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
    <div className="hr-grid">
      <section className="hr-panel">
        <h3>Authorized departments</h3>
        {!departments ? <Feedback error={organization.error} retry={organization.reload} /> : <>
          <p className="hr-metric">{departments.length}</p>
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

function PersonnelList({ records, directory }: { records: Personnel[]; directory?: DirectoryState }) {
  return <ul className="hr-records">{records.map(record => <li key={record.id}>
    <div><Link to={`/hr?section=record&id=${record.id}`} state={directory}>{record.display_name}</Link>
      <p className="hr-muted">{record.intake_reference && `${record.intake_reference} · `}{record.department_name}
        {record.unit_name && ` · ${record.unit_name}`}</p></div>
    <div className="hr-actions">
      {record.employment_status && <span className="hr-badge">{employmentStatuses[record.employment_status]}</span>}
      <span className="hr-badge">{record.has_account ? "Account linked" : "No account linked"}</span>
    </div>
  </li>)}</ul>;
}

function Directory() {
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
    <header className="hr-heading"><div><h2 ref={focusHeading} tabIndex={-1}>Personnel directory</h2>
      <p>Find prospects and linked personnel in your departments.</p></div>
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
        : <PersonnelList records={data.records} directory={directory} />}
      <Pagination history={cursors} setHistory={next => update({ cursors: next })} next={data.next_cursor} />
    </>}
    </section>
  </>;
}

function PersonnelForm({ organization, record, onSaved, onInvalidated }: {
  organization: Organization; record?: Details; onSaved: (record: Details) => void;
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

  return <form className="hr-fields hr-panel" onSubmit={submit}>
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
    <button className="hr-primary" disabled={busy}>{busy ? "Saving…" : record ? "Save organization details" : "Create record"}</button>
  </form>;
}

function RecordView({ id, organization, notice, onSaved, employment, context }: {
  id: string; organization: ReturnType<typeof useResource<Organization>>;
  notice: string; onSaved: (text: string) => void; employment: boolean; context?: ExceptionKind;
}) {
  const { state } = useLocation();
  const { data, error, reload, status } = useResource<Details>(`/personnel/${encodeURIComponent(id)}`);
  const [showOnboarding, setShowOnboarding] = useState(false);
  const [showOfficialIdentity, setShowOfficialIdentity] = useState(false);
  const [scopeLost, setScopeLost] = useState(false);
  const [conflict, setConflict] = useState("");
  const onScopeLost = useCallback(() => setScopeLost(true), []);
  const back = employment && !context
    ? `/hr?section=record&id=${encodeURIComponent(id)}`
    : context ? "/hr?section=exceptions" : "/hr?section=personnel";
  const backLabel = employment && !context ? "Back to personnel record"
    : context ? "Back to reconciliation exceptions" : "Back to personnel directory";
  const backLink = <Link to={back} state={state}>{backLabel}</Link>;
  if (scopeLost) return <>{backLink}<Feedback error="Record not found." /></>;
  if (!data) return <>{backLink}<Feedback error={error} retry={status === 404 ? undefined : reload} /></>;
  if (employment) return <>
    {backLink}
    <h2 ref={focusHeading} tabIndex={-1}>{data.display_name}</h2>
    <EmploymentLifecycle id={id} departments={organization.data?.departments} titles={organization.data?.titles}
      context={context} onScopeLost={onScopeLost} organizationError={organization.error} retryOrganization={organization.reload} />
  </>;
  return <>
    {backLink}
    <h2 ref={focusHeading} tabIndex={-1}>{data.display_name}</h2>
    {conflict && <p role="alert">{conflict}</p>}
    {notice && <p role="status">{notice}</p>}
    <dl className="hr-panel hr-summary">{data.intake_reference && <><dt>Intake reference</dt><dd>{data.intake_reference}</dd></>}
      {data.employee_number && <><dt>Employee number</dt><dd>{data.employee_number}</dd></>}
      <dt>Department</dt><dd>{data.department_name}</dd>
      {data.employment_status && <><dt>Employment</dt><dd>{employmentStatuses[data.employment_status]}</dd></>}
      <dt>Account</dt><dd>{data.has_account ? "Account linked" : "No account linked"}</dd></dl>
    <h3>Organization details</h3>
    {data.placement_managed ? <p>Manage unit and job title in the Employment workspace.</p> :
      !organization.data ? <Feedback error={organization.error} retry={organization.reload} /> :
      <PersonnelForm key={`${id}-${data.version}`} organization={organization.data} record={data}
        onSaved={() => { setConflict(""); onSaved("Organization details saved."); reload(); }}
        onInvalidated={failure => {
          if (failure.status === 404) onScopeLost();
          else {
            setConflict(`${failure.message} Review the current organization details before saving again.`);
            reload();
          }
        }} />}
    <h3>Employment history</h3>
    {data.employment_episodes.length ? <ul>{data.employment_episodes.map(episode =>
      <li key={episode.starts_on}>Start {episode.starts_on}
        {episode.ends_before && ` · Last employed day ${lastEmployedDay(episode.ends_before)}`}</li>)}</ul>
      : <p>No employment episodes to display.</p>}
    <Link to={`/hr?section=employment&id=${data.id}`} state={state}>Manage employment</Link>
    {data.intake_reference && data.version !== null && <>
      <button type="button" aria-expanded={showOfficialIdentity} aria-controls="personnel-official-identity"
        onClick={() => setShowOfficialIdentity(value => !value)}>Official identity</button>
      <div id="personnel-official-identity">
        {showOfficialIdentity && <OfficialIdentity id={id} onChanged={reload} />}
      </div>
      <button type="button" aria-expanded={showOnboarding} aria-controls="personnel-onboarding"
        onClick={() => setShowOnboarding(value => !value)}>Onboarding</button>
      <div id="personnel-onboarding">
        {showOnboarding && <PersonnelOnboarding id={id} version={data.version} onIdentityChanged={reload} />}
      </div>
    </>}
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
      onSaved();
    } catch (failure) { setError(message(failure)); }
    finally { setBusy(false); }
  }
  return <form className="hr-actions" onSubmit={submit}>
    <label>{unit ? `Name for ${unit.name}` : "New unit name"}
      <input name="unitName" required maxLength={120} defaultValue={unit?.name} /></label>
    {unit && <label><input type="checkbox" name="active" defaultChecked={unit.is_active} /> Active</label>}
    <button disabled={busy}>{unit ? "Save unit" : "Create unit"}</button>
    {error && <p role="alert">{error}</p>}
  </form>;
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
          <div><strong>{unit.name}</strong> <span className="hr-badge">{unit.is_active ? "Active" : "Inactive"}</span></div>
          <details><summary>Edit unit</summary>
            <UnitForm department={department} unit={unit} onSaved={() => { setNotice("Unit saved."); reload(); }} />
          </details>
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
  if (section === "exceptions") return <ReconciliationExceptions />;
  if (section === "identity-corrections") return <HRCorrectionQueue />;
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
