import { Status } from "../../components/Status";
import { businessLabel, businessDate, lastEmployedDay } from "./employmentPresentation";

export type ClassificationPeriod = { starts_on: string; ends_before: string | null; classification: string | null };

export default function ClassificationHistory({ periods, today }: {
  periods: ClassificationPeriod[]; today: string;
}) {
  if (!periods.length) return null;
  return <section aria-label="Employment classifications">
    <h3>Employment classifications</h3>
    <ul>{periods.map(period => {
      const phase = period.starts_on > today ? "Scheduled" :
        period.ends_before && period.ends_before <= today ? "Previous" : "Current";
      return <li key={period.starts_on}>
        <Status tone={phase === "Scheduled" ? "info" : phase === "Current" ? "success" : "neutral"}>{phase}</Status> · {period.classification ? businessLabel(period.classification) : "Unrecorded"}
        {" · From "}{businessDate(period.starts_on)}{period.ends_before && " through " + businessDate(lastEmployedDay(period.ends_before))}
      </li>;
    })}</ul>
  </section>;
}
