
/**
 * Module: EmployeeProfile.tsx
 * Project: TeyvatCore
 * Description: Displays authenticated employee profile information.
 * Revision History:
 *   2026-11-10 | Initial creation | Employee profile card
 *   2026-11-10 | Enhancement | Modern employee profile layout
 */

import type { Employee } from "../App";

interface EmployeeProfileProps {
  employee: Employee;
}

// [START] PROFILE-001: Display employee information
function EmployeeProfile({ employee }: EmployeeProfileProps) {
  // [START] PROFILE-002: Generate employee initials
  const initials = employee.full_name
    .trim()
    .split(/\s+/)
    .slice(0, 2)
    .map((name) => name.charAt(0).toUpperCase())
    .join("");
  // [END] PROFILE-002

  return (
    <article className="dashboard-panel">
      <div className="profile-section-header">
        <h3>My Profile</h3>
        <span className="profile-role-badge">
          {employee.role}
        </span>
      </div>

      {/* [START] PROFILE-003: Employee identity */}
      <div className="profile-identity">
        <div className="profile-avatar" aria-hidden="true">
          {initials}
        </div>

        <div className="profile-identity-details">
          <h4>{employee.full_name}</h4>
          <p>{employee.email}</p>
        </div>
      </div>
      {/* [END] PROFILE-003 */}

      {/* [START] PROFILE-004: Employee details */}
      <div className="profile-details">
        <div className="profile-detail-row">
          <span>Full Name</span>
          <strong>{employee.full_name}</strong>
        </div>

        <div className="profile-detail-row">
          <span>Email Address</span>
          <strong>{employee.email}</strong>
        </div>

        <div className="profile-detail-row">
          <span>Account Role</span>
          <strong>{employee.role}</strong>
        </div>
      </div>
      {/* [END] PROFILE-004 */}
    </article>
  );
}
// [END] PROFILE-001

export default EmployeeProfile;