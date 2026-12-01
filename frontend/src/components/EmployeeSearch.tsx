import { useEffect, useRef, useState, type FormEvent, type Ref } from "react";
import { managerApi, type DirectoryEmployee, type ManagerProject, type RecommendationProject } from "../api/managerApi";
import InvitationDialog from "./InvitationDialog";
import "./EmployeeSearch.css";

export default function EmployeeSearch({ project, projects, staffingIndex, allocation, focusRef }: {
  project: RecommendationProject; projects: ManagerProject[]; staffingIndex: number; allocation: number; focusRef?: Ref<HTMLElement>;
}) {
  const request = useRef<AbortController | null>(null);
  const [query, setQuery] = useState("");
  const [results, setResults] = useState<DirectoryEmployee[] | null>(null);
  const [searching, setSearching] = useState(false);
  const [error, setError] = useState("");
  const [employee, setEmployee] = useState<DirectoryEmployee | null>(null);
  useEffect(() => () => request.current?.abort(), []);

  function updateQuery(value: string) {
    request.current?.abort();
    setQuery(value); setResults(null); setError(""); setSearching(false);
  }

  async function search(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const term = query.trim();
    if (term.length < 2) return;
    request.current?.abort();
    const controller = new AbortController();
    request.current = controller;
    setSearching(true); setResults(null); setError("");
    try {
      const matches = await managerApi.searchEmployees(term, controller.signal);
      if (!controller.signal.aborted) setResults(matches);
    } catch (failure) {
      if (!controller.signal.aborted) setError(failure instanceof Error ? failure.message : "Unable to search employees.");
    } finally {
      if (!controller.signal.aborted) setSearching(false);
    }
  }

  return <section className="employee-search" aria-label="Employee Search" ref={focusRef} tabIndex={focusRef ? -1 : undefined}>
    <form onSubmit={search}>
      <input type="search" aria-label="Employee name" placeholder="Search employees by name..."
        maxLength={100} value={query} onChange={event => updateQuery(event.target.value)} />
      <button type="submit" disabled={searching || query.trim().length < 2}>Search</button>
      {query && <button type="button" onClick={() => updateQuery("")}>Clear</button>}
    </form>
    {searching && <p role="status">Searching employees…</p>}
    {error && <p role="alert" className="manager-error">{error}</p>}
    {results && (results.length ? <ul className="employee-search-results">{results.map(match => <li key={match.employee_id}>
      <div><strong>{match.display_name}</strong>
        <p>{[match.job_title, match.seniority, `Employee #${match.employee_id}`].filter(Boolean).join(" · ")}</p>
      </div>
      <button type="button" aria-label={`Invite ${match.display_name}, Employee #${match.employee_id}`}
        onClick={() => setEmployee(match)}>Invite</button>
    </li>)}</ul> : <p role="status">No employees found.</p>)}
    {employee && <InvitationDialog onClose={() => setEmployee(null)} directory={{
      employee, projects: projects.filter(item => !["Completed", "Cancelled"].includes(item.status)),
      projectId: project.id, staffingIndex,
      allocation: Number.isInteger(allocation) && allocation >= 1 && allocation <= 100 ? allocation : 100,
    }} />}
  </section>;
}
