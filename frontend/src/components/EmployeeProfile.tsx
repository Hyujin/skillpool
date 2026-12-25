import { Status } from "./Status";

/**
 * Module: EmployeeProfile.tsx
 * Project: SkillPool
 * Description: Displays authenticated employee profile information.
 * Revision History:
 *   2026-11-10 | Initial creation | Employee profile card
 *   2026-11-10 | Enhancement | Modern employee profile layout
 *   2026-11-10 | Enhancement | Add profile picture upload | Eugene  Cortes
 */

import type { Employee } from "../App";
import { Link } from "react-router-dom";
import AvatarUpload from "./AvatarUpload";


interface EmployeeProfileProps {
  employee: Employee;
  managementPath?: string;
}

// [START] PROFILE-001: Display employee information
function EmployeeProfile({ employee, managementPath }: EmployeeProfileProps) {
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
        <AvatarUpload fullName={employee.full_name} />
        <div className="profile-identity-details">
          <h4>{employee.full_name}</h4>
        </div>
      </div>
      {/* [END] PROFILE-003 */}

      {/* [START] PROFILE-004: Employee details */}
      <div className="profile-details">
        <div className="profile-detail-row">
          <span>Work email</span>
          <strong>{employee.email}</strong>
        </div>

        <div className="profile-detail-row">
          <span>Account status</span>
          <Status tone={employee.is_active ? "success" : "neutral"}>{employee.is_active ? "Active" : "Inactive"}</Status>
        </div>
      </div>
      {managementPath && <Link className="employee-profile-link" to={managementPath}>Manage my profile</Link>}
      {/* [END] PROFILE-004 */}
    </article>
  );
}
// [END] PROFILE-001

export default EmployeeProfile;
