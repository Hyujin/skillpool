import { useEffect, useEffectEvent, useId, useRef, useState, type FormEvent } from "react";
import { invitationChatApi, invitationStatusLabel, type InvitationStatus, type InvitationThread } from "../api/invitationChatApi";
import { invitationOverviewApi } from "../api/invitationOverviewApi";
import "./InvitationConversation.css";

export default function InvitationConversation({ invitationId, status, onSent, trackRead = false, onRead }: {
  invitationId: number; status: InvitationStatus; onSent?: (message: string) => void;
  trackRead?: boolean; onRead?: () => void;
}) {
  const threadId = useId();
  const [open, setOpen] = useState(false);
  const [thread, setThread] = useState<InvitationThread | null>(null);
  const [refresh, setRefresh] = useState(0);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [draft, setDraft] = useState("");
  const [sending, setSending] = useState(false);
  const inFlight = useRef(false);
  const attempt = useRef<{ id: string; body: string } | null>(null);
  const currentStatus = status === "PENDING" ? thread?.status ?? status : status;

  const notifyRead = useEffectEvent(() => onRead?.());

  useEffect(() => {
    if (!open) return;
    const controller = new AbortController();
    invitationChatApi.read(invitationId, controller.signal)
      .then(async data => {
        if (controller.signal.aborted) return;
        setThread(data);
        if (!trackRead) return;
        const last = data.messages.reduce((id, outgoing) => outgoing.outgoing ? id : Math.max(id, outgoing.id), 0);
        if (!last) return;
        await invitationOverviewApi.markRead(invitationId, last, controller.signal);
        if (!controller.signal.aborted) notifyRead();
      })
      .catch(failure => { if (!controller.signal.aborted) setError(failure instanceof Error ? failure.message : "Unable to load conversation."); })
      .finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [invitationId, open, refresh, trackRead]);

  function reload() {
    setLoading(true); setError(""); setRefresh(value => value + 1);
  }

  async function send(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const body = draft.trim();
    if (inFlight.current || !body || loading || !thread || currentStatus !== "PENDING") return;
    if (attempt.current?.body !== body) attempt.current = { id: crypto.randomUUID(), body };
    inFlight.current = true;
    setSending(true); setError("");
    try {
      const message = await invitationChatApi.send(invitationId, attempt.current.id, body);
      setThread(current => current && (current.messages.some(item => item.id === message.id)
        ? current : { ...current, messages: [...current.messages, message] }));
      setDraft(""); attempt.current = null; onSent?.(message.body);
      reload();
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : "Unable to send message.");
    } finally {
      inFlight.current = false; setSending(false);
    }
  }

  return <>
    <button type="button" aria-expanded={open} aria-controls={threadId} disabled={sending} onClick={() => {
      if (!open) { setLoading(true); setError(""); }
      setOpen(value => !value);
    }}>{open ? "Hide conversation" : currentStatus === "PENDING" ? "Reply" : "View conversation"}</button>
    <div className="invitation-thread" id={threadId} hidden={!open}>
      {open && <>
        {loading && <p role="status">Loading conversation…</p>}
        {error && <p role="alert">{error}</p>}
        <button type="button" disabled={loading || sending} onClick={reload}>Refresh conversation</button>
        {thread && <>
          {thread.messages.length ? <ol aria-label="Conversation messages">
            {thread.messages.map(message => <li key={message.id} className={message.outgoing ? "invitation-message--outgoing" : undefined}>
              <div><strong>{message.sender_name}</strong> <time dateTime={message.created_at}>{new Date(message.created_at).toLocaleString()}</time></div>
              <p>{message.body}</p>
            </li>)}
          </ol> : <p>No messages yet.</p>}
          {currentStatus === "PENDING" ? <form onSubmit={send}>
            <label>Message<textarea rows={2} maxLength={2000} value={draft} disabled={sending}
              onChange={event => setDraft(event.target.value)} /></label>
            <button type="submit" disabled={loading || sending || !draft.trim()}>{sending ? "Sending…" : "Send"}</button>
          </form> : <p>{invitationStatusLabel[currentStatus]} · Conversation is read-only.</p>}
        </>}
      </>}
    </div>
  </>;
}
