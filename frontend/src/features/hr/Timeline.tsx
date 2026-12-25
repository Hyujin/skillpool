import { businessDate } from "./employmentPresentation";
import { Status } from "../../components/Status";
import { useEffect, useMemo, useState } from "react";
import { authFetch } from "../../api/authFetch";
import type { Summary, Entry, ReportingEntry } from "./EmploymentLifecycle";

type Event = { day: string; title: string; detail?: string; corrected?: boolean; end?: string | null };
type Page<T> = { records: T[]; next_cursor: number | null };

async function timeline(path: string, summary: Summary, signal: AbortSignal) {
  const base = "/hr" + path + "/employment";
  async function rows<T>(suffix: string) {
    const all: T[] = [];
    let before: number | null = null;
    do {
      const response = await authFetch(base + suffix + (before ? "&before=" + before : ""), {signal});
      if (!response.ok) throw new Error("Timeline unavailable.");
      const page: Page<T> = await response.json();
      all.push(...(page.records ?? []));
      before = page.next_cursor;
    } while (before);
    return all;
  }
  const history = (kind: string) => rows<Entry>("/history?kind=" + kind);
  const [events, placements, corrections, historical, episodes] = await Promise.all([
    history("events"), history("placements"), summary.date_corrections_available ? history("corrections") : [],
    summary.historical_corrections_available ? history("historical_corrections") : [],
    history("episodes&timeline=true"),
  ]);
  const result: Event[] = [];
  const labels: Record<string,string> = {commenced:"Employment started", moved:"Department or position changed",
    separated:"Employment ended", rehired:"Rehired", reconciled:"HR employment confirmed"};
  for (const e of events) if (e.operation && e.effective_on) result.push({
    day:e.effective_on, title:labels[e.operation] ?? e.operation.replaceAll("_"," "), detail:e.separation_category,
  });
  for (const p of placements) if (p.effective_on) result.push({
    day:p.effective_on, title:"Position", detail:[p.job_title,p.department_name,p.unit_name].filter(Boolean).join(" · "), end:p.ends_before,
  });
  for (const c of [...corrections,...historical]) if (c.recorded_at) result.push({
    day:new Date(c.recorded_at).toLocaleDateString("sv-SE",{timeZone:"Asia/Manila"}),
    title:(c.kind?.replaceAll("_"," ") ?? "Separation date") + " correction", corrected:true,
  });
  const periods = episodes.flatMap(episode=>episode.classification_periods ?? []);
  for (const period of periods.length ? periods : summary.classification_periods ?? []) result.push({
    day:period.starts_on,title:"Employment classification",detail:period.classification?.replaceAll("_"," "),end:period.ends_before,
  });
  const notices = new Set(episodes.map(episode=>episode.notice_received_on));
  if (summary.notice_received_on) notices.add(summary.notice_received_on);
  for (const day of notices) if (day) result.push({day,title:"Resignation notice received"});
  for (const episode of episodes) {
    if (!summary.reporting_available) break;
    const managers = await rows<ReportingEntry>("/" + episode.id + "/reporting?limit=20");
    for (const m of managers) {
      result.push({day:m.effective_on,title:"Reporting manager",detail:m.manager_name,end:m.ends_before});
      if (m.terminated_on) result.push({day:m.terminated_on,title:"Reporting assignment ended",detail:m.manager_name});
      for (const c of m.corrections ?? []) result.push({day:c.starts_on,title:"Reporting correction",detail:c.manager_name,corrected:true});
    }
  }
  return result.sort((a,b)=>b.day.localeCompare(a.day));
}

export default function Timeline({path,summary,preview=false}:{path:string;summary:Summary;preview?:boolean}) {
  const [revision, retry] = useState(0);
  const [limit, setLimit] = useState(12);
  const request = useMemo(() => ({ path, summary, revision }), [path, summary, revision]);
  const [result, setResult] = useState<{ request: typeof request; events: Event[] | null }>();
  useEffect(() => {
    const controller = new AbortController();
    timeline(request.path, request.summary, controller.signal).then(items => {
      if (!controller.signal.aborted) setResult({ request, events: items });
    }, () => {
      if (!controller.signal.aborted) setResult({ request, events: null });
    });
    return () => controller.abort();
  }, [request]);
  if (result?.request !== request) return <p role="status">Loading timeline…</p>;
  const { events } = result;
  if (!events) return <p role="alert">Could not load the complete timeline. <button onClick={() => retry(v => v + 1)}>Retry timeline</button></p>;
  if (!events.length) return <p>No employment activity visible yet.</p>;
  const visible = preview ? events.filter(e=>e.day<=summary.as_of).slice(0,3) : events.slice(0,limit);
  if (!visible.length) return <p>Only scheduled activity is available.</p>;
  return <><ol className="hr-timeline">{visible.map((e,index)=><li key={index}>
    <time dateTime={e.day}>{businessDate(e.day)}</time>
    <div><strong>{e.title}</strong>{e.detail && <p>{e.detail}</p>}</div>
    <Status tone={e.day > summary.as_of && !e.corrected ? "info" : "success"}>{e.corrected ? "Corrected" : e.day>summary.as_of ? "Scheduled" :
      e.end===null || (e.end && e.end>summary.as_of) ? "Current" : "Completed"}</Status>
  </li>)}</ol>
  {!preview && events.length>limit && <button onClick={()=>setLimit(v=>v+12)}>Show older activity</button>}</>;
}
