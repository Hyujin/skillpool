import { createContext } from "react";
import type { Employee } from "../../App";

export const HRViewer = createContext<Employee | undefined>(undefined);
