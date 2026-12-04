import { useEffect, useState } from "react";
import { authFetch } from "../../api/authFetch";

type Task = {
  id: number; employee_name: string; role: string | null; ends_before: string;
  assignment_status: string; status: "pending" | "in_progress" | "complete";
  version: number; requires_release: boolean;
  date_corrected?: boolean;
};
type TaskPage = { records: Task[]; next_cursor: number | null };
const labels = { pending: "Pending", in_progress: "In progress", complete: "Complete" };

export default function ProjectOffboarding({ projectId, assignmentRevision }: {
  projectId: number; assignmentRevision: number;
}) {
  const path = `/manager/projects/${projectId}/offboarding`;
  const [page, setPage] = useState<TaskPage>();
  const [cursor, setCursor] = useState<number[]>([0]);
  const [revision, setRevision] = useState(0);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const after = cursor.at(-1);
  useEffect(() => {
    const controller = new AbortController();
    authFetch(`${path}?cursor=${after}`, { signal: controller.signal }).then(async response => {
      if (!response.ok) throw new Error("Project offboarding could not be loaded.");
      const result = await response.json();
      if (!controller.signal.aborted) setPage(result);
    }).catch(failure => {
      if (!controller.signal.aborted) setError(failure.message);
    });
    return () => controller.abort();
  }, [path, after, revision, assignmentRevision]);

  async function update(task: Task, status: "in_progress" | "complete") {
    if (busy || (status === "complete" && !window.confirm("Mark the handover complete? Assignment status will stay unchanged."))) return;
    setBusy(true);
    setError("");
    try {
      const response = await authFetch(`${path}/${task.id}`, {
        method: "PATCH", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ status, version: task.version }),
      });
      const result = await response.json();
      if (!response.ok) throw new Error(result.detail || "Handover could not be saved.");
      setRevision(value => value + 1);
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : "Handover could not be saved.");
    } finally {
      setBusy(false);
    }
  }

  return <section className="hr-panel">
    <h3>Project offboarding</h3>
    {error && <p role="alert">{error}</p>}
    {!page && !error && <p role="status">Loading offboarding…</p>}
    {page && !page.records.length && <p>No project handovers to display.</p>}
    {!!page?.records.length && <ul className="hr-records">{page.records.map(task => <li key={task.id}>
      <div><strong>{task.employee_name}</strong>{task.role && ` · ${task.role}`}
        <div>First day no longer employed {task.ends_before}</div>
        <div>{labels[task.status]} · Assignment {task.assignment_status.toLowerCase()}</div>
        {task.date_corrected && <div>Employment end date was corrected. Review the handover and assignment dates.</div>}
        {task.requires_release && <div>Assignment still open after separation. Review it in Confirmed assignments.</div>}
      </div>
      <div className="hr-actions">
        {task.status === "pending" && <button disabled={busy} onClick={() => update(task, "in_progress")}>Start handover</button>}
        {task.status !== "complete" && <button disabled={busy} onClick={() => update(task, "complete")}>Complete handover</button>}
      </div>
    </li>)}</ul>}
    <div className="hr-actions">
      {cursor.length > 1 && <button type="button" onClick={() => { setPage(undefined); setCursor(cursor.slice(0, -1)); }}>Previous</button>}
      {page?.next_cursor != null && <button type="button" onClick={() => {
        const next = page.next_cursor;
        if (next != null) { setPage(undefined); setCursor([...cursor, next]); }
      }}>Next</button>}
      {error && <button type="button" onClick={() => { setError(""); setRevision(value => value + 1); }}>Refresh</button>}
    </div>
  </section>;
}
