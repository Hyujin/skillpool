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
  heading?.focus();
}

export function lastEmployedDay(exclusiveEnd: string) {
  const day = new Date(`${exclusiveEnd}T00:00:00Z`);
  day.setUTCDate(day.getUTCDate() - 1);
  return day.toISOString().slice(0, 10);
}
