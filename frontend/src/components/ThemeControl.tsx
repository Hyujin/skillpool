import { useEffect, useState } from "react";

const storageKey = "skillpool-theme";
const systemQuery = "(prefers-color-scheme: dark)";
type Preference = "light" | "dark" | "system";

function readPreference(): Preference {
  try {
    const saved = localStorage.getItem(storageKey);
    if (saved === "light" || saved === "dark") return saved;
  } catch {
    // Storage can be disabled for this browser session.
  }
  return "system";
}

function applyTheme(preference: Preference, systemDark: boolean) {
  document.documentElement.dataset.theme =
    preference === "system" ? (systemDark ? "dark" : "light") : preference;
}

export default function ThemeControl() {
  const [preference, setPreference] = useState(readPreference);

  useEffect(() => {
    const system = window.matchMedia?.(systemQuery);
    if (preference !== "system") return;
    const update = () => applyTheme("system", system?.matches ?? false);
    update();
    system?.addEventListener("change", update);
    return () => system?.removeEventListener("change", update);
  }, [preference]);

  function selectPreference(next: Preference) {
    applyTheme(next, window.matchMedia?.(systemQuery)?.matches ?? false);
    setPreference(next);
    try {
      localStorage.setItem(storageKey, next);
    } catch {
      // The theme can still be changed with storage disabled.
    }
  }

  return <div className="theme-control">
    <svg className="theme-sun" aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round">
      <circle cx="12" cy="12" r="4" />
      <path d="M12 2v2m0 16v2M2 12h2m16 0h2M5 5l1.4 1.4m11.2 11.2L19 19M5 19l1.4-1.4M17.6 6.4 19 5" />
    </svg>
    <svg className="theme-moon" aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinejoin="round">
      <path d="M20.9 13.3a9 9 0 1 1-10.2-10.2 7.5 7.5 0 0 0 10.2 10.2Z" />
    </svg>
    <select aria-label="Color theme" value={preference} onChange={event => selectPreference(event.target.value as Preference)}>
      <option value="light">Light</option>
      <option value="dark">Dark</option>
      <option value="system">System</option>
    </select>
  </div>;
}
