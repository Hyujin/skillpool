"""Explicit, consent-bound conversion of accepted invitations."""

from datetime import date, datetime, timedelta, timezone
from uuid import UUID, uuid4

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text
from sqlalchemy.orm import Session
from app.modules.employment_authority import EmploymentAuthority, workforce_access

from app.modules.manager.recommendations import capacity
from app.shared.models import EmployeeProject


class ProposedDates(BaseModel):
    model_config = ConfigDict(extra="forbid")
    project_version: int = Field(strict=True, gt=0)
    start_date: date
    end_date: date


class ProposalReference(BaseModel):
    model_config = ConfigDict(extra="forbid")
    proposal_id: UUID


def rows(db, sql, **params):
    return db.execute(text(sql), params).mappings()


def candidates(db: Session, project_id: int, manager_id: int):
    if not rows(db, "SELECT id FROM projects WHERE id=:project AND created_by=:manager AND source='manager'",
                project=project_id, manager=manager_id).first():
        raise HTTPException(404, "Manager project not found.")
    return rows(db, """
        SELECT i.id, e.full_name AS employee_name, i.role_name, i.allocation_percent,
               x.id AS assignment_id, x.assignment_status
        FROM project_invitations i JOIN employees e ON e.id=i.employee_id
        LEFT JOIN employee_projects x ON x.source_invitation_id=i.id
        WHERE i.project_id=:project AND i.invited_by=:manager AND i.status='ACCEPTED'
        ORDER BY i.responded_at DESC NULLS LAST, i.id DESC
    """, project=project_id, manager=manager_id).all()


def context(db: Session, invitation_id: int, actor_id: int, *, employee=False, lock=False):
    owner_scope = "i.employee_id=:actor" if employee else "p.created_by=:actor AND i.invited_by=:actor"
    parameters = {"id": invitation_id, "actor": actor_id}
    # Project edits and invitation creation also take the project lock. Any new
    # path writing assignments must take the same employee row lock.
    initial = rows(db, f"""
        SELECT p.id AS project_id, i.employee_id
        FROM project_invitations i JOIN projects p ON p.id=i.project_id
        WHERE i.id=:id AND p.source='manager' AND i.invited_by=p.created_by AND {owner_scope}
        {"FOR UPDATE OF p" if lock else ""}
    """, **parameters).one_or_none()
    if not initial:
        raise HTTPException(404, "Invitation not found.")
    if lock:
        rows(db, "SELECT id FROM employees WHERE id=:id FOR UPDATE", id=initial.employee_id).one()
    return rows(db, f"""
        SELECT i.*, p.name AS project_name, p.version, p.start_date AS project_start,
               p.end_date AS project_end, b.details, e.full_name AS employee_name, e.is_active,
               h.employment_status, h.hire_date, h.separation_date,
               a.availability_status, a.earliest_available_date,
               EXISTS (SELECT 1 FROM project_invitations newer
                 WHERE newer.project_id=i.project_id AND newer.employee_id=i.employee_id
                   AND lower(btrim(newer.role_name))=lower(btrim(i.role_name))
                   AND (newer.invited_at, newer.id) > (i.invited_at,i.id)) AS superseded,
               i.expires_at IS NOT NULL AND i.expires_at <= clock_timestamp() AS expired
        FROM project_invitations i JOIN projects p ON p.id=i.project_id
        JOIN manager_project_briefs b ON b.project_id=p.id
        JOIN employees e ON e.id=i.employee_id
        LEFT JOIN employee_employment h ON h.employee_id=e.id
        LEFT JOIN employee_availability a ON a.employee_id=e.id
        WHERE i.id=:id AND p.source='manager' AND i.invited_by=p.created_by AND {owner_scope}
        {"FOR UPDATE OF i" if lock else ""}
    """, **parameters).one_or_none()


def proposal(db, invitation_id):
    return rows(db, """
        SELECT proposal_id, project_version, start_date, end_date, accepted_at
        FROM invitation_assignment_proposals WHERE invitation_id=:id
    """, id=invitation_id).one_or_none()


def existing_assignment(db, invitation):
    return rows(db, """
        SELECT id, source_invitation_id FROM employee_projects WHERE project_id=:project AND employee_id=:employee
    """, project=invitation.project_id, employee=invitation.employee_id).one_or_none()


def validate_terms(db, invitation, dates):
    if invitation is None:
        raise HTTPException(404, "Invitation or saved project not found.")
    if invitation.status != "ACCEPTED" or invitation.superseded or invitation.expired:
        raise HTTPException(409, "An accepted, current, unexpired invitation is required.")
    details = invitation.details if isinstance(invitation.details, dict) else {}
    roles = details.get("staffing")
    role_exists = isinstance(roles, list) and any(isinstance(role, dict) and role.get("role") == invitation.role_name for role in roles)
    if (details.get("status") not in {"Planning", "Active", "Draft"} or not invitation.role_name
            or not role_exists or not 1 <= (invitation.allocation_percent or 0) <= 100):
        raise HTTPException(409, "The saved project or accepted staffing terms are no longer valid.")
    validate_period(db, invitation, dates)


def has_active_employment(employee, start: date, end: date) -> bool:
    return bool(employee.is_active and employee.employment_status == "ACTIVE" and employee.hire_date
                and employee.hire_date <= start
                and (not employee.separation_date or end <= employee.separation_date))


def validate_period(db, invitation, dates):
    if dates.project_version != invitation.version:
        raise HTTPException(409, "The project changed. Reload and request consent for the current dates.")
    today = datetime.now(timezone(timedelta(hours=8))).date()
    if (not invitation.project_start or not invitation.project_end or dates.start_date < invitation.project_start
            or dates.end_date > invitation.project_end or dates.start_date > dates.end_date
            or dates.end_date < today or (dates.end_date - dates.start_date).days > 1095):
        raise HTTPException(422, "Choose a valid assignment period within the current project dates.")
    authority = EmploymentAuthority(db, invitation.employee_id)
    eligible = (invitation.is_active and authority.covers(today, today)
                and authority.covers(max(today, dates.start_date), dates.end_date)) if authority.reconciled else (
                    has_active_employment(invitation, dates.start_date, dates.end_date)
                )
    if not eligible or not workforce_access(db,invitation.employee_id) or not authority.access_episode_covers(max(today,dates.start_date),dates.end_date):
        raise HTTPException(422, "The dates must fall within verified active employment.")


def check_capacity(db, invitation, dates, *, exclude_assignment_id=0, allocation=None):
    employee_id = invitation.employee_id
    requested = invitation.allocation_percent if allocation is None else allocation
    assignments = rows(db, """
        SELECT start_date AS start, end_date AS end, allocation_percent AS allocation, assignment_status AS status
        FROM employee_projects WHERE employee_id=:employee AND id<>:exclude
          AND assignment_status NOT IN ('COMPLETED','CANCELLED','CANCELED')
    """, employee=employee_id, exclude=exclude_assignment_id).all()
    leave = rows(db, """
        SELECT start_date AS start, end_date AS end, status FROM leave_requests
        WHERE employee_id=:employee AND status IN ('APPROVED','PENDING_MANAGER','PENDING_HR')
          AND end_date>=:start AND start_date<=:end
    """, employee=employee_id, start=dates.start_date, end=dates.end_date).all()
    result, warnings, blockers = capacity({"assignments": assignments, "leave": leave},
                                          dates.start_date, dates.end_date, [])
    earliest = invitation.earliest_available_date
    if (not invitation.availability_status or (earliest and earliest > dates.start_date)
            or (invitation.availability_status in {"UNKNOWN", "UNAVAILABLE"} and not earliest)):
        blockers.append("Employee availability needs confirmation for these dates.")
    if result["minimum_percent"] < requested:
        blockers.append("The accepted allocation exceeds available capacity on at least one working day.")
    return {"minimum_percent": result["minimum_percent"], "warnings": warnings, "blockers": blockers}


def preview(db, invitation_id, manager_id, dates=None):
    invitation = context(db, invitation_id, manager_id)
    if invitation is None:
        raise HTTPException(404, "Invitation not found.")
    previous = existing_assignment(db, invitation)
    if previous:
        if previous.source_invitation_id == invitation_id:
            return {"assignment_id": previous.id}
        raise HTTPException(409, "This employee already has a record for the project.")
    saved = proposal(db, invitation_id)
    if saved and saved.project_version != invitation.version:
        saved = None
    if dates is None:
        if not invitation.project_start or not invitation.project_end:
            raise HTTPException(422, "Save valid project dates before requesting consent.")
        dates = ProposedDates(project_version=invitation.version,
                              start_date=saved.start_date if saved else invitation.project_start,
                              end_date=saved.end_date if saved else invitation.project_end)
    try:
        validate_terms(db, invitation, dates)
        availability = check_capacity(db, invitation, dates)
    except HTTPException as exc:
        if exc.status_code != 422:
            raise
        availability = {"minimum_percent": None, "warnings": [], "blockers": [exc.detail]}
    return {"employee_name": invitation.employee_name, "project_name": invitation.project_name,
            "role_name": invitation.role_name, "allocation_percent": invitation.allocation_percent,
            **dates.model_dump(), **availability, "proposal": dict(saved) if saved else None}


def propose(db, invitation_id, manager_id, dates):
    invitation = context(db, invitation_id, manager_id, lock=True)
    validate_terms(db, invitation, dates)
    if existing_assignment(db, invitation):
        raise HTTPException(409, "This employee already has a record for the project.")
    result = check_capacity(db, invitation, dates)
    if result["blockers"]:
        raise HTTPException(409, " ".join(result["blockers"]))
    saved = proposal(db, invitation_id)
    if not saved or any(saved[key] != value for key, value in dates.model_dump().items()):
        rows(db, """
            INSERT INTO invitation_assignment_proposals (invitation_id,proposal_id,project_version,start_date,end_date)
            VALUES (:id,:proposal_id,:project_version,:start_date,:end_date)
            ON CONFLICT (invitation_id) DO UPDATE SET proposal_id=excluded.proposal_id,
                project_version=excluded.project_version, start_date=excluded.start_date,
                end_date=excluded.end_date, accepted_at=NULL
        """, id=invitation_id, proposal_id=uuid4(), **dates.model_dump())
    db.commit()


def accept_dates(db, invitation_id, employee_id, reference):
    invitation = context(db, invitation_id, employee_id, employee=True, lock=True)
    if invitation is None:
        raise HTTPException(404, "Invitation not found.")
    saved = proposal(db, invitation_id)
    if not saved or saved.proposal_id != reference.proposal_id:
        raise HTTPException(409, "The proposed dates changed. Refresh the inbox.")
    validate_terms(db, invitation, saved)
    rows(db, """
        UPDATE invitation_assignment_proposals SET accepted_at=coalesce(accepted_at,clock_timestamp())
        WHERE invitation_id=:id
    """, id=invitation_id)
    db.commit()


def confirm(db, invitation_id, manager_id, reference):
    invitation = context(db, invitation_id, manager_id, lock=True)
    if invitation is None:
        raise HTTPException(404, "Invitation not found.")
    previous = existing_assignment(db, invitation)
    if previous:
        if previous.source_invitation_id == invitation_id:
            return {"assignment_id": previous.id}
        raise HTTPException(409, "This employee already has a record for the project.")
    saved = proposal(db, invitation_id)
    if not saved or saved.proposal_id != reference.proposal_id or saved.accepted_at is None:
        raise HTTPException(409, "The employee must confirm the proposed assignment dates first.")
    validate_terms(db, invitation, saved)
    result = check_capacity(db, invitation, saved)
    if result["blockers"]:
        raise HTTPException(409, " ".join(result["blockers"]))
    assignment = EmployeeProject(
        project_id=invitation.project_id, employee_id=invitation.employee_id, role=invitation.role_name,
        start_date=saved.start_date, end_date=saved.end_date, allocation_percent=invitation.allocation_percent,
        assignment_status="ACTIVE", source_invitation_id=invitation_id,
    )
    db.add(assignment)
    db.flush()
    assignment_id = assignment.id
    db.commit()
    return {"assignment_id": assignment_id}
