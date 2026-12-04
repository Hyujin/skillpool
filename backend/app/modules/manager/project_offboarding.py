"""Manager-owned assignment handover. HR reasons never enter this projection."""

from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text

from app.core.authorization import Permission, enforce_permission
from app.modules.auth.router import INACTIVE_ACCOUNT
from app.modules.employment_authority import offboarding_available
from app.modules.manager.assignments import rows
from app.shared.models import Employee


class HandoverUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: Literal["in_progress", "complete"]
    version: int = Field(strict=True, ge=0)


TASKS = """
    SELECT task.id, x.id AS assignment_id, employee.full_name AS employee_name, x.role,
           episode.ends_before, separation.effective_on IS DISTINCT FROM episode.ends_before AS date_corrected,
           x.assignment_status,
           coalesce(last.status,'pending') AS status, coalesce(last.id,0) AS version,
           x.assignment_status IN ('ACTIVE','UNKNOWN')
             AND episode.ends_before<=((statement_timestamp() AT TIME ZONE 'Asia/Manila')::date)
             AS requires_release
    FROM hr_project_offboarding_tasks task
    JOIN hr_employment_events separation ON separation.id=task.separation_event_id
    JOIN hr_employment_episodes episode ON episode.id=separation.episode_id
    JOIN employee_projects x ON x.id=task.assignment_id
    JOIN employees employee ON employee.id=x.employee_id
    LEFT JOIN LATERAL (
        SELECT id,status FROM hr_project_offboarding_events
        WHERE assignment_id=x.id AND separation_event_id=task.separation_event_id
        ORDER BY id DESC LIMIT 1
    ) last ON true
    WHERE x.project_id=:project
"""


def scope(db, project, manager, *, lock=False):
    if not rows(db, """
        SELECT id FROM projects WHERE id=:project AND created_by=:manager AND source='manager'
    """ + (" FOR UPDATE" if lock else ""), project=project, manager=manager).first():
        raise HTTPException(404, "Manager project not found.")


def list_tasks(db, project, manager, cursor):
    scope(db, project, manager)
    if not offboarding_available(db):
        return {"available": False, "records": [], "next_cursor": None}
    records = rows(db, TASKS + " AND task.id>:cursor ORDER BY task.id LIMIT 51",
                   project=project, cursor=cursor).all()
    return {"available": True, "records": [dict(row) for row in records[:50]],
            "next_cursor": records[49].id if len(records) > 50 else None}


def record_progress(db, project, manager, task_id, payload):
    scope(db, project, manager, lock=True)
    actor = db.get(Employee, manager, populate_existing=True, with_for_update={"read": True})
    if actor is None or not actor.is_active:
        raise HTTPException(403, INACTIVE_ACCOUNT)
    enforce_permission(actor, Permission.ASSIGNMENT_MANAGE, detail="Manager access required")
    if not offboarding_available(db):
        raise HTTPException(503, "Offboarding requires migration 022.")
    task = rows(db, """
        SELECT task.separation_event_id,task.assignment_id
        FROM hr_project_offboarding_tasks task JOIN employee_projects x ON x.id=task.assignment_id
        WHERE task.id=:task AND x.project_id=:project FOR UPDATE OF x
    """, task=task_id, project=project).one_or_none()
    if task is None:
        raise HTTPException(404, "Offboarding task not found.")
    current = rows(db, TASKS + " AND task.id=:task", project=project, task=task_id).one()
    if current.version != payload.version:
        raise HTTPException(409, "Offboarding changed. Reload the project and try again.")
    if current.status == "complete" or current.status == payload.status:
        raise HTTPException(409, "This handover is already recorded.")
    version = db.scalar(text("""
        INSERT INTO hr_project_offboarding_events(separation_event_id,assignment_id,actor_id,status)
        VALUES (:event,:assignment,:actor,:status) RETURNING id
    """), {"event": task.separation_event_id, "assignment": task.assignment_id,
           "actor": manager, "status": payload.status})
    db.commit()
    return {"version": version, "status": payload.status}
