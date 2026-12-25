import { createContext, useContext } from "react";
import type { Employee } from "../../App";

export const HRViewer = createContext<Employee | undefined>(undefined);

export function HRActor({ id }: { id: number }) {
  const viewer = useContext(HRViewer);
  return <span title={`Audit account #${id}`}>
    {viewer?.id === id ? `${viewer.full_name} (you)` : "HR officer"}
  </span>;
}
