import { useEffect, useState, type CSSProperties } from "react";
import { managerApi, type CalendarAssignment, type ManagerProject, type StaffingCalendar } from "../../api/managerApi";
import "./ProjectStaffingTimeline.css";

const WINDOW_DAYS = 28;
const DAY_MS = 86_400_000;
const dayIndex = (date: string) => Date.parse(date) / DAY_MS;
const shiftDate = (date: string, days: number) => new Date((dayIndex(date) + days) * DAY_MS).toISOString().slice(0, 10);
const calendarDate = (value: string) => /^\d{4}-\d\d-\d\d$/.test(value) && Number.isFinite(dayIndex(value));
const weekday = new Intl.DateTimeFormat("en", { weekday: "short", timeZone: "UTC" });
const monthDay = new Intl.DateTimeFormat("en", { month: "short", day: "numeric", timeZone: "UTC" });
const manilaDate = new Intl.DateTimeFormat("en", {
  timeZone: "Asia/Manila", year: "numeric", month: "2-digit", day: "2-digit",
});

function defaultStart(project: ManagerProject) {
  const parts = Object.fromEntries(manilaDate.formatToParts(new Date()).map(part => [part.type, part.value]));
  const today = `${parts.year}-${parts.month}-${parts.day}`;
  const nearToday = shiftDate(today, -7);
  const start = project.start_date;
  const end = project.end_date;
  const anchor = end && calendarDate(end) && end < today ? shiftDate(end, 1 - WINDOW_DAYS) : nearToday;
  return start && calendarDate(start) && start > anchor ? start : anchor;
}

function statusLabel(status: string) {
  switch (status) {
    case "ACTIVE": return "Active";
    case "COMPLETED": return "Completed";
    case "CANCELLED": return "Cancelled";
    default: return status === "UNKNOWN" ? "Unknown" : status;
  }
}

function period(start: string | null, end: string | null) {
  return `${start ?? "Start unavailable"} to ${end ?? "End unavailable"}`;
}

function assignmentLabel(item: CalendarAssignment) {
  return [statusLabel(item.status), item.allocation_percent === null ? "Allocation unavailable" : `${item.allocation_percent}%`,
    item.evidence === "verified" ? "Verified terms" : item.evidence === "scheduled" ? "Scheduled" : null].filter(Boolean).join(" · ");
}

const intervalKey = (item: CalendarAssignment) => `${item.assignment_id}:${item.visible_start}`;

function TimelineRows({ calendar }: { calendar: StaffingCalendar }) {
  const startIndex = dayIndex(calendar.start);
  const count = dayIndex(calendar.end) - startIndex + 1;
  const days = Array.from({ length: count }, (_, i) => {
    const date = new Date((startIndex + i) * DAY_MS);
    const weekend = [0, 6].includes(date.getUTCDay());
    return { date, weekend };
  });

  return <>
    <div className="project-timeline-scroll" tabIndex={0} role="region" aria-label="Scrollable assignment timeline">
      <div className="project-timeline-grid" style={{ "--timeline-days": count } as CSSProperties} aria-hidden="true">
        <div className="project-timeline-row project-timeline-header">
          <span className="project-timeline-person">Employee / Role</span>
          {days.map(({ date, weekend }, i) => <span key={i} className={weekend ? "project-timeline-weekend" : undefined}>
            {monthDay.format(date)}<br />{weekday.format(date)}
          </span>)}
        </div>
        {calendar.assignments.map(item => <div className="project-timeline-row" key={intervalKey(item)}>
          <div className="project-timeline-person"><strong>{item.employee_name}</strong><span>{item.role}</span>
            <span>{period(item.scheduled_start, item.scheduled_end)}</span>
            {item.effective_end && <span>Effective through {item.effective_end}</span>}
          </div>
          {days.map(({ weekend }, i) => weekend && <span key={i} className="project-timeline-weekend" style={{ gridColumn: i + 2 }} />)}
          {item.visible_start && item.visible_end ? <div className="project-timeline-bar" data-status={item.status}
            data-evidence={item.evidence}
            style={{ gridColumn: `${dayIndex(item.visible_start) - startIndex + 2} / ${dayIndex(item.visible_end) - startIndex + 3}` }}>
            {assignmentLabel(item)}
          </div> : <span className="project-timeline-no-interval">{assignmentLabel(item)} · {item.interval_note}</span>}
        </div>)}
      </div>
    </div>
    <ul className="project-timeline-fallback" aria-label="Assignment date details">
      {calendar.assignments.map(item => <li key={intervalKey(item)}>
        <strong>{item.employee_name}</strong> · {item.role} · {assignmentLabel(item)}
        <div>Scheduled: {period(item.scheduled_start, item.scheduled_end)}</div>
        {item.visible_start && item.visible_end && <div>Visible interval: {period(item.visible_start, item.visible_end)}</div>}
        {item.effective_end && <div>Recorded effective end: {item.effective_end}</div>}
        {item.interval_note && <div>{item.interval_note}</div>}
      </li>)}
    </ul>
  </>;
}

export default function ProjectStaffingTimeline({ project }: { project: ManagerProject }) {
  const [start, setStart] = useState(() => defaultStart(project));
  const end = shiftDate(start, WINDOW_DAYS - 1);
  const [retry, setRetry] = useState(0);
  const [result, setResult] = useState<{ projectId: number; start: string; retry: number; data?: StaffingCalendar; error?: string } | null>(null);
  const current = result?.projectId === project.id && result.start === start && result.retry === retry ? result : null;
  const data = current?.data;

  useEffect(() => {
    const controller = new AbortController();
    managerApi.staffingCalendar(project.id, start, end, controller.signal)
      .then(data => { if (!controller.signal.aborted) setResult({ projectId: project.id, start, retry, data }); })
      .catch(failure => {
        if (!controller.signal.aborted) setResult({ projectId: project.id, start, retry, error: failure instanceof Error ? failure.message : "Unable to load the timeline." });
      });
    return () => controller.abort();
  }, [project.id, start, end, retry]);

  return <section className="manager-panel project-timeline" aria-label="Staffing timeline">
    <h2>Staffing timeline</h2>
    <p>Project period: {period(data ? data.project_start : project.start_date, data ? data.project_end : project.end_date)}</p>
    <div className="project-timeline-controls">
      <button type="button" onClick={() => setStart(shiftDate(start, -WINDOW_DAYS))}>Previous 28 days</button>
      <span aria-live="polite">{period(start, end)}</span>
      <button type="button" onClick={() => setStart(shiftDate(start, WINDOW_DAYS))}>Next 28 days</button>
    </div>
    <p className="project-timeline-legend">{data?.timezone ?? "Asia/Manila"} · Daily scale · Sat/Sun are weekends</p>
    {!current && <p role="status">Loading staffing timeline...</p>}
    {current?.error && <div role="alert">{current.error} <button type="button" onClick={() => setRetry(value => value + 1)}>Retry</button></div>}
    {data && (data.assignments.length ? <TimelineRows calendar={data} /> : <p>No confirmed assignments in this window.</p>)}
  </section>;
}
