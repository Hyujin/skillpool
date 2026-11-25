import { authFetch } from "./authFetch";

export type InvitationStatus = "PENDING" | "ACCEPTED" | "DECLINED" | "EXPIRED" | "CANCELED";
export const invitationStatusLabel: Record<InvitationStatus, string> = {
  PENDING: "Pending", ACCEPTED: "Accepted", DECLINED: "Declined", EXPIRED: "Expired", CANCELED: "Canceled",
};
export interface InvitationMessage {
  id: number;
  sender_name: string;
  outgoing: boolean;
  body: string;
  created_at: string;
}
export interface InvitationThread {
  status: InvitationStatus;
  messages: InvitationMessage[];
}
export interface SentInvitation {
  id: number;
  employee_name: string;
  role_name: string | null;
  allocation_percent: number | null;
  status: InvitationStatus;
  invited_at: string;
  latest_message: string | null;
}

async function request<T>(path: string, options?: RequestInit): Promise<T> {
  const response = await authFetch(path, options);
  const body = await response.json().catch(() => null);
  if (!response.ok) throw new Error(typeof body?.detail === "string" ? body.detail : "Invitation request failed.");
  if (body === null) throw new Error("The invitation service returned an invalid response.");
  return body as T;
}

export const invitationChatApi = {
  sent: (projectId: number, signal: AbortSignal) =>
    request<SentInvitation[]>(`/manager/projects/${projectId}/invitations`, { signal }),
  read: (id: number, signal: AbortSignal) =>
    request<InvitationThread>(`/projects/invitations/${id}/messages`, { signal }),
  send: (id: number, clientId: string, body: string) =>
    request<InvitationMessage>(`/projects/invitations/${id}/messages`, {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ client_message_id: clientId, body }),
    }),
};
