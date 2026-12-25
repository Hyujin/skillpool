export const accountLabels: Record<string, string> = {
  no_account: "No account linked", pending_activation: "Pending activation",
  active: "Active account", inactive: "Inactive account",
};

export const employmentStatuses = {
  pre_employment: "Pre-employment", scheduled: "Scheduled commencement", active: "Active employment",
  separation_scheduled: "Separation scheduled", separated: "Separated",
};

export const exceptionLabels = {
  awaiting_reconciliation: "Employment authority needs confirmation",
  legacy_status: "Legacy status differs from HR employment",
  open_offboarding: "Assignment remains open after separation",
  history_corrected: "Historical correction needs review",
};

export type ExceptionKind = keyof typeof exceptionLabels;

export function focusHeading(heading: HTMLHeadingElement | null) {
  heading?.focus({ preventScroll: heading.tagName === "H2" });
}

export function lastEmployedDay(exclusiveEnd: string) {
  const day = new Date(`${exclusiveEnd}T00:00:00Z`);
  day.setUTCDate(day.getUTCDate() - 1);
  return day.toISOString().slice(0, 10);
}


export function businessLabel(value?: string | null) {
  const text = value?.replaceAll("_", " ").toLowerCase();
  return text ? text[0].toUpperCase() + text.slice(1) : "Not available";
}

const displayDate = new Intl.DateTimeFormat("en-US", {
  month: "short", day: "numeric", year: "numeric", timeZone: "UTC",
});

export function businessDate(day: string) {
  const date = new Date(day + "T00:00:00Z");
  return Number.isNaN(date.valueOf()) ? day : displayDate.format(date);
}
