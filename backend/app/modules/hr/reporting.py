"""Scoped, prospective reporting relationships and immutable history."""

from datetime import date, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.core.authorization import Permission
from app.modules.employment_authority import (
    reporting_available, access_available, workforce_access, reporting_corrections_available,
)
from app.modules.hr import employment, scope
from app.modules.hr.personnel import Db, Positive, PrivateRoute, lock_scope, mappings


class ReportingRoute(PrivateRoute):
    def get_route_handler(self):
        handler = super().get_route_handler()

        async def handle(request):
            try:
                return await handler(request)
            except HTTPException as error:
                codes = {403: "reporting_forbidden", 404: "reporting_scope_denied", 409: "reporting_version_conflict"}
                if error.status_code in codes and isinstance(error.detail, str):
                    raise HTTPException(error.status_code, {
                        "code": codes[error.status_code], "message": error.detail,
                    }, headers=error.headers) from error
                raise

        return handle


router = APIRouter(prefix="/hr/personnel/{record_id}/employment/{episode_id}/reporting",
                   tags=["HR reporting hierarchy"], route_class=ReportingRoute)


class Assignment(employment.VersionedDate):
    reporting_manager_id: Positive
    reason: Annotated[str, Field(min_length=1, max_length=500, pattern=r"^[^\x00-\x1f\x7f]+$")]


class ApprovedInterval(BaseModel):
    id: int
    starts_on: date
    ends_before: date
    manager_name: str


class ReportingRecord(BaseModel):
    corrections: list[ApprovedInterval] | None = Field(default=None, exclude_if=lambda v: v is None)
    id: int
    reporting_manager_id: int
    manager_name: str
    effective_on: date
    ends_before: date | None
    recorded_by: int
    recorded_at: datetime
    reason: str
    terminated_on: date | None = Field(default=None, exclude_if=lambda value:value is None)
    termination_reason: str | None = Field(default=None, exclude_if=lambda value:value is None)


class ManagerOption(BaseModel):
    id: int
    name: str


class ReportingHistory(BaseModel):
    version: str
    as_of: date
    starts_on: date
    ends_before: date | None
    earliest_effective_on: date
    can_assign: bool
    current: ReportingRecord | None
    records: list[ReportingRecord]
    managers: list[ManagerOption]
    next_cursor: int | None
    next_manager_cursor: int | None
    can_end: bool = False


class EndAssignment(employment.VersionedDate):
    reason: Annotated[str, Field(min_length=1,max_length=500,pattern=r"^[^\x00-\x1f\x7f]+$")]


def fail(status, code, message):
    raise HTTPException(status, detail={"code": code, "message": message})


def ready(db):
    if not reporting_available(db):
        fail(503, "reporting_unavailable", "Reporting hierarchy requires migration 030.")


def visible_episode(db, person, episode_id, actor):
    episode = mappings(db, f"""
        SELECT e.* FROM hr_employment_episodes e
        WHERE e.id=:episode AND e.personnel_id=:person
          AND ({scope.episode_visibility(True)}) AND ({scope.AUDITED_DEPARTMENTS_VISIBLE})
    """, episode=episode_id, person=person.id, actor=actor.id,
        intake=person.intake_department_id).one_or_none()
    if episode is None:
        fail(404, "reporting_episode_not_found", "Employment episode not found.")
    return episode


def last_assignment(db, episode_id):
    withdrawal = """AND NOT EXISTS (SELECT FROM hr_reporting_assignment_ends ending
        WHERE ending.assignment_id=r.id AND ending.ends_before=r.effective_on)""" if access_available(db) else ""
    return mappings(db, f"""
        SELECT r.* FROM hr_employment_reporting_assignments r
        WHERE episode_id=:episode {withdrawal} ORDER BY effective_on DESC LIMIT 1
    """, episode=episode_id).one_or_none()


MANAGER_SCOPE = """
SELECT e.id,e.full_name AS name,e.is_active,e.role,
       CASE WHEN EXISTS (
           SELECT 1 FROM hr_personnel person JOIN hr_employment_reconciliations r ON r.personnel_id=person.id
           WHERE person.employee_id=e.id
       ) THEN placement.department_id ELSE coalesce(placement.department_id,legacy.department_id)
       END AS department_id
FROM employees e
LEFT JOIN employee_employment legacy ON legacy.employee_id=e.id
LEFT JOIN LATERAL (
    SELECT p.department_id FROM hr_personnel person
    JOIN hr_employment_episodes episode ON episode.personnel_id=person.id
    JOIN hr_employment_placements p ON p.episode_id=episode.id
    WHERE person.employee_id=e.id AND episode.starts_on<=:day
      AND (episode.ends_before IS NULL OR episode.ends_before>:day)
      AND p.effective_on<=:day
    ORDER BY p.effective_on DESC LIMIT 1
) placement ON true
"""


def manager_department(db, employee_id, actor, day, *, validate=True):
    manager = mappings(db, f"""
        SELECT m.* FROM ({MANAGER_SCOPE}) m
        WHERE m.id=:manager AND m.department_id IN ({scope.SCOPED})
    """, manager=employee_id, actor=actor.id, day=day).one_or_none()
    if manager is None:
        fail(404, "reporting_manager_not_found", "Reporting manager not found in your department scope.")
    lock_scope(db, actor.id, manager.department_id, Permission.HR_PERSONNEL_WRITE)
    if validate and (not manager.is_active or manager.role.lower() != "manager"):
        fail(422, "invalid_reporting_manager", "Select an active, authorized manager.")
    return manager.department_id


def history_rows(db, episode_id, actor, *, before=None, limit=20, day=None):
    corrections = ""
    if reporting_corrections_available(db):
        corrections = f""", (
            SELECT jsonb_agg(jsonb_build_object('id',c.id,'starts_on',c.starts_on,
                'ends_before',c.ends_before,'manager_name',m.full_name) ORDER BY c.starts_on)
            FROM hr_approved_reporting_corrections c JOIN employees m ON m.id=c.proposed_manager_id
            WHERE c.assignment_id=r.id AND hr_reporting_review_departments(
                c.assignment_id,c.proposed_manager_id,c.starts_on,c.ends_before) <@ ARRAY({scope.SCOPED})
        ) AS corrections"""
    ending_columns = ", ending.ends_before AS terminated_on, ending.reason AS termination_reason" if access_available(db) else ""
    ending_join = "LEFT JOIN hr_reporting_assignment_ends ending ON ending.assignment_id=r.id" if ending_columns else ""
    return mappings(db, f"""
        SELECT r.id,r.reporting_manager_id,e.full_name AS manager_name,r.effective_on,
               CASE WHEN NOT EXISTS (
                   SELECT 1 FROM hr_employment_reporting_assignments next
                   WHERE next.episode_id=r.episode_id AND next.effective_on=upper(r.valid_during)
                     AND next.manager_department_id NOT IN ({scope.SCOPED})
               ) THEN upper(r.valid_during) END AS ends_before,r.recorded_by,r.recorded_at,r.reason {ending_columns} {corrections}
        FROM hr_reporting_intervals r JOIN employees e ON e.id=r.reporting_manager_id
        {ending_join}
        WHERE r.episode_id=:episode AND r.subject_department_id IN ({scope.SCOPED})
          AND r.manager_department_id IN ({scope.SCOPED})
          AND (CAST(:before AS integer) IS NULL OR r.id<:before)
          AND (CAST(:day AS date) IS NULL OR r.valid_during @> CAST(:day AS date))
        ORDER BY r.id DESC LIMIT :limit
    """, episode=episode_id, actor=actor.id, before=before, limit=limit, day=day).all()


@router.get("", response_model=ReportingHistory)
def reporting_history(record_id: Positive, episode_id: Positive, db: Db, actor: employment.Read,
                      effective_on: date | None = None, before: Positive | None = None,
                      manager_after: Positive | None = None,
                      q: Annotated[str, Query(max_length=120)] = "",
                      limit: Annotated[int, Query(ge=1, le=50)] = 20):
    ready(db)
    person = employment.scoped_person(db, record_id, actor)
    episode = visible_episode(db, person, episode_id, actor)
    day = scope.today(db)
    last = last_assignment(db, episode.id)
    earliest = max(day, episode.starts_on)
    if last:
        earliest = max(earliest, last.effective_on + timedelta(days=1))
    can_assign = bool(person.employee_id and person.employee_id != actor.id and
                      (episode.ends_before is None or earliest < episode.ends_before))
    if last and not db.scalar(text(f"""
        SELECT :manager_dept IN ({scope.SCOPED}) AND :subject_dept IN ({scope.SCOPED})
    """), {"manager_dept": last.manager_department_id, "subject_dept": last.subject_department_id, "actor": actor.id}):
        can_assign = False
    selected = effective_on or earliest
    options = []
    if can_assign and selected >= earliest and (episode.ends_before is None or selected<episode.ends_before):
        eligibility = """AND EXISTS (SELECT FROM skillpool_account_access(m.id,:day) a
            WHERE a.category='workforce' AND a.account_active AND a.eligibility='ELIGIBLE')""" if access_available(db) else ""
        options = mappings(db, f"""
            SELECT m.id,m.name FROM ({MANAGER_SCOPE}) m
            WHERE m.is_active AND lower(m.role)='manager' AND m.id<>:subject
              AND m.department_id IN ({scope.SCOPED})
              AND hr_reporting_employment_covers(m.id,:day,:end)
              {eligibility}
              AND (CAST(:after AS integer) IS NULL OR m.id>:after)
              AND strpos(lower(m.name),lower(:q))>0
            ORDER BY m.id LIMIT :limit
        """, day=selected, end=episode.ends_before, subject=person.employee_id,
            actor=actor.id, after=manager_after, q=q, limit=limit+1).all()
    rows = history_rows(db, episode.id, actor, before=before, limit=limit+1)
    current = history_rows(db, episode.id, actor, day=day, limit=1)
    return ReportingHistory(
        version=employment.etag(person.id, actor.id, employment.version(db, person)),
        as_of=day, starts_on=episode.starts_on, ends_before=episode.ends_before,
        earliest_effective_on=earliest, can_assign=can_assign,
        current=dict(current[0]) if current else None,
        records=[dict(row) for row in rows[:limit]], managers=[dict(row) for row in options[:limit]],
        next_cursor=rows[limit-1].id if len(rows)>limit else None,
        next_manager_cursor=options[limit-1].id if len(options)>limit else None,
        can_end=access_available(db) and bool(person.employee_id and person.employee_id!=actor.id))


@router.post("", status_code=201, response_model=employment.Receipt)
def assign_reporting(record_id: Positive, episode_id: Positive, payload: Assignment,
                     db: Db, actor: employment.Write):
    ready(db)
    person, episode = employment.lock_historical_episode(db, record_id, episode_id, actor, payload.version)
    day = scope.today(db)
    if person.employee_id is None:
        fail(409, "reporting_account_required", "Link the employee account before assigning a reporting manager.")
    if payload.reporting_manager_id == person.employee_id:
        fail(422, "self_reporting", "An employee cannot report to themselves.")
    if (payload.effective_on<max(day,episode.starts_on) or
            (episode.ends_before is not None and payload.effective_on>=episode.ends_before)):
        fail(422, "invalid_reporting_date", "Choose a prospective date within the employment episode.")
    last = last_assignment(db, episode.id)
    if last and payload.effective_on<=last.effective_on:
        fail(409, "reporting_date_conflict", "Choose a date after the last recorded reporting assignment.")
    if last and last.reporting_manager_id == payload.reporting_manager_id:
        fail(409, "reporting_unchanged", "The proposed reporting manager is unchanged.")
    subject_department = db.scalar(text("""
        SELECT department_id FROM hr_employment_placements WHERE episode_id=:episode
        AND effective_on<=:day ORDER BY effective_on DESC LIMIT 1
    """), {"episode": episode.id, "day": payload.effective_on})
    if subject_department is None:
        fail(409, "reporting_placement_required", "Verify the employee's effective placement first.")
    lock_scope(db, actor.id, subject_department, Permission.HR_PERSONNEL_WRITE)
    if last:
        lock_scope(db, actor.id, last.manager_department_id, Permission.HR_PERSONNEL_WRITE)
        lock_scope(db, actor.id, last.subject_department_id, Permission.HR_PERSONNEL_WRITE)
        previous_department = db.scalar(text(f"""
            SELECT m.department_id FROM ({MANAGER_SCOPE}) m WHERE m.id=:manager
        """), {"manager":last.reporting_manager_id,"day":payload.effective_on})
        if previous_department is not None:
            lock_scope(db, actor.id, previous_department, Permission.HR_PERSONNEL_WRITE)
    db.execute(text("SELECT id FROM employees WHERE id=:id FOR SHARE"), {"id": payload.reporting_manager_id})
    manager_dept = manager_department(db, payload.reporting_manager_id, actor, payload.effective_on)
    if not workforce_access(db,payload.reporting_manager_id,payload.effective_on):
        fail(422,"invalid_reporting_manager","The manager does not have eligible workforce access on the effective date.")
    if not db.scalar(text("SELECT hr_reporting_employment_covers(:manager,:day,:end)"),
                     {"manager": payload.reporting_manager_id, "day": payload.effective_on, "end": episode.ends_before}):
        fail(422, "invalid_reporting_manager", "The manager's employment must cover the reporting interval.")
    prior = employment.version(db, person)
    try:
        with db.begin_nested():
            db.execute(text("""
                INSERT INTO hr_employment_reporting_assignments
                (episode_id,reporting_manager_id,effective_on,subject_department_id,manager_department_id,
                 recorded_by,reason,employment_version)
                VALUES (:episode,:manager,:day,:subject_dept,:manager_dept,:actor,:reason,:version)
            """), {"episode":episode.id,"manager":payload.reporting_manager_id,"day":payload.effective_on,
                   "subject_dept":subject_department,"manager_dept":manager_dept,"actor":actor.id,
                   "reason":payload.reason,"version":prior})
    except IntegrityError as error:
        if getattr(error.orig,"sqlstate",None) not in {"23505","23514"}:
            raise
        fail(409, "reporting_conflict", "The reporting assignment conflicts with employment dates or creates a reporting cycle.")
    db.execute(text("UPDATE hr_personnel SET employment_version=employment_version+1 WHERE id=:id"), {"id":person.id})
    db.commit()
    return employment.Receipt(episode_id=episode.id, version=employment.etag(person.id, actor.id, prior+1))


@router.post("/{assignment_id:int}/end", status_code=201, response_model=employment.Receipt)
def end_reporting(record_id: Positive, episode_id: Positive, assignment_id: Positive,
                  payload: EndAssignment, db: Db, actor: employment.Write):
    if not access_available(db):
        fail(503,"reporting_end_unavailable","Prospective reporting termination requires migration 031.")
    person,episode=employment.lock_historical_episode(db,record_id,episode_id,actor,payload.version)
    row=mappings(db,"""
        SELECT r.*,upper(r.valid_during) AS ends_before,isempty(r.valid_during) AS withdrawn,
               ending.assignment_id IS NOT NULL AS ended
        FROM hr_reporting_intervals r LEFT JOIN hr_reporting_assignment_ends ending ON ending.assignment_id=r.id
        WHERE r.episode_id=:episode AND r.id=:id
    """,episode=episode.id,id=assignment_id).one_or_none()
    if row is None:
        fail(404,"reporting_assignment_not_found","Reporting assignment not found.")
    lock_scope(db,actor.id,row.subject_department_id,Permission.HR_PERSONNEL_WRITE)
    lock_scope(db,actor.id,row.manager_department_id,Permission.HR_PERSONNEL_WRITE)
    day=scope.today(db)
    end=payload.effective_on
    if (row.ended or row.withdrawn or end<max(day,row.effective_on) or
            (row.ends_before is not None and end>=row.ends_before) or
            (end==row.effective_on and row.effective_on<=day)):
        fail(409,"invalid_reporting_end","Choose a prospective end date, or withdraw an assignment that has not become effective.")
    prior=employment.version(db,person)
    try:
        with db.begin_nested():
            db.execute(text("""
                INSERT INTO hr_reporting_assignment_ends(assignment_id,ends_before,recorded_by,employment_version,reason)
                VALUES (:assignment,:end,:actor,:version,:reason)
            """),{"assignment":assignment_id,"end":end,"actor":actor.id,"version":prior,"reason":payload.reason})
    except IntegrityError as error:
        if getattr(error.orig,"sqlstate",None) not in {"23505","23514"}:
            raise
        fail(409,"reporting_end_conflict","Ending this relationship would invalidate another reporting interval.")
    db.execute(text("UPDATE hr_personnel SET employment_version=employment_version+1 WHERE id=:id"),{"id":person.id})
    db.commit()
    return employment.Receipt(episode_id=episode.id,version=employment.etag(person.id,actor.id,prior+1))
