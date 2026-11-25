import { useEffect, useId, useRef, useState, type FormEvent } from "react";
import { managerApi, type DirectoryEmployee, type RecommendationProject } from "../api/managerApi";
import "./InvitationDialog.css";

interface RecommendationInvite {
  employee: Pick<DirectoryEmployee, "employee_id" | "display_name">;
  project: RecommendationProject;
  staffingIndex: number;
  allocation: number;
  eligible: boolean;
  capacity: number | null;
  blockers: string[];
}

type Props = { onClose: () => void } & (
  { recommendation: RecommendationInvite; directory?: never }
  | { directory: {
    employee: DirectoryEmployee; projects: RecommendationProject[];
    projectId: number; staffingIndex: number; allocation: number;
  }; recommendation?: never }
);

export default function InvitationDialog({ onClose, recommendation, directory }: Props) {
  const titleId = useId();
  const dialog = useRef<HTMLDialogElement>(null);
  const sending = useRef(false);
  const employee = (recommendation ?? directory).employee;
  const projects = directory?.projects;
  const initialProject = projects?.find(item => item.id === directory?.projectId);
  const [projectId, setProjectId] = useState(initialProject ? String(initialProject.id) : "");
  const [staffingIndex, setStaffingIndex] = useState(
    directory && initialProject?.staffing[directory.staffingIndex] ? String(directory.staffingIndex) : "");
  const [allocation, setAllocation] = useState(String((recommendation ?? directory).allocation));
  const [message, setMessage] = useState("");
  const [pending, setPending] = useState(false);
  const [created, setCreated] = useState(false);
  const [error, setError] = useState("");
  const project = recommendation?.project ?? projects?.find(item => String(item.id) === projectId);
  const roleIndex = recommendation?.staffingIndex ?? (staffingIndex === "" ? -1 : Number(staffingIndex));
  const role = project?.staffing[roleIndex];
  const validAllocation = Number.isInteger(Number(allocation)) && Number(allocation) >= 1 && Number(allocation) <= 100;

  useEffect(() => {
    const element = dialog.current;
    const trigger = document.activeElement;
    if (element && !element.open) {
      if (typeof element.showModal === "function") element.showModal();
      else element.open = true;
    }
    return () => {
      if (element?.open && typeof element.close === "function") element.close();
      if (trigger instanceof HTMLElement && trigger.isConnected) trigger.focus();
    };
  }, []);

  async function send(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!project || !role || !validAllocation || sending.current) return;
    sending.current = true;
    setPending(true); setError("");
    try {
      await managerApi.createInvitation(project.id, {
        employee_id: employee.employee_id, project_version: project.version, staffing_index: roleIndex,
        role: role.role, allocation: Number(allocation), message: message.trim() || undefined,
      });
      setCreated(true);
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : "Unable to create the invitation.");
    } finally {
      sending.current = false;
      setPending(false);
    }
  }

  return <dialog ref={dialog} className="invitation-dialog" aria-labelledby={titleId}
    onCancel={event => { event.preventDefault(); if (!sending.current) onClose(); }}>
    <h2 id={titleId}>{created ? "Invitation created" : "Invite employee"}</h2>
    {created ? <>
      <p role="status">A pending invitation was created for {employee.display_name}.</p>
      <button type="button" className="manager-primary" onClick={onClose}>Done</button>
    </> : <>
      <p><strong>{employee.display_name}</strong> · Employee #{employee.employee_id}</p>
      {recommendation && <>
        <p>{recommendation.eligible ? "Eligible for the recommended allocation" : "Near match · Not eligible for the recommended allocation"}
          {" · "}{recommendation.capacity === null ? "Capacity unknown" : `${recommendation.capacity}% minimum capacity`}</p>
        {!!recommendation.blockers.length && <ul className="invitation-blockers">
          {recommendation.blockers.map(blocker => <li key={blocker}>{blocker}</li>)}
        </ul>}
      </>}
      <form onSubmit={send} className="invitation-form">
        <fieldset disabled={pending}>
          {recommendation ? <p>{project?.name} · {role?.role}{role && ` (${role.seniority})`}</p> : <>
            <label>Project<select required value={projectId} onChange={event => {
              setProjectId(event.target.value); setStaffingIndex(""); setError("");
            }}>
              <option value="">Select a project</option>
              {projects?.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}
            </select></label>
            {projects?.length === 0 && <p>No open projects are available.</p>}
            <label>Project role<select required disabled={!project?.staffing.length} value={staffingIndex}
              onChange={event => { setStaffingIndex(event.target.value); setError(""); }}>
              <option value="">Select a role</option>
              {project?.staffing.map((item, index) => <option key={index} value={index}>{item.role} ({item.seniority})</option>)}
            </select></label>
            {project && !project.staffing.length && <p>Add a staffing role to this project before inviting.</p>}
          </>}
          <label>Allocation (%)<input type="number" min={1} max={100} step={1} required value={allocation}
            onChange={event => setAllocation(event.target.value)} /></label>
          <label>Message (optional)<textarea rows={2} maxLength={1000} value={message}
            onChange={event => setMessage(event.target.value)} /></label>
        </fieldset>
        {error && <p className="manager-error" role="alert">{error}</p>}
        <div className="invitation-actions">
          <button type="button" disabled={pending} onClick={onClose}>Cancel</button>
          <button type="submit" className="manager-primary" disabled={pending || !role || !validAllocation}>
            {pending ? "Sending…" : "Send invitation"}
          </button>
        </div>
      </form>
    </>}
  </dialog>;
}
