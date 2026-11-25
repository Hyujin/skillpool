import { useEffect, useRef, useState } from "react";
import { authFetch } from "../api/authFetch";
import { invitationStatusLabel, type InvitationStatus } from "../api/invitationChatApi";
import EmployeeAssignmentChanges from "./EmployeeAssignmentChanges";
import InvitationConversation from "./InvitationConversation";

type ResponseStatus = "ACCEPTED" | "DECLINED";
interface Invitation {
  id: number;
  project_name: string;
  manager_name: string;
  role_name: string | null;
  allocation_percent: number | null;
  message: string | null;
  status: InvitationStatus;
  invited_at: string;
  responded_at: string | null;
  proposal_id?: string | null;
  proposed_start_date?: string | null;
  proposed_end_date?: string | null;
  dates_accepted_at?: string | null;
}

const displayDate = (value: string) => new Date(value).toLocaleDateString();

async function invitationRequest<T>(path: string, options?: RequestInit): Promise<T> {
  const response = await authFetch(`/projects/me/invitations${path}`, options);
  const body = await response.json().catch(() => null);
  if (!response.ok) throw new Error(typeof body?.detail === "string" ? body.detail : "Invitations are unavailable. Please try again.");
  return body as T;
}

export default function EmployeeInvitationInbox({ onAssignmentChanged }: { onAssignmentChanged: () => void }) {
  const [invitations, setInvitations] = useState<Invitation[]>([]);
  const [loading, setLoading] = useState(true);
  const [refresh, setRefresh] = useState(0);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [pending, setPending] = useState<number | null>(null);
  const sending = useRef(false);

  useEffect(() => {
    const controller = new AbortController();
    invitationRequest<Invitation[]>("", { signal: controller.signal })
      .then(items => {
        if (!Array.isArray(items)) throw new Error("The invitation inbox returned an invalid response.");
        if (!controller.signal.aborted) setInvitations(items);
      })
      .catch(failure => { if (!controller.signal.aborted) setError(failure instanceof Error ? failure.message : "Unable to load invitations."); })
      .finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [refresh]);

  async function respond(id: number, status: ResponseStatus) {
    if (sending.current) return;
    sending.current = true;
    setPending(id); setError(""); setNotice("");
    try {
      const result = await invitationRequest<Pick<Invitation, "id" | "status" | "responded_at">>(`/${id}`, {
        method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ status }),
      });
      if (result?.id !== id || result.status !== status || !result.responded_at) {
        throw new Error("The invitation response could not be confirmed. Refresh the inbox.");
      }
      setInvitations(items => items.map(item => item.id === id ? { ...item, ...result } : item));
      setNotice(status === "ACCEPTED" ? "Invitation accepted. No assignment was created." : "Invitation declined.");
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : "Unable to respond to the invitation.");
    } finally {
      sending.current = false; setPending(null);
    }
  }

  async function acceptDates(item: Invitation) {
    if (sending.current || !item.proposal_id) return;
    sending.current = true;
    setPending(item.id); setError(""); setNotice("");
    try {
      await invitationRequest(`/${item.id}/assignment-dates`, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ proposal_id: item.proposal_id }),
      });
      setNotice("Assignment dates confirmed. The manager can now review the assignment.");
      setRefresh(value => value + 1);
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : "Unable to confirm assignment dates.");
    } finally {
      sending.current = false; setPending(null);
    }
  }

  return <section className="dashboard-panel employee-invitation-inbox" aria-label="Project invitations">
    <EmployeeAssignmentChanges onChanged={onAssignmentChanged} />
    {loading && <p role="status">Loading invitations…</p>}
    {notice && <p role="status">{notice}</p>}
    {error && <div role="alert">
      <p>{error}</p>
      <button type="button" onClick={() => {
        setLoading(true); setError(""); setNotice(""); setRefresh(value => value + 1);
      }}>Refresh inbox</button>
    </div>}
    {!loading && !error && !invitations.length && <p>No project invitations yet.</p>}
    {!!invitations.length && <ul>
      {invitations.map(item => <li key={item.id}>
        <h2>{item.project_name}</h2>
        <p>{[item.role_name, item.allocation_percent === null ? null : `${item.allocation_percent}% allocation`].filter(Boolean).join(" · ")}</p>
        <p>Invited by {item.manager_name} · {displayDate(item.invited_at)}</p>
        {item.message && <p className="employee-invitation-message">{item.message}</p>}
        <p><strong>{invitationStatusLabel[item.status]}</strong>{item.responded_at && ` · ${displayDate(item.responded_at)}`}</p>
        {item.status === "ACCEPTED" && item.proposal_id && <>
          <p>Proposed assignment dates: {item.proposed_start_date} ? {item.proposed_end_date}</p>
          {item.dates_accepted_at ? <p>Assignment dates confirmed.</p> :
            <button type="button" disabled={pending !== null || Boolean(error)} onClick={() => void acceptDates(item)}>
              Confirm assignment dates
            </button>}
        </>}
        <div className="employee-invitation-actions">
          {item.status === "PENDING" && <>
          <button type="button" disabled={loading || pending !== null || Boolean(error)} onClick={() => void respond(item.id, "ACCEPTED")}>Accept</button>
          <button type="button" disabled={loading || pending !== null || Boolean(error)} onClick={() => void respond(item.id, "DECLINED")}>Decline</button>
          </>}
          <InvitationConversation invitationId={item.id} status={item.status} />
        </div>
      </li>)}
    </ul>}
  </section>;
}
