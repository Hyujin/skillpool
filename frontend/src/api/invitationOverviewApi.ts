import { authFetch } from "./authFetch";
import type { SentInvitation } from "./invitationChatApi";

export type InboxFilter = "all" | "pending" | "accepted" | "declined" | "unread";
export interface InboxItem extends Omit<SentInvitation, "invited_at"> {
  project_name: string; last_activity: string; unread: boolean;
}
export interface InboxPage { items: InboxItem[]; has_more: boolean; unread_count: number }
export interface RoleProgress {
  role: string; staffing_index: number; needed: number; accepted: number; pending: number; declined: number; remaining: number;
}
export interface StaffingProgress extends Omit<RoleProgress, "role" | "staffing_index"> {
  assignments: number; roles: RoleProgress[];
}

async function load<T>(path: string, signal: AbortSignal): Promise<T> {
  const response = await authFetch(path, { signal });
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    throw new Error(typeof body?.detail === "string" ? body.detail : "Invitation information is unavailable.");
  }
  return response.json() as Promise<T>;
}

export const invitationOverviewApi = {
  inbox: (state: InboxFilter, q: string, page: number, signal: AbortSignal) =>
    load<InboxPage>(`/manager/invitations?${new URLSearchParams({ state, q, page: String(page) })}`, signal),
  progress: (id: number, signal: AbortSignal) =>
    load<StaffingProgress>(`/manager/projects/${id}/staffing-progress`, signal),
  markRead: async (id: number, messageId: number, signal: AbortSignal) => {
    const response = await authFetch(`/manager/invitations/${id}/read`, {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ message_id: messageId }), signal,
    });
    if (!response.ok) throw new Error("Unable to mark the conversation as read.");
  },
};
