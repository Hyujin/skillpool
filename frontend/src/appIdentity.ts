export const APP_NAME = "SkillPool";
export const APP_DESCRIPTION = "Workforce skills management and AI-assisted project staffing platform";
export const TOKEN_KEY = "skillpool_access_token";

// Workspace presentation only. API permission and resource checks are server-owned.
export function workspaceForRole(role: string): "/dashboard" | "/manager" | "/administration" | "/hr" {
  switch (role.toLowerCase()) {
    case "manager": return "/manager";
    case "admin": return "/administration";
    case "hr": return "/hr";
    default: return "/dashboard";
  }
}

// Compatibility only: migrate existing browser sessions without changing JWTs.
const LEGACY_TOKEN_KEY = "teyvatcore_access_token";
let volatileToken: string | null | undefined;

export function getAccessToken(): string | null {
  if (volatileToken !== undefined) return volatileToken;
  let legacy: string | null = null;
  try {
    const current = sessionStorage.getItem(TOKEN_KEY);
    if (current) return current;
    legacy = sessionStorage.getItem(LEGACY_TOKEN_KEY);
    if (legacy) {
      sessionStorage.setItem(TOKEN_KEY, legacy);
      sessionStorage.removeItem(LEGACY_TOKEN_KEY);
    }
  } catch {
    volatileToken = legacy;
  }
  return legacy;
}

export function clearAccessToken() {
  volatileToken = null;
  try {
    sessionStorage.removeItem(TOKEN_KEY);
    sessionStorage.removeItem(LEGACY_TOKEN_KEY);
    volatileToken = undefined;
  } catch {
    // Keep the cleared state authoritative for this page.
  }
}

export function storeAccessToken(token: string) {
  clearAccessToken();
  if (volatileToken === null) {
    volatileToken = token;
    return;
  }
  try {
    sessionStorage.setItem(TOKEN_KEY, token);
  } catch {
    volatileToken = token;
  }
}
