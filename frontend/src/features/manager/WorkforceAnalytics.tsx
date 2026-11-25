import { useEffect, useState, type ReactNode } from "react";
import { managerApi, type ManagerProject, type WorkforceAnalytics as AnalyticsReport } from "../../api/managerApi";
import "./WorkforceAnalytics.css";

const dayMs = 86_400_000;
const presets = [7, 30, 90] as const;
type Period = typeof presets[number] | "custom";

function reportingWindow(length = 30) {
  const format = new Intl.DateTimeFormat("en", { timeZone: "Asia/Manila", year: "numeric", month: "2-digit", day: "2-digit" });
  const { year, month, day } = Object.fromEntries(format.formatToParts(new Date()).map(part => [part.type, part.value]));
  const start = `${year}-${month}-${day}`;
  const end = new Date(Date.parse(start) + (length - 1) * dayMs).toISOString().slice(0, 10);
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

function Report({ data, projectId }: { data: AnalyticsReport; projectId: string }) {
  const maxUtilization = Math.max(100, ...data.capacity.map(bucket => bucket.average_committed ?? 0));
  return <>
    <dl className="analytics-summary" aria-label="Report summary">
      <div><dt>Authorized roster</dt><dd>{data.roster_count}</dd></div>
      <div><dt>Average utilization</dt><dd>{percent(data.summary.average_committed)}</dd></div>
      <div><dt>Average verified free capacity</dt><dd>{percent(data.summary.average_remaining)}</dd></div>
    </dl>
    {!data.roster_count && <p className="analytics-note">No employees have confirmed active assignments in the selected scope during this period.
      {data.demand.length > 0 && " Saved project plans can still show demand. Employee supply cannot be established from an empty roster."}</p>}
    <div className="analytics-reports">
    <section>
    <h3>Skills distribution</h3>
    {data.roster_count > 0 && <p>Current roster records. {data.without_recorded_skills} without recorded skills.</p>}
    {data.skills.length ? <ReportTable label="Recorded skills" columns={["Skill", "Employees"]}>
      {data.skills.map(item => <tr key={item.skill}><th scope="row">{item.skill}</th>
        <td><meter aria-hidden="true" min={0} max={data.roster_count} value={item.employees} /> {item.employees}</td></tr>)}
    </ReportTable> : <p>No recorded skills in this roster.</p>}
    </section>
    <section>
    <h3>Certification coverage</h3>
    <p>Based on recorded validity dates. Credential authenticity is unverified.</p>
    {data.roster_count ? <dl>
      <dt>Employees with a certification within recorded dates</dt><dd>{data.certification.within_recorded_dates} of {data.roster_count}</dd>
      <dt>Employees with uncertain validity</dt><dd>{data.certification.uncertain}</dd>
      <dt>Employees with no certification records</dt><dd>{data.certification.no_records}</dd>
    </dl> : <p>Certification coverage is unavailable for an empty roster.</p>}
    </section>
    <section className="analytics-wide">
    <h3>Utilization and available capacity</h3>
    <p>Weekly averages weight each applicable employee-working-day equally. Utilization measures confirmed allocation. Historical free capacity is unavailable.</p>
    {data.roster_count ? <ReportTable label="Weekly utilization and capacity"
      columns={["Window", "Working days", "Utilization", "Average free", "Lowest free", "Unverified free days"]}>
      {data.capacity.map(bucket => <tr key={bucket.start}>
        <th scope="row">{bucket.start} to {bucket.end}</th><td>{bucket.working_days}</td>
        <td>{bucket.average_committed !== null && <meter aria-hidden="true" min={0} max={maxUtilization} value={bucket.average_committed} />}
          {" "}{percent(bucket.average_committed)}</td><td>{percent(bucket.average_remaining)}</td>
        <td>{percent(bucket.minimum_remaining)}</td><td>{bucket.unknown_days}</td>
      </tr>)}
    </ReportTable> : <p>No active owned-project roster overlaps this window.</p>}
    {!!data.roster_count && !data.summary.working_days && <p>No applicable working days in this window.</p>}
    {!!data.summary.working_days && data.summary.average_remaining === null &&
      <p>Some working days have unavailable free capacity because historical or staffing evidence is incomplete.</p>}
    </section>
    <section className="analytics-wide">
    <h3>Demand versus supply</h3>
    <p>Supply is limited to {projectId ? "the selected project’s authorized roster" : "your authorized portfolio roster"}.
      Employees with any verified positive free capacity on every working day count once per recorded skill. Employees and planned positions can appear in multiple rows.
      Planned positions include filled seats. These counts do not establish staffing feasibility or a staffing gap.</p>
    {data.incomplete_plans > 0 && <p>{data.incomplete_plans === 1
      ? "1 project plan has incomplete demand data."
      : `${data.incomplete_plans} project plans have incomplete demand data.`} Position counts show recorded demand.</p>}
    {!data.demand_available ? <p>Historical staffing plans are unavailable.</p> : data.demand.length ?
      <ReportTable label="Skill demand and roster supply" columns={["Mandatory skill", "Planned positions", "Available holders", "Unverified holders"]}>
        {data.demand.map(item => <tr key={item.skill}><th scope="row">{item.skill}</th><td>{item.planned_positions}</td>
          <td>{item.available_holders ?? "Unavailable"}</td><td>{item.unverified_holders ?? "Unavailable"}</td></tr>)}
      </ReportTable> : <p>No mandatory role skill demand was recorded for this window.</p>}
    </section>
    </div>
  </>;
}

export default function WorkforceAnalytics({ projects, projectsLoading, projectsError, onReloadProjects }: {
  projects: ManagerProject[]; projectsLoading: boolean; projectsError: string; onReloadProjects: () => void;
}) {
  const [period, setPeriod] = useState<Period>(30);
  const [dates, setDates] = useState(reportingWindow);
  const [query, setQuery] = useState(() => ({ ...dates, projectId: "", version: 0 }));
  const span = (Date.parse(dates.end) - Date.parse(dates.start)) / dayMs + 1;
  const dateError = !Number.isFinite(span) ? "Enter both dates." : span < 1 ? "End date must be on or after start date."
    : span > 92 ? "Choose a range of 92 days or fewer." : "";
  const [result, setResult] = useState<{ version: number; data?: AnalyticsReport; error?: string }>();
  const current = result?.version === query.version ? result : undefined;
  useEffect(() => {
    const controller = new AbortController();
    managerApi.workforceAnalytics(query.start, query.end, query.projectId, controller.signal)
      .then(data => { if (!controller.signal.aborted) setResult({ version: query.version, data }); })
      .catch(error => {
        if (!controller.signal.aborted) setResult({ version: query.version,
          error: error instanceof Error ? error.message : "Unable to load analytics." });
      });
    return () => controller.abort();
  }, [query]);
  return <section className="manager-panel workforce-capacity workforce-analytics" aria-label="Workforce Analytics">
    <h1>Workforce Analytics</h1>
    <div className="analytics-controls">
      <label>Project<select value={query.projectId} disabled={projectsLoading} onChange={event => {
        const projectId = event.target.value;
        setQuery(previous => ({ ...previous, projectId, version: previous.version + 1 }));
      }}>
        <option value="">All my projects</option>
        {projects.map(project => <option value={project.id} key={project.id}>{project.name} (#{project.id})</option>)}
      </select></label>
      <fieldset><legend>Reporting period</legend><div className="analytics-presets">
        {([...presets, "custom"] as const).map(value => <button type="button" key={value} aria-pressed={value === period}
          onClick={() => {
            setPeriod(value);
            if (value === "custom") setDates({ start: query.start, end: query.end });
            else {
              const next = reportingWindow(value);
              setDates(next);
              setQuery(previous => ({ ...previous, ...next, version: previous.version + 1 }));
            }
          }}>{value === "custom" ? "Custom" : `${value} days`}</button>)}
      </div></fieldset>
    </div>
    {projectsError && <p role="alert">Project choices are unavailable. <button type="button" onClick={onReloadProjects}>Retry projects</button></p>}
    {period === "custom" && <form className="analytics-dates" noValidate onSubmit={event => {
      event.preventDefault();
      if (!dateError) setQuery(previous => ({ ...previous, ...dates, version: previous.version + 1 }));
    }}>
      <label>Start date<input required type="date" aria-describedby="analytics-date-help" value={dates.start} onChange={event => setDates({ ...dates, start: event.target.value })} /></label>
      <label>End date<input required type="date" aria-describedby="analytics-date-help" value={dates.end} onChange={event => setDates({ ...dates, end: event.target.value })} /></label>
      <button type="submit" disabled={!!dateError}>Apply dates</button>
      <p id="analytics-date-help" aria-live="polite">{dateError || "Up to 92 calendar days, inclusive."}</p>
    </form>}
    <p className="analytics-window">{query.start} to {query.end} · Asia/Manila{period !== "custom" && " · Starts today"}</p>
    {!current && <p role="status">Loading workforce analytics…</p>}
    {current?.error && <div role="alert">{current.error} <button type="button"
      onClick={() => setQuery(previous => ({ ...previous, version: previous.version + 1 }))}>Retry</button></div>}
    {current?.data && <Report data={current.data} projectId={query.projectId} />}
  </section>;
}
