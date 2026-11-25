import { useEffect, useState } from "react";
import { managerApi, type CapacityBucket, type CapacityEmployee, type CapacityGranularity, type WorkforceCalendar } from "../../api/managerApi";
import "./WorkforceCapacity.css";

const dayMs = 86_400_000;
const shift = (value: string, days: number) => new Date(Date.parse(value) + days * dayMs).toISOString().slice(0, 10);
const windowSizes: Record<CapacityGranularity, number> = { day: 7, week: 28, month: 84 };
const manila = new Intl.DateTimeFormat("en", { timeZone: "Asia/Manila", year: "numeric", month: "2-digit", day: "2-digit" });

function currentDate() {
  const { year, month, day } = Object.fromEntries(manila.formatToParts(new Date()).map(part => [part.type, part.value]));
  const today = `${year}-${month}-${day}`;
  return today;
}

function percent(value: number | null) {
  return value === null ? "Unavailable" : `${value}%`;
}

function PeriodCell({ bucket }: { bucket: CapacityBucket }) {
  if (!bucket.working_days) return <span>No working days</span>;
  return <dl className="capacity-cell">
    <div><dt>Booked</dt><dd>{percent(bucket.average_committed)}</dd></div>
    <div><dt>Average free</dt><dd>{percent(bucket.average_remaining)}</dd></div>
    <div><dt>Lowest free</dt><dd>{percent(bucket.minimum_remaining)}</dd></div>
    {!!bucket.approved_days && <div><dt>Approved unavailable</dt><dd>{bucket.approved_days} days</dd></div>}
    {!!bucket.pending_days && <div><dt>Pending leave</dt><dd>{bucket.pending_days} days</dd></div>}
    {!!bucket.unknown_days && <div><dt>Uncertain availability</dt><dd>{bucket.unknown_days} days</dd></div>}
  </dl>;
}

function CalendarGrid({ data, onEmployee }: { data: WorkforceCalendar; onEmployee: (id: number) => void }) {
  return <div className="capacity-scroll" tabIndex={0} role="region" aria-label="Scrollable workforce capacity grid">
    <table>
      <thead><tr><th scope="col">Employee</th>{data.page_buckets.map(bucket => <th key={bucket.start} scope="col">
        {bucket.start}{bucket.end !== bucket.start && ` to ${bucket.end}`}
      </th>)}</tr></thead>
      <tbody>{data.employees.map(employee => <tr key={employee.employee_id}>
        <th scope="row"><button type="button" onClick={() => onEmployee(employee.employee_id)}>{employee.employee_name}</button>
          {employee.job_title && <p>{employee.job_title}</p>}</th>
        {employee.buckets.map(bucket => <td key={bucket.start}><PeriodCell bucket={bucket} /></td>)}
      </tr>)}</tbody>
      <tfoot><tr><th scope="row">Page totals</th>
        {data.page_buckets.map(bucket => <td key={bucket.start}><PeriodCell bucket={bucket} /></td>)}</tr></tfoot>
    </table>
  </div>;
}

function EmployeeTimeline({ employee, onClose }: { employee: CapacityEmployee; onClose: () => void }) {
  return <section aria-label="Employee workload" className="capacity-detail">
    <button type="button" onClick={onClose}>Back to workforce</button>
    <h2>{employee.employee_name}</h2>
    {employee.job_title && <p>{employee.job_title}</p>}
    {!!employee.warnings?.length && <ul>{employee.warnings.map(warning => <li key={warning}>{warning}</li>)}</ul>}
    <h3>Confirmed workload on your projects</h3>
    <ul>{employee.assignments?.map((assignment, index) => <li key={index}>
      {assignment.project_name} · {assignment.role} · {assignment.allocation}% · {assignment.start} to {assignment.end}
    </li>)}</ul>
    <h3>Daily capacity</h3>
    <div className="capacity-scroll" tabIndex={0} role="region" aria-label="Scrollable daily capacity">
      <table className="capacity-daily">
        <thead><tr><th scope="col">Date</th><th scope="col">Capacity</th><th scope="col">Other project commitments</th></tr></thead>
        <tbody>{employee.buckets.map(bucket => <tr key={bucket.start}>
          <th scope="row">{bucket.start}</th><td><PeriodCell bucket={bucket} /></td>
          <td>{percent(bucket.average_other_committed)}</td>
        </tr>)}</tbody>
      </table>
    </div>
  </section>;
}

export default function WorkforceCapacity() {
  const [granularity, setGranularity] = useState<CapacityGranularity>("week");
  const [start, setStart] = useState(currentDate);
  const [input, setInput] = useState("");
  const [query, setQuery] = useState("");
  const [roleInput, setRoleInput] = useState("");
  const [role, setRole] = useState("");
  const [pages, setPages] = useState([0]);
  const [selected, setSelected] = useState<number | null>(null);
  const [retry, setRetry] = useState(0);
  const end = shift(start, windowSizes[granularity] - 1);
  const params = new URLSearchParams({ start, end, granularity: selected === null ? granularity : "day" });
  if (selected !== null) params.set("employee_id", String(selected));
  else { params.set("q", query); params.set("role", role); params.set("cursor", String(pages.at(-1))); }
  const path = params.toString();
  const [response, setResponse] = useState<{ path: string; retry: number; data?: WorkforceCalendar; error?: string } | null>(null);
  const current = response?.path === path && response.retry === retry ? response : null;
  const data = current?.data;

  useEffect(() => {
    const controller = new AbortController();
    managerApi.workforceCalendar(new URLSearchParams(path), controller.signal)
      .then(data => { if (!controller.signal.aborted) setResponse({ path, retry, data }); })
      .catch(failure => {
        if (!controller.signal.aborted) setResponse({ path, retry, error: failure instanceof Error ? failure.message : "Unable to load capacity." });
      });
    return () => controller.abort();
  }, [path, retry]);

  function navigate(direction: number) {
    setStart(shift(start, direction * windowSizes[granularity])); setPages([0]); setSelected(null);
  }

  return <section className="manager-panel workforce-capacity" aria-label="Workforce Capacity">
    <h1>Workforce Capacity</h1>
    <div className="invitation-overview-controls">
      <button type="button" onClick={() => navigate(-1)}>Previous window</button>
      <span aria-live="polite">{start} to {end} · Asia/Manila</span>
      <button type="button" onClick={() => navigate(1)}>Next window</button>
      <label>Grouping<select value={granularity} onChange={event => {
        setGranularity(event.target.value as CapacityGranularity); setPages([0]); setSelected(null);
      }}><option value="day">Daily</option><option value="week">Weekly</option><option value="month">Monthly</option></select></label>
    </div>
    {selected === null ? <form className="invitation-overview-controls" onSubmit={event => {
      event.preventDefault(); setQuery(input.trim()); setRole(roleInput.trim()); setPages([0]); setRetry(value => value + 1);
    }}>
      <label>Employee name<input type="search" maxLength={100} value={input} onChange={event => setInput(event.target.value)} /></label>
      <label>Job title<input type="search" maxLength={100} value={roleInput} onChange={event => setRoleInput(event.target.value)} /></label>
      <button type="submit">Search</button>
    </form> : !data?.employees[0] && <button type="button" onClick={() => setSelected(null)}>Back to workforce</button>}
    <p>Free capacity is shown for verified staffing availability on working days. Booked capacity reflects confirmed workload.</p>
    {!current && <p role="status">Loading workforce capacity...</p>}
    {current?.error && <div role="alert">{current.error} <button type="button" onClick={() => setRetry(value => value + 1)}>Retry</button></div>}
    {data && !data.employees.length && <p>No roster employees match this window and search.</p>}
    {data && selected === null && !!data.employees.length && <CalendarGrid data={data} onEmployee={setSelected} />}
    {selected !== null && data?.employees[0] && <EmployeeTimeline employee={data.employees[0]} onClose={() => setSelected(null)} />}
    {selected === null && (pages.length > 1 || data?.next_cursor != null) && <div className="invitation-overview-controls">
      <button type="button" disabled={pages.length === 1 || !current} onClick={() => setPages(value => value.slice(0, -1))}>Previous page</button>
      <span>Page {pages.length}</span>
      <button type="button" disabled={data?.next_cursor == null} onClick={() => {
        if (data?.next_cursor != null) setPages(value => [...value, data.next_cursor!]);
      }}>Next page</button>
    </div>}
  </section>;
}
