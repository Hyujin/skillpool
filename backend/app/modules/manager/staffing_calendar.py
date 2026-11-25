"""Read-only projection of verified assignment intervals for an owned project."""

from datetime import date, datetime, timezone
from math import isfinite

from fastapi import HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.modules.manager.assignments import rows

MAX_WINDOW_DAYS = 92


class CalendarAssignment(BaseModel):
    assignment_id: int
    employee_name: str
    role: str
    allocation_percent: float | None
    status: str
    scheduled_start: date | None
    scheduled_end: date | None
    effective_end: date | None
    visible_start: date | None
    visible_end: date | None
    interval_note: str | None


class StaffingCalendar(BaseModel):
    project_id: int
    project_start: date | None
    project_end: date | None
    start: date
    end: date
    timezone: str = "Asia/Manila"
    as_of: datetime
    assignments: list[CalendarAssignment]


def staffing_calendar(db: Session, project_id: int, manager_id: int, start: date, end: date) -> StaffingCalendar:
    if not 0 <= (end - start).days < MAX_WINDOW_DAYS:
        raise HTTPException(422, f"Choose an inclusive date range of 1 to {MAX_WINDOW_DAYS} days.")

    params = {"project": project_id, "manager": manager_id, "start": start, "end": end}
    # Single snapshot, including the project even when there are no visible rows.
    result = rows(db, """
        SELECT p.start_date AS project_start,p.end_date AS project_end,
               x.id AS assignment_id,e.full_name AS employee_name,x.role,x.allocation_percent,
               x.assignment_status,x.start_date,x.end_date,x.effective_end_date,x.cancelled_at
        FROM projects p
        LEFT JOIN employee_projects x ON x.project_id=p.id
          AND (x.start_date IS NULL OR x.start_date <= :end)
          AND (x.end_date IS NULL OR x.end_date >= :start)
        LEFT JOIN employees e ON e.id=x.employee_id
        WHERE p.id=:project AND p.created_by=:manager AND p.source='manager'
        ORDER BY e.full_name,x.start_date,x.id
    """, **params).all()
    if not result:
        raise HTTPException(404, "Manager project not found.")

    assignments = []
    for row in result:
        if row.assignment_id is None:
            continue
        status = "CANCELLED" if row.assignment_status == "CANCELED" else row.assignment_status
        allocation = row.allocation_percent
        if allocation is not None and not isfinite(allocation):
            allocation = None
        interval_end = row.end_date if status == "ACTIVE" else row.effective_end_date
        visible_start = visible_end = note = None
        if status == "CANCELLED" and row.cancelled_at and interval_end is None:
            note = "Cancelled before any effective assignment days."
        elif (status in {"ACTIVE", "COMPLETED", "CANCELLED"} and row.start_date and row.end_date
              and interval_end and row.start_date <= interval_end <= row.end_date
              and allocation is not None and 0 < allocation <= 100):
            visible_start, visible_end = max(start, row.start_date), min(end, interval_end)
            if visible_start > visible_end:
                continue
        else:
            note = "Assignment interval could not be verified."
        assignments.append(CalendarAssignment(
            assignment_id=row.assignment_id, employee_name=row.employee_name, role=row.role,
            allocation_percent=allocation, status=status, scheduled_start=row.start_date,
            scheduled_end=row.end_date, effective_end=row.effective_end_date, visible_start=visible_start,
            visible_end=visible_end, interval_note=note,
        ))
    return StaffingCalendar(
        project_id=project_id, project_start=result[0].project_start, project_end=result[0].project_end,
        start=start, end=end, as_of=datetime.now(timezone.utc), assignments=assignments,
    )
