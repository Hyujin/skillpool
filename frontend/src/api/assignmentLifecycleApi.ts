import { authFetch } from "./authFetch";

export async function assignmentRequest<T>(path: string, options?: RequestInit): Promise<T> {
  const response = await authFetch(path, options);
  if (response.status === 204) return undefined as T;
  const body = await response.json().catch(() => null);
  if (!response.ok) throw new Error(typeof body?.detail === "string" ? body.detail : "Assignment request failed.");
  if (body === null) throw new Error("The assignment service returned an invalid response.");
  return body as T;
}

export const assignmentJson = (body: object): RequestInit => ({
  method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
});

export const terms = (start: string | null, end: string | null, allocation: number | null) =>
  [start && end ? start + " to " + end : "Dates unavailable",
    allocation === null ? "Allocation unavailable" : allocation + "% allocation"].join(" · ");
