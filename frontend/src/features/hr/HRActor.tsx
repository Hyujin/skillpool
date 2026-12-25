import { useContext } from "react";
import { HRViewer } from "./hrViewer";

export function HRActor({ id }: { id: number }) {
  const viewer = useContext(HRViewer);
  return <span title={`Audit account #${id}`}>
    {viewer?.id === id ? `${viewer.full_name} (you)` : "HR officer"}
  </span>;
}
