export const employmentStatuses = {
  pre_employment: "Pre-employment", scheduled: "Scheduled commencement", active: "Active employment",
  separation_scheduled: "Separation scheduled", separated: "Separated",
};

export function lastEmployedDay(exclusiveEnd: string) {
  const day = new Date(`${exclusiveEnd}T00:00:00Z`);
  day.setUTCDate(day.getUTCDate() - 1);
  return day.toISOString().slice(0, 10);
}
