import type { ReactNode } from "react";
import "./Status.css";

const icons = {
  success: "M4 10l4 4 8-8",
  attention: "M10 5v5l3 2",
  info: "M10 9v5m0-8v.25",
  danger: "M10 5v6m0 3v.25",
  neutral: "M6 10h8",
};

type Tone = keyof typeof icons;

// Use workflow codes, never translated labels. Unknown states stay neutral.
const tones = new Map<string, Tone>();
function group(tone: Tone, ...codes: string[]) {
  for (const code of codes) tones.set(code, tone);
}
group("success", "active", "approved", "verified", "created", "linked", "valid", "completed",
  "corrected", "reviewed", "separated", "ELIGIBLE");
group("attention", "pending", "returned", "unverified", "stale", "pending_activation",
  "REACTIVATION_REQUIRED", "ACCOUNT_CLASSIFICATION_REQUIRED", "EMPLOYMENT_INELIGIBLE");
group("info", "planning", "scheduled", "separation_scheduled");
group("danger", "rejected", "failed", "invalid", "conflict");

export function Status({ state, tone, children }: {
  state?: string | null; tone?: Tone; children: ReactNode;
}) {
  const appearance = tone ?? tones.get(state ?? "") ?? "neutral";
  return <span className="semantic-status" data-tone={appearance}>
    <svg aria-hidden="true" viewBox="0 0 20 20" width="16" height="16" fill="none"
      stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
      <circle cx="10" cy="10" r="8.5" /><path d={icons[appearance]} />
    </svg>
    <span>{children}</span>
  </span>;
}
