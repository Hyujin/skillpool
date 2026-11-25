import { useEffect, useState, type RefObject } from "react";
import { invitationChatApi, invitationStatusLabel, type SentInvitation } from "../api/invitationChatApi";
import InvitationConversation from "./InvitationConversation";

export default function SentInvitations({ projectId, detailsRef, roleFilter, onClearRole }: {
  projectId: number; detailsRef: RefObject<HTMLDetailsElement | null>; roleFilter: string | null; onClearRole: () => void;
}) {
  const [open, setOpen] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [refresh, setRefresh] = useState(0);
  const [invitations, setInvitations] = useState<SentInvitation[]>([]);
  useEffect(() => {
    if (!open) return;
    const controller = new AbortController();
    invitationChatApi.sent(projectId, controller.signal)
      .then(rows => { if (!controller.signal.aborted) setInvitations(rows); })
      .catch(failure => { if (!controller.signal.aborted) setError(failure instanceof Error ? failure.message : "Unable to load invitations."); })
      .finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [open, projectId, refresh]);

  return <details ref={detailsRef} className="sent-invitations" onToggle={event => {
    const expanded = event.currentTarget.open;
    if (expanded) { setLoading(true); setError(""); }
    setOpen(expanded);
  }}>
    <summary>Sent Invitations</summary>
      <button type="button" disabled={loading} onClick={() => {
        setLoading(true); setError(""); setRefresh(value => value + 1);
      }}>Refresh invitations</button>
      {loading && <p role="status">Loading invitations…</p>}
      {error && <p role="alert">{error}</p>}
      {open && !loading && !error && !invitations.length && <p>No invitations sent for this project.</p>}
      {roleFilter && <p>{roleFilter} <button type="button" onClick={onClearRole}>Show all roles</button></p>}
      {roleFilter && !loading && !error && !invitations.some(item => item.role_name?.trim().toLowerCase() === roleFilter.toLowerCase()) &&
        <p>No invitations for this role.</p>}
      <ul className="sent-invitation-list">{invitations.filter(item =>
        !roleFilter || item.role_name?.trim().toLowerCase() === roleFilter.toLowerCase()).map(item => <li key={item.id}>
        <strong>{item.employee_name}</strong>
        <p>{[item.role_name, item.allocation_percent === null ? null : `${item.allocation_percent}% allocation`,
          invitationStatusLabel[item.status], new Date(item.invited_at).toLocaleDateString()].filter(Boolean).join(" · ")}</p>
        {item.latest_message && <p className="sent-invitation-preview">{item.latest_message}</p>}
        <InvitationConversation invitationId={item.id} status={item.status} trackRead onSent={message =>
          setInvitations(previous => previous.map(row => row.id === item.id ? { ...row, latest_message: message.slice(0, 160) } : row))} />
      </li>)}</ul>
  </details>;
}
