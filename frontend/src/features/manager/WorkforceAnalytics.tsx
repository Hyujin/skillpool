import { useEffect, useState, type ReactNode } from "react";
import { managerApi, type WorkforceAnalytics as AnalyticsReport } from "../../api/managerApi";

function defaultWindow() {
  const format = new Intl.DateTimeFormat("en", { timeZone: "Asia/Manila", year: "numeric", month: "2-digit", day: "2-digit" });
  const { year, month, day } = Object.fromEntries(format.formatToParts(new Date()).map(part => [part.type, part.value]));
  const start = `${year}-${month}-${day}`;
  const end = new Date(Date.parse(start) + 27 * 86_400_000).toISOString().slice(0, 10);
  return { start, end };
}

const percent = (value: number | null) => value === null ? "Unavailable" : `${value}%`;

function ReportTable({ label, columns, children }: { label: string; columns: string[]; children: ReactNode }) {
  return <div className="capacity-scroll" tabIndex={0} role="region" aria-label={label}>
    <table aria-label={label}>
      <thead><tr>{columns.map(column => <th key={column} scope="col">{column}</th>)}</tr></thead>
      <tbody>{children}</tbody>
    </table>
  </div>;
}

function Report({ data }: { data: AnalyticsReport }) {
  return <>
    <p>{data.start} to {data.end} · {data.timezone} · {data.roster_count} roster employees</p>
    <h3>Skills distribution</h3>
    <p>Current recorded skills for this window’s roster. {data.without_recorded_skills} employees have no recorded skills.</p>
    {data.skills.length ? <ReportTable label="Recorded skills" columns={["Skill", "Employees"]}>
      {data.skills.map(item => <tr key={item.skill}><th scope="row">{item.skill}</th><td>{item.employees}</td></tr>)}
    </ReportTable> : <p>No recorded skills in this roster.</p>}
    <h3>Certification coverage</h3>
    {data.roster_count ? <dl>
      <dt>Employees with a verified current certification</dt><dd>{data.certification.verified} of {data.roster_count}</dd>
      <dt>Employees with uncertain validity and no verified current certification</dt><dd>{data.certification.uncertain}</dd>
      <dt>Employees with no certification records</dt><dd>{data.certification.no_records}</dd>
    </dl> : <p>Certification coverage is unavailable for an empty roster.</p>}
    <h3>Utilization and available capacity</h3>
    <p>Weekly averages weight each applicable employee-working-day equally. Utilization measures confirmed allocation. Historical free capacity is unavailable.</p>
    {data.roster_count ? <ReportTable label="Weekly utilization and capacity"
      columns={["Window", "Working days", "Utilization", "Average free", "Lowest free", "Unverified free days"]}>
      {data.capacity.map(bucket => <tr key={bucket.start}>
        <th scope="row">{bucket.start} to {bucket.end}</th><td>{bucket.working_days}</td>
        <td>{percent(bucket.average_committed)}</td><td>{percent(bucket.average_remaining)}</td>
        <td>{percent(bucket.minimum_remaining)}</td><td>{bucket.unknown_days}</td>
      </tr>)}
    </ReportTable> : <p>No active owned-project roster overlaps this window.</p>}
    <h3>Demand versus supply</h3>
    <p>Planned positions use mandatory role skills on your projects. Supply counts roster employees with the recorded skill and verified free capacity on every working day. These counts do not determine staffing eligibility.</p>
    {data.incomplete_plans > 0 && <p>{data.incomplete_plans} project plans have incomplete demand data. Position counts show recorded demand.</p>}
    {!data.demand_available ? <p>Historical staffing plans are unavailable.</p> : data.demand.length ?
      <ReportTable label="Skill demand and roster supply" columns={["Mandatory skill", "Planned positions", "Available holders", "Unverified holders"]}>
        {data.demand.map(item => <tr key={item.skill}><th scope="row">{item.skill}</th><td>{item.planned_positions}</td>
          <td>{item.available_holders ?? "Unavailable"}</td><td>{item.unverified_holders ?? "Unavailable"}</td></tr>)}
      </ReportTable> : <p>No mandatory role skill demand was recorded for this window.</p>}
  </>;
}

export default function WorkforceAnalytics() {
  const [dates, setDates] = useState(defaultWindow);
  const [query, setQuery] = useState(() => ({ ...dates, version: 0 }));
  const [result, setResult] = useState<{ version: number; data?: AnalyticsReport; error?: string }>();
  const current = result?.version === query.version ? result : undefined;
  useEffect(() => {
    const controller = new AbortController();
    managerApi.workforceAnalytics(query.start, query.end, controller.signal)
      .then(data => { if (!controller.signal.aborted) setResult({ version: query.version, data }); })
      .catch(error => {
        if (!controller.signal.aborted) setResult({ version: query.version,
          error: error instanceof Error ? error.message : "Unable to load analytics." });
      });
    return () => controller.abort();
  }, [query]);
  return <section className="manager-panel workforce-capacity" aria-label="Workforce Analytics">
    <h1>Workforce Analytics</h1>
    <form className="invitation-overview-controls" onSubmit={event => {
      event.preventDefault();
      setQuery(previous => ({ ...dates, version: previous.version + 1 }));
    }}>
      <label>Start date<input required type="date" value={dates.start} onChange={event => setDates({ ...dates, start: event.target.value })} /></label>
      <label>End date<input required type="date" min={dates.start} value={dates.end} onChange={event => setDates({ ...dates, end: event.target.value })} /></label>
      <button type="submit">Apply dates</button>
      <span>Up to 92 days</span>
    </form>
    {!current && <p role="status">Loading workforce analytics…</p>}
    {current?.error && <div role="alert">{current.error} <button type="button"
      onClick={() => setQuery(previous => ({ ...previous, version: previous.version + 1 }))}>Retry</button></div>}
    {current?.data && <Report data={current.data} />}
  </section>;
}
