/**
 * Module: authFetch.ts
 * Project: SkillPool
 * Description: Fetch wrapper that attaches the access token and handles expiry.
 * Revision History:
 *   2026-11-10 | Initial creation | Add authenticated fetch helper | Eugene Cortes
 */

import { getAccessToken, clearAccessToken } from "../appIdentity";

const configuredApiBase = import.meta.env.VITE_API_BASE_URL?.trim().replace(/\/+$/, "");
const useDevProxy = import.meta.env.DEV && import.meta.env.MODE !== "test";
export const API_BASE_URL = configuredApiBase || (useDevProxy ? "/api" : "http://127.0.0.1:8000");
export const SESSION_ENDED = "skillpool-session-ended";

export async function accountInactive(response: Response) {
  return response.status === 403 &&
    (await response.clone().json().catch(() => null))?.detail?.code === "ACCOUNT_INACTIVE";
}

export async function employmentAccessDenied(response: Response): Promise<string | undefined> {
  if (response.status !== 403) return undefined;
  const detail = (await response.clone().json().catch(() => null))?.detail;
  return ["EMPLOYMENT_INELIGIBLE", "REACTIVATION_REQUIRED", "ACCOUNT_CLASSIFICATION_REQUIRED",
    "EMPLOYMENT_SESSION_EXPIRED"].includes(detail?.code) ? detail.message : undefined;
}

function endSession(token: string | null, message?: string) {
  if (getAccessToken() !== token) return;
  clearAccessToken();
  window.dispatchEvent(new CustomEvent(SESSION_ENDED,{detail:message}));
}

// [START] API-001: Define session expiry error
export class SessionExpiredError extends Error {
  constructor() {
    super("Your session has expired. Please log in again.");
  }
}
// [END] API-001

// [START] API-002: Authenticated fetch
export async function authFetch(
  path: string,
  options: RequestInit = {},
): Promise<Response> {
  const token = getAccessToken();

  if (!token) {
    endSession(null);
    throw new SessionExpiredError();
  }

  const headers = new Headers(options.headers);
  headers.set("Authorization", `Bearer ${token}`);

  const response = await fetch(`${API_BASE_URL}${path}`, {
    ...options,
    headers,
  });

  const employmentError=await employmentAccessDenied(response);
  if (response.status === 401 || await accountInactive(response) || employmentError) {
    endSession(token,employmentError);
    throw new SessionExpiredError();
  }

  return response;
}
// [END] API-002
