import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { APP_NAME, TOKEN_KEY, getAccessToken, clearAccessToken, storeAccessToken } from "./appIdentity";

const legacyKey = "teyvatcore_access_token";
beforeEach(() => clearAccessToken());
afterEach(() => { vi.restoreAllMocks(); clearAccessToken(); });

it("uses SkillPool branding and the new session identifier", () => {
  expect(APP_NAME).toBe("SkillPool");
  expect(TOKEN_KEY).toBe("skillpool_access_token");
  expect(getAccessToken()).toBeNull();
});

it("preserves an existing legacy session without changing its token", () => {
  sessionStorage.setItem(legacyKey, "existing-session");
  expect(getAccessToken()).toBe("existing-session");
  expect(sessionStorage.getItem(TOKEN_KEY)).toBe("existing-session");
  expect(sessionStorage.getItem(legacyKey)).toBeNull();
});

it("prefers a current session over a stale legacy token", () => {
  sessionStorage.setItem(legacyKey, "old-session");
  sessionStorage.setItem(TOKEN_KEY, "current-session");
  expect(getAccessToken()).toBe("current-session");
});

it("clears both identifiers on logout or rejected authentication", () => {
  sessionStorage.setItem(legacyKey, "old-session");
  sessionStorage.setItem(TOKEN_KEY, "current-session");
  clearAccessToken();
  expect(sessionStorage.length).toBe(0);
});

it("stores new logins only under the SkillPool identifier", () => {
  sessionStorage.setItem(legacyKey, "old-session");
  storeAccessToken("new-session");
  expect(sessionStorage.getItem(TOKEN_KEY)).toBe("new-session");
  expect(sessionStorage.getItem(legacyKey)).toBeNull();
});

it("keeps a verified login usable without browser storage and clears it on logout", () => {
  const blocked = () => { throw new DOMException("Storage denied", "SecurityError"); };
  vi.spyOn(Storage.prototype, "getItem").mockImplementation(blocked);
  vi.spyOn(Storage.prototype, "setItem").mockImplementation(blocked);
  vi.spyOn(Storage.prototype, "removeItem").mockImplementation(blocked);
  expect(getAccessToken()).toBeNull();
  storeAccessToken("verified-token");
  expect(getAccessToken()).toBe("verified-token");
  clearAccessToken();
  expect(getAccessToken()).toBeNull();
});

it("does not resurrect a stale stored token when removal fails", () => {
  sessionStorage.setItem(TOKEN_KEY, "stale-token");
  vi.spyOn(Storage.prototype, "removeItem").mockImplementation(() => { throw new DOMException("Blocked"); });
  clearAccessToken();
  expect(getAccessToken()).toBeNull();
});
