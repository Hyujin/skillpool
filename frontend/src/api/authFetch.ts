/**
 * Module: authFetch.ts
 * Project: SkillPool
 * Description: Fetch wrapper that attaches the access token and handles expiry.
 * Revision History:
 *   2026-11-10 | Initial creation | Add authenticated fetch helper | Eugene Cortes
 */

const API_BASE_URL = "http://127.0.0.1:8000";
import { getAccessToken, clearAccessToken } from "../appIdentity";
const LOGIN_PATH = "/login"; // change to your real login route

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
    window.location.assign(LOGIN_PATH);
    throw new SessionExpiredError();
  }

  const headers = new Headers(options.headers);
  headers.set("Authorization", `Bearer ${token}`);

  const response = await fetch(`${API_BASE_URL}${path}`, {
    ...options,
    headers,
  });

  if (response.status === 401) {
    clearAccessToken();
    window.location.assign(LOGIN_PATH);
    throw new SessionExpiredError();
  }

  return response;
}
// [END] API-002