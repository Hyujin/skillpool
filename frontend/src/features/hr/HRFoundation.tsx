import { useEffect, useState } from "react";
import type { FormEvent } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { authFetch } from "../../api/authFetch";
import { PersonnelOnboarding } from "./Onboarding";

type Choice = { id: number; name: string };
type Unit = Choice & { department_id: number; is_active: boolean; version: number };
type Organization = { departments: Choice[]; titles: Choice[] };
type Personnel = {
  id: number; display_name: string; has_account: boolean; intake_reference: string;
  department_id: number; department_name: string; unit_id: number | null;
  unit_name: string | null; job_title_id: number | null; job_title: string | null; version: number;
};
type Details = Personnel & { employment_episodes: { starts_on: string; ends_before: string | null }[] };
type Page<T> = { records: T[]; next_cursor: number | null };

async function request<T>(path: string, options?: RequestInit): Promise<T> {
  const response = await authFetch(`/hr${path}`, options);
  if (!response.ok) {
    const problem = await response.json().catch(() => null);
    const detail = problem?.detail;
    throw new Error(typeof detail === "string" ? detail : Array.isArray(detail)
      ? "Check the highlighted requirements and try again." : "The HR request failed. Try again.");
  }
  return response.json();
}

function save<T>(path: string, method: string, body: object) {
  return request<T>(path, { method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
}

function useResource<T>(path: string | null) {
  const [state, setState] = useState<{ path: string; data?: T; error?: string }>();
  const [revision, setRevision] = useState(0);
  useEffect(() => {
    if (!path) return;
    const controller = new AbortController();
    request<T>(path, { signal: controller.signal }).then(
      data => { if (!controller.signal.aborted) setState({ path, data }); },
      error => { if (!controller.signal.aborted) setState({ path, error: message(error) }); },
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

function Directory() {
  const [search, setSearch] = useState("");
  const [query, setQuery] = useState("");
  const [cursors, setCursors] = useState([0]);
  const { data, error, reload } = useResource<Page<Personnel>>(
    `/personnel?q=${encodeURIComponent(query)}&cursor=${cursors.at(-1)}`,
  );
  return <>
    <div className="hr-actions"><h2>Personnel directory</h2><Link to="/hr?section=new">Create pre-employment record</Link></div>
    <form className="hr-actions" onSubmit={event => { event.preventDefault(); setQuery(search.trim()); setCursors([0]); }}>
      <label>Search personnel<input maxLength={120} value={search} onChange={event => setSearch(event.target.value)} /></label>
      <button>Search</button>
    </form>
    {!data ? <Feedback error={error} retry={reload} /> : <>
      {data.records.length === 0 ? <p>No personnel records found in your scope.</p> :
        <ul className="hr-records">{data.records.map(record => <li key={record.id}>
          <Link to={`/hr?section=record&id=${record.id}`}>{record.display_name}</Link>
          <span>{record.intake_reference} · {record.department_name}</span>
          <span>{record.has_account ? "Account linked" : "Pre-employment · No login"}</span>
        </li>)}</ul>}
      <Pagination history={cursors} setHistory={setCursors} next={data.next_cursor} />
    </>}
  </>;
}

function PersonnelForm({ organization, record, onSaved }: {
  organization: Organization; record?: Details; onSaved: (record: Details) => void;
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
    const links = { unit_id: Number(unit) || null, job_title_id: Number(title) || null };
    setError("");
    setBusy(true);
    try {
      const result = record
        ? await save<Details>(`/personnel/${record.id}`, "PATCH", { ...links, version: record.version })
        : await save<Details>("/personnel", "POST", {
          ...links, department_id: Number(department), prospect_name: String(fields.get("name")).trim(),
          intake_reference: String(fields.get("reference")).trim(),
        });
      onSaved(result);
    } catch (failure) { setError(message(failure)); }
    finally { setBusy(false); }
  }

  return <form className="hr-fields" onSubmit={submit}>
    {!record && <>
      <p>Creating a personnel record does not create or activate a login.</p>
      <label>Prospect name<input name="name" required pattern=".*\S.*" maxLength={150} /></label>
      <label>Intake reference<input name="reference" required pattern={"[A-Za-z0-9][A-Za-z0-9\\-]{2,39}"} maxLength={40}
        aria-describedby="hr-reference-help" /></label>
      <small id="hr-reference-help">Use 3–40 letters, digits or hyphens, starting with a letter or digit.</small>
      <label>Department<select required value={department} onChange={event => {
        setDepartment(event.target.value); setUnit(""); setUnitPages([0]);
      }}>
        <option value="">Select department</option><Options choices={organization.departments} />
      </select></label>
    </>}
    <label>Unit<select value={unit} disabled={!department || !units.data} onChange={event => setUnit(event.target.value)}>
      <option value="">No unit selected</option>
      {unit && !activeUnits.some(item => String(item.id) === unit) &&
        <option value={unit}>{unit === String(record?.unit_id) ? record?.unit_name : "Selected unit"}</option>}
      <Options choices={activeUnits} />
    </select></label>
    {department && !units.data && <Feedback error={units.error} retry={units.reload} />}
    {units.data && (unitPages.length > 1 || units.data.next_cursor !== null) &&
      <Pagination history={unitPages} setHistory={setUnitPages} next={units.data.next_cursor} />}
    <label>Job title<select value={title} onChange={event => setTitle(event.target.value)}>
      <option value="">No job title selected</option>
      {record?.job_title_id && !organization.titles.some(item => item.id === record.job_title_id) &&
        <option value={record.job_title_id}>{record.job_title} (current)</option>}
      <Options choices={organization.titles} />
    </select></label>
    {error && <p role="alert">{error}</p>}
    <button disabled={busy}>{busy ? "Saving…" : record ? "Save organization details" : "Create record"}</button>
  </form>;
}

function RecordView({ id, organization, notice, onSaved }: {
  id: string; organization: Organization; notice: string; onSaved: (text: string) => void;
}) {
  const { data, error, reload } = useResource<Details>(`/personnel/${encodeURIComponent(id)}`);
  const [showOnboarding, setShowOnboarding] = useState(false);
  if (!data) return <Feedback error={error} retry={reload} />;
  return <>
    <Link to="/hr?section=personnel">Back to personnel directory</Link>
    <h2>{data.display_name}</h2>
    {notice && <p role="status">{notice}</p>}
    <dl><dt>Intake reference</dt><dd>{data.intake_reference}</dd>
      <dt>Department</dt><dd>{data.department_name}</dd>
      <dt>Account</dt><dd>{data.has_account ? "Account linked" : "No login linked"}</dd></dl>
    <h3>Organization details</h3>
    <PersonnelForm key={`${id}-${data.version}`} organization={organization} record={data}
      onSaved={() => { onSaved("Organization details saved."); reload(); }} />
    <h3>Employment history</h3>
    {data.employment_episodes.length ? <ul>{data.employment_episodes.map(episode =>
      <li key={episode.starts_on}>{episode.starts_on} to {episode.ends_before ? `${episode.ends_before} (exclusive)` : "open-ended"}</li>)}</ul>
      : <p>No verified employment episodes recorded.</p>}
    <button type="button" aria-expanded={showOnboarding} aria-controls="personnel-onboarding"
      onClick={() => setShowOnboarding(value => !value)}>Onboarding</button>
    <div id="personnel-onboarding">
      {showOnboarding && <PersonnelOnboarding id={id} version={data.version} onIdentityChanged={reload} />}
    </div>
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
    <h2>Organization</h2>
    <label>Department<select value={department} onChange={event => { setDepartment(event.target.value); setCursors([0]); setNotice(""); }}>
      <option value="">Select department</option><Options choices={organization.departments} />
    </select></label>
    {notice && <p role="status">{notice}</p>}
    {department && <>
      <UnitForm key={department} department={department} onSaved={() => { setNotice("Unit created."); setCursors([0]); reload(); }} />
      {!data ? <Feedback error={error} retry={reload} /> : <>
        {data.records.length === 0 && <p>No units recorded.</p>}
        <ul className="hr-records">{data.records.map(unit => <li key={`${unit.id}-${unit.version}`}>
          <UnitForm department={department} unit={unit} onSaved={() => { setNotice("Unit saved."); reload(); }} />
        </li>)}</ul>
        <Pagination history={cursors} setHistory={setCursors} next={data.next_cursor} />
      </>}
    </>}
  </>;
}

export default function HRFoundation({ section }: { section: string }) {
  const [params, setParams] = useSearchParams();
  const [notice, setNotice] = useState<{ id: number; text: string }>();
  const id = params.get("id") ?? "";
  const organizable = ["new", "record", "organization"].includes(section);
  const { data, error, reload } = useResource<Organization>(organizable ? "/organization" : null);
  if (section === "personnel") return <Directory />;
  if (!organizable) return <p>Open the personnel directory or manage organizational units in your assigned departments.</p>;
  if (!data) return <Feedback error={error} retry={reload} />;
  if (section === "record") return <RecordView key={id} id={id} organization={data}
    notice={String(notice?.id) === id ? notice?.text ?? "" : ""}
    onSaved={text => setNotice({ id: Number(id), text })} />;
  if (!data.departments.length) return <p>No departments are assigned to your HR account.</p>;
  if (section === "organization") return <OrganizationView organization={data} />;
  return <><h2>Create pre-employment record</h2><PersonnelForm organization={data} onSaved={record => {
    setNotice({ id: record.id, text: "Pre-employment record created." });
    setParams({ section: "record", id: String(record.id) });
  }} /></>;
}
