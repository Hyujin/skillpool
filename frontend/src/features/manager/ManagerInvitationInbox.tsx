import { useEffect, useState, type FormEvent } from "react";
import { invitationOverviewApi, type InboxFilter, type InboxPage } from "../../api/invitationOverviewApi";
import { invitationStatusLabel } from "../../api/invitationChatApi";
import InvitationConversation from "../../components/InvitationConversation";
import "./InvitationOverview.css";

export default function ManagerInvitationInbox({ onUnread }: { onUnread: (count: number) => void }) {
  const [filter, setFilter] = useState<InboxFilter>("all");
  const [input, setInput] = useState("");
  const [query, setQuery] = useState("");
  const [page, setPage] = useState(1);
  const [refresh, setRefresh] = useState(0);
  const [result, setResult] = useState<InboxPage | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  useEffect(() => {
    const controller = new AbortController();
    invitationOverviewApi.inbox(filter, query, page, controller.signal)
      .then(data => {
        if (controller.signal.aborted) return;
        setResult(data);
      })
      .catch(failure => { if (!controller.signal.aborted) setError(failure instanceof Error ? failure.message : "Unable to load invitations."); })
      .finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [filter, query, page, refresh]);
  useEffect(() => {
    if (result) onUnread(result.unread_count);
  }, [result, onUnread]);

  function reload() { setLoading(true); setError(""); setRefresh(value => value + 1); }
  function search(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setQuery(input.trim()); setPage(1); reload();
  }

  return <section className="manager-panel invitation-overview" aria-label="Invitations / Inbox">
    <h1>Invitations / Inbox</h1>
    <form className="invitation-overview-controls" onSubmit={search}>
      <label>Search invitations<input type="search" placeholder="Employee or project name" maxLength={100}
        value={input} onChange={event => setInput(event.target.value)} /></label>
      <button type="submit">Search</button>
      <label>Status<select value={filter} onChange={event => {
        setFilter(event.target.value as InboxFilter); setPage(1); setResult(null); reload();
      }}>
        <option value="all">All</option><option value="pending">Awaiting response</option>
        <option value="accepted">Accepted</option><option value="declined">Declined</option>
        <option value="unread">New replies</option>
      </select></label>
      <button type="button" onClick={reload}>Refresh inbox</button>
    </form>
    {loading && <p role="status">Loading invitations...</p>}
    {error && <p role="alert">{error}</p>}
    {!loading && !error && !result?.items.length && <p>No invitations match these filters.</p>}
    <ul className="invitation-overview-list">{result?.items.map(item => <li key={item.id}>
      <strong>{item.employee_name}</strong> <span>{item.project_name}</span>
      {item.unread && <strong className="invitation-unread">New reply</strong>}
      <p>{[item.role_name, item.allocation_percent === null ? null : `${item.allocation_percent}% allocation`,
        invitationStatusLabel[item.status], new Date(item.last_activity).toLocaleString()].filter(Boolean).join(" · ")}</p>
      {item.latest_message && <p className="sent-invitation-preview">{item.latest_message}</p>}
      <InvitationConversation invitationId={item.id} status={item.status} trackRead onRead={() => {
        setResult(current => current?.items.some(entry => entry.id === item.id && entry.unread)
          ? { ...current, unread_count: Math.max(0, current.unread_count - 1),
            items: current.items.map(entry => entry.id === item.id ? { ...entry, unread: false } : entry) }
          : current);
      }} onSent={message => setResult(current => current && ({ ...current,
        items: current.items.map(entry => entry.id === item.id ? { ...entry, latest_message: message.slice(0, 160),
          last_activity: new Date().toISOString() } : entry) }))} />
    </li>)}</ul>
    {(page > 1 || result?.has_more) && <div className="invitation-overview-controls">
      <button type="button" disabled={loading || page === 1} onClick={() => { setResult(null); setPage(page - 1); reload(); }}>Previous</button>
      <span>Page {page}</span>
      <button type="button" disabled={loading || !result?.has_more} onClick={() => { setResult(null); setPage(page + 1); reload(); }}>Next</button>
    </div>}
  </section>;
}
