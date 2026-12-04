import { useEffect, useState } from "react";
import { invitationOverviewApi, type StaffingProgress } from "../api/invitationOverviewApi";
import AssignmentCandidates from "./AssignmentCandidates";
import AssignmentLifecycle from "./AssignmentLifecycle";
import "../features/manager/InvitationOverview.css";

export default function TeamStaffingOverview({ projectId, version, onRole, onInvitations, onAssignmentsChanged }: {
  projectId: number; version: number; onRole: (index: number) => void; onInvitations: (role: string) => void;
  onAssignmentsChanged?: () => void;
}) {
  const [progress, setProgress] = useState<StaffingProgress | null>(null);
  const [refresh, setRefresh] = useState(0);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  useEffect(() => {
    const controller = new AbortController();
    invitationOverviewApi.progress(projectId, controller.signal)
      .then(data => { if (!controller.signal.aborted) setProgress(data); })
      .catch(failure => { if (!controller.signal.aborted) setError(failure instanceof Error ? failure.message : "Unable to load staffing progress."); })
      .finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [projectId, version, refresh]);

  return <section className="manager-panel invitation-overview team-staffing-overview" aria-label="Team Staffing Overview">
    <div className="invitation-overview-controls">
      <h2>Team Staffing Overview</h2>
      <button type="button" disabled={loading} onClick={() => {
        setLoading(true); setError(""); setRefresh(value => value + 1);
      }}>Refresh progress</button>
    </div>
    {loading && <p role="status">Loading staffing progress...</p>}
    {error && <p>{error}</p>}
    {progress && <>
      <dl className="invitation-progress-metrics">
        {([["Required positions", progress.needed], ["Accepted invitations", progress.accepted],
          ["Pending invitations", progress.pending], ["Declined invitations", progress.declined],
          ["Still needed", progress.remaining], ["Confirmed assignments", progress.assignments]] as const)
          .map(([title, value]) => <div key={title}><dt>{title}</dt><dd>{value}</dd></div>)}
      </dl>
      {progress.needed > 0 ? <>
        <p><strong>Invitation Progress</strong> · {progress.accepted} / {progress.needed} accepted</p>
        <progress aria-label="Invitation Progress" value={progress.needed - progress.remaining} max={progress.needed}
          aria-valuetext={`${progress.needed - progress.remaining} of ${progress.needed} positions have an acceptance`} />
        {progress.accepted > progress.needed - progress.remaining && <p>Extra acceptances in one role don’t fill another role.</p>}
      </> : <p>No staffing requirements saved.</p>}
      {!!progress.roles.length && <div className="invitation-progress-table"><table>
        <thead><tr>{["Role", "Needed", "Accepted", "Pending", "Declined", "Still Needed", "Actions"].map(title => <th key={title} scope="col">{title}</th>)}</tr></thead>
        <tbody>{progress.roles.map(role => <tr key={role.staffing_index}>
          <th scope="row">{role.role}</th><td>{role.needed}</td><td>{role.accepted}</td><td>{role.pending}</td>
          <td>{role.declined}</td><td>{role.remaining}</td>
          <td><button type="button" aria-label={`View invitations for ${role.role}`} onClick={() => onInvitations(role.role)}>View invitations</button>{" "}
            <button type="button" aria-label={`Find candidates for ${role.role}`} onClick={() => onRole(role.staffing_index)}>Find candidates</button></td>
        </tr>)}</tbody>
      </table></div>}
    </>}
    <AssignmentLifecycle projectId={projectId} refreshKey={refresh} onChanged={() => {
      setLoading(true); setError(""); setRefresh(value => value + 1);
      onAssignmentsChanged?.();
    }} />
    <AssignmentCandidates projectId={projectId} onConfirmed={() => {
      setLoading(true); setError(""); setRefresh(value => value + 1);
    }} />
  </section>;
}
