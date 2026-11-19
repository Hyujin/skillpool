import type { Employee } from "../App";
import ManagerWorkspace from "../features/manager/ManagerWorkspace";
import "./ManagerDashboard.css";

export default function ManagerDashboard(props: { employee: Employee; onLogout: () => void }) {
  return <ManagerWorkspace {...props} />;
}
