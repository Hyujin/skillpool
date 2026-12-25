"""Historical manager requests, independent HR decisions and private status notices."""

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import Field
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.core.authorization import Permission, has_permission
from app.modules.auth.accounts import email_key
from app.modules.auth.router import require_permission
from app.modules.employment_authority import lock_reporting_graph, reporting_corrections_available
from app.modules.hr import employment, reporting, reporting_reviews, scope
from app.modules.hr.personnel import Db, Input, Positive, lock_actor, lock_scope, mappings
from app.shared.models import Employee


router = APIRouter(prefix="/reporting-corrections", tags=["Reporting corrections"],
                   route_class=reporting.ReportingRoute)
Actor = Annotated[Employee, Depends(require_permission(Permission.PROFILE_READ))]
Note = Annotated[str, Field(min_length=1, max_length=500, pattern=r"^[^\x00-\x1f\x7f]+$")]


class Proposal(Input):
    assignment_id: Positive
    version: Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]
    manager_email: Annotated[str, Field(min_length=3, max_length=254)]
    starts_on: employment.BusinessDate
    ends_before: employment.BusinessDate
    reason: Note
    evidence_reference: Annotated[str, Field(min_length=1, max_length=200, pattern=r"^[^\x00-\x1f\x7f]+$")] | None = None


class Decision(Input):
    decision: Literal["approved", "rejected", "withdrawn"]
    note: Note
    version: Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]


class Outcome(Input):
    outcome: Note


def ready(db):
    if not reporting_corrections_available(db):
        raise HTTPException(503, "Reporting corrections require migration 033.")


def is_hr(actor):
    return has_permission(actor.role, Permission.HR_PERSONNEL_WRITE, active=actor.is_active)


def missing():
    raise HTTPException(404, "Reporting record unavailable.")


def day(db):
    return db.scalar(text("SELECT hr_reporting_business_day()"))


def history(db, actor, record_id):
    if record_id is not None:
        if not is_hr(actor):
            missing()
        employment.scoped_person(db, record_id, actor)
    rows = mappings(db, f"""
        SELECT r.id,r.episode_id,r.personnel_id,r.subject_id,r.reporting_manager_id,
               s.full_name AS subject,m.full_name AS manager,lower(r.valid_during) AS starts_on,
               least(upper(r.valid_during),hr_reporting_business_day()) AS ends_before,p.employment_version
        FROM hr_reporting_intervals r JOIN hr_personnel p ON p.id=r.personnel_id
        JOIN hr_employment_episodes e ON e.id=r.episode_id
        JOIN employees m ON m.id=r.reporting_manager_id JOIN employees s ON s.id=r.subject_id
        WHERE NOT isempty(r.valid_during) AND lower(r.valid_during)<hr_reporting_business_day()
          AND ((CAST(:record AS integer) IS NULL AND r.subject_id=:actor) OR
               (p.id=:record AND r.subject_department_id IN ({scope.SCOPED})
                AND r.manager_department_id IN ({scope.SCOPED})
                AND ({scope.VISIBLE_EPISODE}) AND ({scope.AUDITED_DEPARTMENTS_VISIBLE})))
        ORDER BY r.effective_on DESC
    """, actor=actor.id, record=record_id).all()
    return [{"id": r.id, "episode_id": r.episode_id, "subject": r.subject, "manager": r.manager,
             "starts_on": r.starts_on, "ends_before": r.ends_before,
             "version": employment.etag(r.personnel_id, actor.id, r.employment_version)} for r in rows]


def notices(db, actor, record_id=None):
    rows = mappings(db, f"""
        SELECT c.*,s.full_name AS subject,m.full_name AS original,n.full_name AS proposed,
               d.decision,d.decided_at,d.decided_by,d.note,p.employment_version AS current_version,
               (:hr AND {scope.department(True)} IN ({scope.SCOPED})
                   AND ({scope.VISIBLE_EPISODE}) AND ({scope.AUDITED_DEPARTMENTS_VISIBLE})
                   AND hr_reporting_review_departments(c.assignment_id,c.proposed_manager_id,c.starts_on,c.ends_before)
                       <@ ARRAY({scope.SCOPED})) AS scoped
        FROM hr_reporting_corrections c JOIN hr_personnel p ON p.id=c.personnel_id
        JOIN hr_employment_episodes e ON e.id=c.episode_id
        JOIN employees s ON s.id=c.subject_id JOIN employees m ON m.id=c.original_manager_id
        JOIN employees n ON n.id=c.proposed_manager_id
        LEFT JOIN hr_reporting_correction_decisions d ON d.correction_id=c.id
        {scope.scope_joins(True)}
        WHERE (CAST(:record AS integer) IS NULL OR c.personnel_id=:record)
          AND (:hr OR :actor IN (c.subject_id,c.requested_by)
           OR (d.decision IN ('approved','rejected') AND :actor IN (c.original_manager_id,c.proposed_manager_id)))
        ORDER BY coalesce(d.decided_at,c.requested_at) DESC
    """, actor=actor.id, hr=is_hr(actor), day=scope.today(db), record=record_id).all()
    result = []
    for row in rows:
        involved = actor.id in (row.original_manager_id, row.proposed_manager_id)
        own = actor.id == row.subject_id
        requester = actor.id == row.requested_by
        if involved and not requester and row.decision not in ("approved", "rejected"):
            continue
        if not (own or row.scoped or (involved and row.decision in ("approved", "rejected"))):
            continue
        status = row.decision or ("stale" if row.current_version != row.employment_version else "pending")
        independent = row.scoped and not (own or requester or involved)
        item = dict(id=row.id, subject=row.subject, status=status, starts_on=row.starts_on,
                    ends_before=row.ends_before, requested_at=row.requested_at, decided_at=row.decided_at,
                    submitted_by_me=requester, can_review=bool(independent and status == "pending"),
                    can_withdraw=requester and row.decision is None)
        if not involved:
            item.update(original=row.original, proposed=row.proposed, assignment_id=row.assignment_id,
                        episode_id=row.episode_id)
            if requester or independent:
                item.update(reason=row.reason, evidence_reference=row.evidence_reference, note=row.note)
        if item["can_review"] or item["can_withdraw"]:
            item["version"] = employment.etag(row.personnel_id, actor.id, row.current_version)
        result.append(item)
    return result


@router.get("/notifications")
def notifications(db: Db, actor: Actor):
    ready(db)
    updates = notices(db, actor)
    reviews = reporting_reviews.reviews(db, actor)
    return {"pending": sum(item["status"] == "pending" for item in updates),
            "review_required": sum(item.recorded_at is None for item in reviews),
            "latest": updates[0]["status"] if updates else None}


@router.get("")
def inbox(db: Db, actor: Actor, record_id: Positive | None = None):
    ready(db)
    return {"history": history(db, actor, record_id), "notices": notices(db, actor, record_id),
            "reviews": [dict(row) for row in reporting_reviews.reviews(db, actor, record_id=record_id)]}


def manager_scope(db, actor, assignment, manager, start, end):
    departments = db.scalar(text("SELECT hr_reporting_review_departments(:id,:manager,:start,:end)"),
                            {"id": assignment, "manager": manager, "start": start, "end": end})
    for department in departments:
        lock_scope(db, actor.id, department, Permission.HR_PERSONNEL_WRITE)


def validate(db, original, manager, start, end):
    if not original.starts_on or not original.starts_on <= start < end <= min(original.ends_before or day(db), day(db)):
        raise HTTPException(422, "Choose past dates within the original reporting relationship.")
    if manager in (original.subject_id, original.reporting_manager_id) or not db.scalar(text("""
        SELECT EXISTS (SELECT FROM employees WHERE id=:manager AND lower(role)='manager')
           AND hr_reporting_employment_covers(:manager,:start,:end)
    """), {"manager": manager, "start": start, "end": end}):
        raise HTTPException(422, "A different manager with employment covering the entire interval is required.")
    if db.scalar(text("SELECT hr_reporting_cycle(:subject,:manager,daterange(:start,:end,'[)'))"),
                 {"subject": original.subject_id, "manager": manager, "start": start, "end": end}):
        employment.conflict("The proposed interval creates a reporting cycle.")


def assignment(db, assignment_id):
    row = mappings(db, """
        SELECT r.*,lower(valid_during) AS starts_on,upper(valid_during) AS ends_before
        FROM hr_reporting_intervals r WHERE id=:id AND NOT isempty(valid_during)
    """, id=assignment_id).one_or_none()
    if not row:
        missing()
    return row


def commit(db):
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        employment.conflict("The reviewed history changed. Reload before continuing.")


@router.post("", status_code=201)
def submit(payload: Proposal, db: Db, actor: Actor):
    ready(db)
    lock_reporting_graph(db)
    row = assignment(db, payload.assignment_id)
    own = row.subject_id == actor.id
    if own:
        lock_actor(db, actor.id, Permission.PROFILE_READ)
        revision = db.scalar(text("""
            SELECT employment_version FROM hr_personnel WHERE id=:id AND employee_id=:actor FOR UPDATE
        """), {"id": row.personnel_id, "actor": actor.id})
        if not revision or payload.version != employment.etag(row.personnel_id, actor.id, revision):
            employment.conflict("Your reporting history changed. Reload and verify the dates.")
    else:
        if not is_hr(actor):
            missing()
        person, _ = employment.lock_historical_episode(db, row.personnel_id, row.episode_id, actor, payload.version)
        revision = employment.version(db, person)
    manager = db.scalar(text("SELECT id FROM employees WHERE lower(email)=:email AND lower(role)='manager' FOR SHARE"),
                        {"email": email_key(payload.manager_email)})
    if not manager:
        raise HTTPException(422, "Check the proposed manager's work email and employment dates.")
    if not own:
        manager_scope(db, actor, row.id, manager, payload.starts_on, payload.ends_before)
    validate(db, row, manager, payload.starts_on, payload.ends_before)
    try:
        request_id = db.scalar(text("""
            INSERT INTO hr_reporting_corrections(assignment_id,personnel_id,episode_id,subject_id,original_manager_id,
                proposed_manager_id,starts_on,ends_before,employment_version,reason,evidence_reference,requested_by)
            VALUES (:assignment,:person,:episode,:subject,:original,:manager,:start,:end,:version,:reason,:reference,:actor)
            RETURNING id
        """), {"assignment": row.id, "person": row.personnel_id, "episode": row.episode_id,
               "subject": row.subject_id, "original": row.reporting_manager_id, "manager": manager,
               "start": payload.starts_on, "end": payload.ends_before, "version": revision,
               "reason": payload.reason, "reference": payload.evidence_reference, "actor": actor.id})
        commit(db)
    except IntegrityError:
        db.rollback()
        employment.conflict("Check for overlapping pending or approved reporting corrections.")
    return {"id": request_id, "status": "pending"}


@router.post("/{request_id}/decision", status_code=201)
def decide(request_id: Positive, payload: Decision, db: Db, actor: Actor):
    ready(db)
    lock_reporting_graph(db)
    row = mappings(db, "SELECT * FROM hr_reporting_corrections WHERE id=:id FOR UPDATE", id=request_id).one_or_none()
    if not row:
        missing()
    if payload.decision == "withdrawn":
        if actor.id != row.requested_by:
            missing()
        revision = db.scalar(text("SELECT employment_version FROM hr_personnel WHERE id=:id FOR UPDATE"),
                             {"id": row.personnel_id})
        if employment.etag(row.personnel_id, actor.id, revision) != payload.version:
            employment.conflict("Reload before withdrawing this request.")
    else:
        if not is_hr(actor) or actor.id in (row.subject_id, row.requested_by, row.original_manager_id, row.proposed_manager_id):
            raise HTTPException(403, "Independent scoped HR review required.")
        person, _ = employment.lock_historical_episode(db, row.personnel_id, row.episode_id, actor, payload.version)
        revision = employment.version(db, person)
        if revision != row.employment_version:
            employment.conflict("The employment record changed. Request a new correction.")
        manager_scope(db, actor, row.assignment_id, row.proposed_manager_id, row.starts_on, row.ends_before)
        if payload.decision == "approved":
            db.execute(text("SELECT id FROM employees WHERE id=:manager FOR SHARE"), {"manager": row.proposed_manager_id})
            validate(db, assignment(db, row.assignment_id), row.proposed_manager_id, row.starts_on, row.ends_before)
    try:
        db.execute(text("""
            INSERT INTO hr_reporting_correction_decisions(correction_id,decision,decided_by,reviewed_version,note)
            VALUES (:id,:decision,:actor,:version,:note)
        """), {"id": request_id, "decision": payload.decision, "actor": actor.id,
               "version": revision, "note": payload.note})
        if payload.decision == "approved":
            reporting_reviews.create_reviews(db, row)
            db.execute(text("UPDATE hr_personnel SET employment_version=employment_version+1 WHERE id=:id"),
                       {"id": row.personnel_id})
        commit(db)
    except IntegrityError:
        db.rollback()
        employment.conflict("The request was decided or conflicts with reporting history.")
    return {"id": request_id, "status": payload.decision}


@router.post("/reviews/{review_id}/outcome", status_code=201)
def resolve(review_id: Positive, payload: Outcome, db: Db, actor: Actor):
    ready(db)
    lock_reporting_graph(db)
    lock_actor(db, actor.id, Permission.PROFILE_READ)
    task_row = mappings(db, "SELECT * FROM hr_reporting_reviews WHERE id=:id FOR UPDATE", id=review_id).one_or_none()
    if not task_row:
        missing()
    db.execute(text("""
        SELECT id FROM projects WHERE id IN (
            SELECT project_id FROM employee_projects WHERE id=:assignment
            UNION SELECT project_id FROM project_invitations WHERE id=:invitation
        ) FOR SHARE
    """), {"assignment": task_row.assignment_id, "invitation": task_row.invitation_id})
    task = next(iter(reporting_reviews.reviews(db, actor, review_id)), None)
    if not task or not task.can_resolve:
        missing()
    if task.recorded_at:
        employment.conflict("Review already completed.")
    db.execute(text("""
        INSERT INTO hr_reporting_review_outcomes(review_id,actor_id,outcome) VALUES (:id,:actor,:outcome)
    """), {"id": review_id, "actor": actor.id, "outcome": payload.outcome})
    commit(db)
    return {"id": review_id, "status": "reviewed"}
