"""Read-only projection of verified assignment intervals for an owned project."""

from datetime import date, datetime, timezone
from math import isfinite

from fastapi import HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.modules.manager.assignment_history import DAY, HISTORY, manila_day, verified_segments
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
    evidence: str = "unknown"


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

    result = rows(db, f"""
        WITH calendar_assignments AS (
          SELECT p.start_date AS project_start,p.end_date AS project_end,
                 x.id AS assignment_id,e.full_name AS employee_name,x.role,x.allocation_percent AS allocation,
                 x.assignment_status AS status,x.start_date AS start,x.end_date AS end,
                 x.effective_end_date AS effective_end,x.cancelled_at,
                 coalesce(x.completed_at,x.cancelled_at) AS terminal_at,
                 x.source_invitation_id AS provenance,x.assigned_at AS assigned,x.lifecycle_version AS version
          FROM projects p LEFT JOIN employee_projects x ON x.project_id=p.id
          LEFT JOIN employees e ON e.id=x.employee_id
          WHERE p.id=:project AND p.created_by=:manager AND p.source='manager'
        ), history AS ({HISTORY})
        SELECT calendar_assignments.*,history.changes FROM calendar_assignments LEFT JOIN history USING (assignment_id)
        ORDER BY employee_name,start,assignment_id
    """, project=project_id, manager=manager_id).all()
    if not result:
        raise HTTPException(404, "Manager project not found.")

    assignments = []
    as_of = datetime.now(timezone.utc)
    today = manila_day(as_of)
    for row in result:
        if row.assignment_id is None:
            continue
        status = "CANCELLED" if row.status == "CANCELED" else row.status
        base = dict(assignment_id=row.assignment_id, employee_name=row.employee_name, role=row.role,
                    status=status, scheduled_start=row.start, scheduled_end=row.end, effective_end=row.effective_end)
        segments = verified_segments(row)
        if segments is not None:
            for left, right, percent in segments:
                for first, last, evidence in ((left, min(right, today - DAY), "verified"),
                                               (max(left, today), right, "scheduled")):
                    first, last = max(start, first), min(end, last)
                    if first <= last:
                        assignments.append(CalendarAssignment(**base, allocation_percent=percent,
                            visible_start=first, visible_end=last, interval_note=None, evidence=evidence))
            if segments or status != "CANCELLED":
                continue

        if (row.start and row.start > end) or (row.end and row.end < start):
            continue
        interval_end = row.end if status == "ACTIVE" else row.effective_end
        visible_start = visible_end = None
        note, confidence = "Assignment interval could not be verified.", "unknown"
        if (status == "CANCELLED" and row.cancelled_at and interval_end is None
                and row.start and manila_day(row.cancelled_at) <= row.start):
            note = "Cancelled before any effective assignment days."
        elif (status in {"ACTIVE", "COMPLETED", "CANCELLED"} and row.start and row.end
              and interval_end and row.start <= interval_end <= row.end):
            visible_start, visible_end = max(start, row.start), min(end, interval_end)
            if visible_start > visible_end:
                continue
            allocation = row.allocation
            if status == "ACTIVE" and visible_end >= today and allocation is not None and isfinite(allocation) and 0 < allocation <= 100:
                assignments.append(CalendarAssignment(**base, allocation_percent=allocation,
                    visible_start=max(today, visible_start), visible_end=visible_end, interval_note=None, evidence="scheduled"))
                visible_end = min(visible_end, today - DAY)
                if visible_start > visible_end:
                    continue
            note, confidence = "Allocation for this interval could not be verified.", "partial"
        assignments.append(CalendarAssignment(**base, allocation_percent=None, visible_start=visible_start,
            visible_end=visible_end, interval_note=note, evidence=confidence))
    return StaffingCalendar(
        project_id=project_id, project_start=result[0].project_start, project_end=result[0].project_end,
        start=start, end=end, as_of=as_of, assignments=assignments,
    )
