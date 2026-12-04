"""Manager assignment lifecycle and employee consent."""

from datetime import date, datetime, timedelta, timezone
from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy.orm import Session

from app.modules.employment_authority import has_historical_corrections, history_impact
from app.modules.manager.assignments import ProposedDates, check_capacity, rows, validate_period


class Modification(ProposedDates):
    assignment_version: int = Field(strict=True, gt=0)
    allocation: int = Field(strict=True, ge=1, le=100)


class ChangeResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decision: Literal["ACCEPTED", "DECLINED"]


class TerminalRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    assignment_version: int = Field(strict=True, gt=0)
    action: Literal["COMPLETED", "CANCELLED"]
    reason: str | None = Field(default=None, max_length=1000)

    @field_validator("reason")
    @classmethod
    def reject_nul(cls, reason):
        if reason and "\x00" in reason:
            raise ValueError("The reason contains an unsupported character.")
        return reason


def today_in_manila() -> date:
    return datetime.now(timezone(timedelta(hours=8))).date()


def project_assignments(db: Session, project_id: int, manager_id: int):
    params = {"project": project_id, "manager": manager_id}
    if not rows(db, """
        SELECT id FROM projects WHERE id=:project AND created_by=:manager AND source='manager'
    """, **params).first():
        raise HTTPException(404, "Manager project not found.")
    impact = history_impact("x.employee_id", "x.start_date", "coalesce(x.effective_end_date,x.end_date)") if (
        has_historical_corrections(db)) else "false"
    return rows(db, f"""
        SELECT x.id,e.full_name AS employee_name,x.role,x.start_date,x.end_date,x.allocation_percent,
               ({impact}) AS employment_review_required,
               CASE WHEN x.assignment_status='CANCELED' THEN 'CANCELLED' ELSE x.assignment_status END AS status,
               x.lifecycle_version,x.completed_at,x.cancelled_at,x.effective_end_date,x.cancellation_reason,
               p.version AS project_version,
               change.id AS pending_change_id,change.proposed_start_date,change.proposed_end_date,change.proposed_allocation,
               coalesce(change.project_version<>p.version OR change.assignment_version<>x.lifecycle_version,false) AS stale_change
        FROM employee_projects x JOIN projects p ON p.id=x.project_id JOIN employees e ON e.id=x.employee_id
        LEFT JOIN assignment_change_requests change ON change.assignment_id=x.id AND change.status='PENDING'
        WHERE p.id=:project AND p.created_by=:manager AND p.source='manager'
        ORDER BY x.assigned_at DESC,x.id DESC
    """, **params).all()


def employee_changes(db, employee_id):
    return rows(db, """
        SELECT change.id,x.id AS assignment_id,p.name AS project_name,x.role,
               change.original_start_date,change.original_end_date,change.original_allocation,
               change.proposed_start_date,change.proposed_end_date,change.proposed_allocation,
               (change.project_version<>p.version OR change.assignment_version<>x.lifecycle_version
                OR change.requested_by<>p.created_by) AS stale
        FROM assignment_change_requests change JOIN employee_projects x ON x.id=change.assignment_id
        JOIN projects p ON p.id=x.project_id
        WHERE x.employee_id=:employee AND p.source='manager' AND x.assignment_status='ACTIVE' AND change.status='PENDING'
        ORDER BY change.created_at DESC,change.id DESC
    """, employee=employee_id).all()


def lock_assignment(db, assignment_id, actor_id, *, employee=False):
    scope = "x.employee_id=:actor" if employee else "p.created_by=:actor"
    params = {"id": assignment_id, "actor": actor_id}
    initial = rows(db, f"""
        SELECT x.employee_id FROM employee_projects x JOIN projects p ON p.id=x.project_id
        WHERE x.id=:id AND p.source='manager' AND {scope} FOR UPDATE OF p
    """, **params).one_or_none()
    if initial is None:
        raise HTTPException(404, "Assignment not found.")
    # Same project -> employee lock order used for initial confirmation.
    rows(db, "SELECT id FROM employees WHERE id=:employee FOR UPDATE", employee=initial.employee_id).one()
    return rows(db, f"""
        SELECT x.*,p.version,p.created_by,p.start_date AS project_start,p.end_date AS project_end,
               b.details,e.is_active,h.employment_status,h.hire_date,h.separation_date,
               a.availability_status,a.earliest_available_date
        FROM employee_projects x JOIN projects p ON p.id=x.project_id JOIN employees e ON e.id=x.employee_id
        LEFT JOIN manager_project_briefs b ON b.project_id=p.id
        LEFT JOIN employee_employment h ON h.employee_id=e.id
        LEFT JOIN employee_availability a ON a.employee_id=e.id
        WHERE x.id=:id AND p.source='manager' AND {scope} FOR UPDATE OF x
    """, **params).one()


def require_active(assignment, version):
    if assignment.assignment_status != "ACTIVE":
        raise HTTPException(409, "Only active assignments can change.")
    if assignment.lifecycle_version != version:
        raise HTTPException(409, "The assignment changed. Refresh before continuing.")


def validate_modification(db, assignment, dates, allocation):
    details = assignment.details if isinstance(assignment.details, dict) else {}
    if details.get("status") not in {"Draft", "Planning", "Active"}:
        raise HTTPException(409, "The project is no longer open for assignment changes.")
    validate_period(db, assignment, dates)
    today = today_in_manila()
    if dates.start_date != assignment.start_date and (
        dates.start_date < today or assignment.start_date is not None and assignment.start_date < today
    ):
        raise HTTPException(422, "Change requests cannot rewrite an assignment’s historical start date.")
    effective_dates = dates.model_copy(update={"start_date": max(today, dates.start_date)})
    result = check_capacity(db, assignment, effective_dates, exclude_assignment_id=assignment.id, allocation=allocation)
    if result["blockers"]:
        raise HTTPException(409, " ".join(result["blockers"]))


def propose_change(db, assignment_id, manager_id, payload):
    assignment = lock_assignment(db, assignment_id, manager_id)
    require_active(assignment, payload.assignment_version)
    if (assignment.start_date, assignment.end_date, assignment.allocation_percent) == (
        payload.start_date, payload.end_date, payload.allocation,
    ):
        raise HTTPException(422, "Change a date or the allocation before requesting consent.")
    validate_modification(db, assignment, payload, payload.allocation)
    pending = rows(db, """
        SELECT * FROM assignment_change_requests WHERE assignment_id=:id AND status='PENDING'
    """, id=assignment_id).one_or_none()
    if pending:
        if (pending.project_version == assignment.version and pending.assignment_version == assignment.lifecycle_version
                and pending.requested_by == manager_id):
            if (pending.proposed_start_date, pending.proposed_end_date, pending.proposed_allocation) == (
                    payload.start_date, payload.end_date, payload.allocation):
                db.commit()
                return {"change_id": pending.id}
            raise HTTPException(409, "An employee response is already pending for this assignment.")
        supersede(db, assignment_id)
    change_id = rows(db, """
        INSERT INTO assignment_change_requests
          (assignment_id,requested_by,assignment_version,project_version,original_start_date,
           original_end_date,original_allocation,proposed_start_date,proposed_end_date,proposed_allocation)
        VALUES (:id,:manager,:assignment_version,:project_version,:original_start,
                :original_end,:original_allocation,:start_date,:end_date,:allocation) RETURNING id
    """, id=assignment_id, manager=manager_id, original_start=assignment.start_date,
         original_end=assignment.end_date, original_allocation=assignment.allocation_percent, **payload.model_dump()).one().id
    db.commit()
    return {"change_id": change_id}


def respond_to_change(db, change_id, employee_id, payload):
    target = rows(db, """
        SELECT change.assignment_id FROM assignment_change_requests change
        JOIN employee_projects x ON x.id=change.assignment_id
        WHERE change.id=:id AND x.employee_id=:employee
    """, id=change_id, employee=employee_id).one_or_none()
    if not target:
        raise HTTPException(404, "Assignment change request not found.")
    assignment = lock_assignment(db, target.assignment_id, employee_id, employee=True)
    change = rows(db, "SELECT * FROM assignment_change_requests WHERE id=:id", id=change_id).one()
    if change.status != "PENDING":
        raise HTTPException(409, "This change request is no longer pending.")
    if payload.decision == "ACCEPTED":
        require_active(assignment, change.assignment_version)
        if (assignment.start_date, assignment.end_date, assignment.allocation_percent) != (
            change.original_start_date, change.original_end_date, change.original_allocation,
        ):
            raise HTTPException(409, "The assignment terms changed. Request new terms.")
        if change.requested_by != assignment.created_by:
            raise HTTPException(409, "The project owner changed. Request new terms.")
        dates = ProposedDates(project_version=change.project_version,
                              start_date=change.proposed_start_date, end_date=change.proposed_end_date)
        validate_modification(db, assignment, dates, change.proposed_allocation)
        rows(db, """
            UPDATE employee_projects SET start_date=:start_date,end_date=:end_date,
                   allocation_percent=:allocation,lifecycle_version=lifecycle_version+1 WHERE id=:id
        """, id=assignment.id, allocation=change.proposed_allocation,
             start_date=dates.start_date, end_date=dates.end_date)
    rows(db, """
        UPDATE assignment_change_requests SET status=:status,resolved_at=clock_timestamp() WHERE id=:id
    """, status=payload.decision, id=change_id)
    db.commit()


def supersede(db, assignment_id):
    rows(db, """
        UPDATE assignment_change_requests SET status='SUPERSEDED',resolved_at=clock_timestamp()
        WHERE assignment_id=:id AND status='PENDING'
    """, id=assignment_id)


def finalize(db, assignment_id, manager_id, payload):
    assignment = lock_assignment(db, assignment_id, manager_id)
    require_active(assignment, payload.assignment_version)
    today = today_in_manila()
    if assignment.start_date is None or assignment.end_date is None or assignment.start_date > assignment.end_date:
        raise HTTPException(422, "The assigned date range is incomplete or invalid.")
    if payload.action == "COMPLETED" and assignment.start_date >= today:
        raise HTTPException(422, "Complete an assignment after at least one scheduled day.")
    if payload.action == "CANCELLED" and assignment.end_date < today:
        raise HTTPException(422, "Complete assignments whose scheduled period already ended.")
    # Terminal actions release capacity from today. Keep scheduled terms and
    # separately record the last effective allocation day, if there was one.
    last_day = min(assignment.end_date, today - timedelta(days=1))
    effective_end = last_day if last_day >= assignment.start_date else None
    rows(db, """
        UPDATE employee_projects SET assignment_status=:status,lifecycle_version=lifecycle_version+1,
           effective_end_date=:effective_end,
           completed_at=CASE WHEN :completed THEN clock_timestamp() ELSE NULL END,
           cancelled_at=CASE WHEN :completed THEN NULL ELSE clock_timestamp() END,
           cancellation_reason=:reason
        WHERE id=:id
    """, status=payload.action, effective_end=effective_end, completed=payload.action == "COMPLETED",
         reason=(payload.reason or None) if payload.action == "CANCELLED" else None, id=assignment_id)
    supersede(db, assignment_id)
    db.commit()
