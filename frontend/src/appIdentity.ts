export const APP_NAME = "SkillPool";
export const APP_DESCRIPTION = "Workforce skills management and AI-assisted project staffing platform";
export const TOKEN_KEY = "skillpool_access_token";

// Compatibility only: migrate existing browser sessions without changing JWTs.
const LEGACY_TOKEN_KEY = "teyvatcore_access_token";

export function getAccessToken(): string | null {
  const current = sessionStorage.getItem(TOKEN_KEY);
  if (current) return current;
  const legacy = sessionStorage.getItem(LEGACY_TOKEN_KEY);
  if (legacy) {
    sessionStorage.setItem(TOKEN_KEY, legacy);
    sessionStorage.removeItem(LEGACY_TOKEN_KEY);
  }
  return legacy;
}

export function clearAccessToken() {
  sessionStorage.removeItem(TOKEN_KEY);
  sessionStorage.removeItem(LEGACY_TOKEN_KEY);
}

export function storeAccessToken(token: string) {
  clearAccessToken();
  sessionStorage.setItem(TOKEN_KEY, token);
}
