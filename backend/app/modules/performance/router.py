"""HTTP routes for confidential performance evaluations."""

from datetime import timedelta
from json import dumps
from re import fullmatch
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.authorization import Permission
from app.modules.auth.router import get_db, require_permission
from app.modules.employment_authority import EmploymentAuthority, has_historical_corrections, history_impact
from app.modules.manager.assignment_lifecycle import today_in_manila
from app.modules.manager.assignments import rows
from app.shared.models import Employee

from .eligibility import (REVIEWER_ROLES, available_options, fail, manager_account, require_admin,
                          require_authority_schema, require_independent_reviewer_change, reviewer,
                          reviewer_account, select_one)
from .fiscal import (FISCAL_ACTIONS, LOCKED, annual_end, cycle_start, fiscal_action_allowed,
                     fiscal_dates, fiscal_overdue)
from .schemas import (Action, AuthorityCorrection, CycleChange, Designation, EarlyReviewException,
                      FiscalDeadlineException, Identifier, Start, Template, Track)
from .workflow import (apply_transition, audit, create_evaluation, early_exception, effective_fiscal_dates,
                       get_record, require_state)


router = APIRouter(prefix="/performance", tags=["Performance evaluations"])
evaluation_participant = require_permission(Permission.EVALUATION_PARTICIPATE)


def submission_from_event(event):
    if event is None or "original_deadline" not in event["details"]:
        return None
    return {"late": event["details"]["late"], "original_deadline": event["details"]["original_deadline"],
            "submitted_at": event["occurred_at"]}


def require_cycle_schema(db: Session = Depends(get_db), _: Employee = Depends(evaluation_participant)):
    if not select_one(db, """
        SELECT 1 WHERE to_regclass('public.ppr_review_cycles') IS NOT NULL
          AND to_regclass('public.ppr_review_cycle_events') IS NOT NULL
    """):
        fail(503, "Review cycles are unavailable until database migration 011 is applied. Contact your administrator.")


@router.get("/options", dependencies=[Depends(require_cycle_schema)])
def options(db: Session = Depends(get_db), actor: Employee = Depends(evaluation_participant)):
    return available_options(db, actor)


@router.get("")
def list_evaluations(db: Session = Depends(get_db), actor: Employee = Depends(evaluation_participant)):
    return [dict(row) for row in rows(db, """
        SELECT e.id,track,subject_name,project_name,period_key,period_start,period_end,status,final_score,supersedes_id,
               e.version, subject_id=:actor AS mine, last_submission.details->>'late'='true' AS late,
               (subject_id=:actor AND status='DRAFT' AND supersedes_id IS NULL
                AND last_submission.details IS NULL
                AND to_regclass('public.ppr_active_initial_review') IS NOT NULL) AS discardable
        FROM ppr_evaluations e LEFT JOIN LATERAL (
            SELECT details FROM ppr_audit_events WHERE evaluation_id=e.id AND action='submit'
            ORDER BY id DESC LIMIT 1
        ) last_submission ON true
        WHERE status<>'DISCARDED' AND (subject_id=:actor OR (reviewer_id=:actor AND status<>'DRAFT'
          AND (:manager OR (:can_review AND NOT (track='employee' AND assignment_id IS NOT NULL)))))
        ORDER BY e.id DESC
    """, actor=actor.id, manager=manager_account(actor), can_review=reviewer_account(actor))]


@router.get("/{evaluation_id:int}")
def detail(evaluation_id: int, db: Session = Depends(get_db), actor: Employee = Depends(evaluation_participant)):
    record = get_record(db, evaluation_id, actor)
    employment = EmploymentAuthority(db, record.subject_id)
    employment_review_required = employment.reconciled and not employment.covers(record.period_start, record.period_end)
    if not employment_review_required and has_historical_corrections(db):
        impact = history_impact(":employee", ":start", ":end")
        employment_review_required = bool(db.scalar(text(f"SELECT {impact}"), {
            "employee": record.subject_id, "start": record.period_start, "end": record.period_end,
        }))
    end = annual_end(record)
    today = today_in_manila()
    schedule = effective_fiscal_dates(db, record)
    original_deadline = fiscal_dates(record)["self_evaluation"][1] if schedule else None
    events = [dict(row) for row in rows(db, """
        SELECT actor_id,action,from_status,to_status,occurred_at,details
        FROM ppr_audit_events WHERE evaluation_id=:id ORDER BY id
    """, id=evaluation_id)]
    submission = submission_from_event(next((event for event in reversed(events) if event["action"] == "submit"), None))
    late = bool(submission and submission["late"])
    return {**dict(record), "schedule": schedule, "overdue": fiscal_overdue(schedule, record.status, today, late),
            "employment_review_required": employment_review_required,
            "submission": submission, "today": today, "submission_deadline": original_deadline,
            "in_window_actions": [action for action in FISCAL_ACTIONS if fiscal_action_allowed(schedule, action, today, late)] if schedule else None,
            "mine": record.subject_id == actor.id, "can_review": record.reviewer_id == actor.id,
            "annual_wait_until": end if end and record.status != LOCKED and today_in_manila() <= end
            and not early_exception(db, record.id) else None,
            "audit": events}


@router.post("", status_code=201, dependencies=[Depends(require_cycle_schema)])
def create(payload: Start, db: Session = Depends(get_db), actor: Employee = Depends(evaluation_participant)):
    return create_evaluation(payload, db, actor)


@router.post("/{evaluation_id:int}/actions")
def transition(evaluation_id: int, payload: Action, db: Session = Depends(get_db),
               actor: Employee = Depends(evaluation_participant)):
    return apply_transition(evaluation_id, payload, db, actor)


@router.get("/administration/cycles")
def list_cycles(db: Session = Depends(get_db), actor: Employee = Depends(evaluation_participant)):
    require_admin(actor)
    require_cycle_schema(db, actor)
    return [dict(row) for row in rows(db, """
        SELECT c.cycle_key, c.is_open, e.actor_id, e.reason, e.occurred_at
        FROM ppr_review_cycles c JOIN LATERAL (
            SELECT actor_id, reason, occurred_at FROM ppr_review_cycle_events
            WHERE cycle_key=c.cycle_key ORDER BY id DESC LIMIT 1
        ) e ON true ORDER BY c.cycle_key DESC
    """)]


@router.put("/administration/cycles", status_code=204)
def change_cycle(payload: CycleChange, db: Session = Depends(get_db),
                 actor: Employee = Depends(evaluation_participant)):
    require_admin(actor)
    require_cycle_schema(db, actor)
    reason = payload.reason.strip()
    if not reason:
        fail(422, "Enter a reason for changing the review cycle.")
    today = today_in_manila()
    if payload.project_id is not None:
        if payload.year or payload.quarter:
            fail(422, "Select either a recurring period or a post-project cycle.")
        project = select_one(db, """
            SELECT start_date FROM projects WHERE id=:id AND source='manager'
        """, id=payload.project_id)
        if project is None:
            fail(404, "Project not found.")
        if payload.is_open and (not project.start_date or project.start_date > today):
            fail(422, "The project must have a recorded start date that has arrived.")
        key = f"project-{payload.project_id}"
    else:
        if not payload.year or not payload.quarter:
            fail(422, "Select a year and quarter.")
        if payload.is_open and cycle_start(payload.year, payload.quarter) > today:
            fail(422, "Future review cycles cannot be opened.")
        key = f"{payload.year}-Q{payload.quarter}"
    changed = select_one(db, """
        INSERT INTO ppr_review_cycles AS c(cycle_key,is_open)
        SELECT :key,:is_open WHERE :is_open OR EXISTS (
            SELECT FROM ppr_review_cycles WHERE cycle_key=:key
        )
        ON CONFLICT (cycle_key) DO UPDATE SET is_open=EXCLUDED.is_open
        WHERE c.is_open <> EXCLUDED.is_open RETURNING cycle_key
    """, key=key, is_open=payload.is_open)
    if changed is None:
        fail(409, "The review cycle is already in the requested state.")
    rows(db, """
        INSERT INTO ppr_review_cycle_events(cycle_key,actor_id,is_open,reason) VALUES (:key,:actor,:is_open,:reason)
    """, key=key, actor=actor.id, is_open=payload.is_open, reason=reason)
    db.commit()


@router.post("/administration/evaluations/{evaluation_id}/fiscal-deadline-exception", status_code=204)
def extend_fiscal_deadline(evaluation_id: Identifier, payload: FiscalDeadlineException,
                           db: Session = Depends(get_db), actor: Employee = Depends(evaluation_participant)):
    require_admin(actor)
    record = get_record(db, evaluation_id, actor, lock=True, administer=True)
    if record.subject_id == actor.id:
        fail(403, "Administrators cannot approve exceptions for their own evaluation.")
    schedule = fiscal_dates(record)
    if schedule is None or record.status == LOCKED:
        fail(409, "Only unfinished fiscal evaluations can receive a deadline exception.")
    _, original = schedule[payload.phase]
    prior_deadline = effective_fiscal_dates(db, record)[payload.phase][1]
    today = today_in_manila()
    if not max(today, prior_deadline + timedelta(days=1)) <= payload.until <= max(today, original) + timedelta(days=30):
        fail(422, "Select a later deadline within the 30-day exception limit.")
    audit(db, record.id, actor.id, "fiscal_deadline_exception", record.status, record.status,
          {"reason": payload.reason, "phase": payload.phase, "original_deadline": original.isoformat(),
           "previous_deadline": prior_deadline.isoformat(), "until": payload.until.isoformat()})
    db.commit()


@router.post("/administration/evaluations/{evaluation_id}/early-annual-approval", status_code=204)
def approve_early_annual(evaluation_id: Identifier, payload: EarlyReviewException, db: Session = Depends(get_db),
                         actor: Employee = Depends(evaluation_participant)):
    require_admin(actor)
    record = get_record(db, evaluation_id, actor, lock=True, administer=True)
    end = annual_end(record)
    if not end or today_in_manila() > end or record.status == LOCKED:
        fail(409, "An early exception applies only to an unfinished annual review before its period ends.")
    if actor.id == record.subject_id:
        fail(403, "Administrators cannot approve an early exception for their own evaluation.")
    if not payload.reason.strip():
        fail(422, "Enter a reason for early annual review.")
    if early_exception(db, record.id):
        fail(409, "An early annual exception is already recorded.")
    audit(db, record.id, actor.id, "early_annual_approval", record.status, record.status,
          {"reason": payload.reason.strip()})
    db.commit()


def require_designation_history_schema(db):
    if not select_one(db, "SELECT to_regclass('public.ppr_reviewer_designation_history') AS history").history:
        fail(503, "Reviewer designation history requires database migration 014. Contact your administrator.")


@router.get("/administration/{scope}/{target_id}/reviewer-history")
def designation_history(
        scope: Literal["individuals", "projects"], target_id: Identifier,
        before_id: Annotated[int | None, Query(gt=0, le=9223372036854775807)] = None,
        limit: Annotated[int, Query(ge=1, le=100)] = 50,
        db: Session = Depends(get_db), actor: Employee = Depends(evaluation_participant)):
    require_admin(actor)
    require_designation_history_schema(db)
    target_column = "subject_id" if scope == "individuals" else "project_id"
    events = [dict(row) for row in rows(db, f"""
        SELECT id,designation_type,subject_id,project_id,evaluation_period,review_types,
               previous_reviewer_id,new_reviewer_id,actor_id,occurred_at,action
        FROM ppr_reviewer_designation_history
        WHERE {target_column}=:target AND (CAST(:before AS bigint) IS NULL OR id<:before)
        ORDER BY id DESC LIMIT :limit
    """, target=target_id, before=before_id, limit=limit + 1)]
    return {"events": events[:limit], "next_before_id": events[limit - 1]["id"] if len(events) > limit else None}


@router.put("/administration/projects/{project_id}/reviewer", status_code=204)
def designate(project_id: Identifier, payload: Designation, db: Session = Depends(get_db),
              actor: Employee = Depends(evaluation_participant)):
    require_admin(actor)
    if payload.reviewer_id == actor.id:
        fail(403, "Administrators cannot designate themselves as reviewer.")
    project = select_one(db, "SELECT created_by FROM projects WHERE id=:id AND source='manager'", id=project_id)
    if not project:
        fail(404, "Project not found.")
    require_independent_reviewer_change(db, actor.id, project.created_by, project_id)
    assigned = reviewer(db, payload.reviewer_id, project.created_by)
    require_designation_history_schema(db)
    rows(db, """
        INSERT INTO ppr_project_reviewers(project_id,reviewer_id,designated_by,designated_at)
        VALUES(:id,:reviewer,:actor,clock_timestamp())
        ON CONFLICT(project_id) DO UPDATE SET reviewer_id=excluded.reviewer_id,
          designated_by=excluded.designated_by,designated_at=clock_timestamp()
        WHERE ppr_project_reviewers.reviewer_id IS DISTINCT FROM excluded.reviewer_id
    """, id=project_id, reviewer=assigned, actor=actor.id)
    db.commit()


@router.put("/administration/individuals/{subject_id}/reviewer", status_code=204)
def designate_individual(subject_id: Identifier, payload: Designation, db: Session = Depends(get_db),
                         actor: Employee = Depends(evaluation_participant)):
    require_admin(actor)
    if payload.reviewer_id == actor.id:
        fail(403, "Administrators cannot designate themselves as reviewer.")
    require_independent_reviewer_change(db, actor.id, subject_id)
    if not select_one(db, "SELECT id FROM employees WHERE id=:id AND is_active", id=subject_id):
        fail(404, "Assessment author not found.")
    assigned = reviewer(db, payload.reviewer_id, subject_id)
    require_designation_history_schema(db)
    rows(db, """
        INSERT INTO ppr_individual_reviewers(subject_id,reviewer_id,designated_by,designated_at)
        VALUES(:id,:reviewer,:actor,clock_timestamp())
        ON CONFLICT(subject_id) DO UPDATE SET reviewer_id=excluded.reviewer_id,
          designated_by=excluded.designated_by,designated_at=clock_timestamp()
        WHERE ppr_individual_reviewers.reviewer_id IS DISTINCT FROM excluded.reviewer_id
    """, id=subject_id, reviewer=assigned, actor=actor.id)
    db.commit()


@router.post("/administration/templates/{track}", status_code=201)
def publish_template(track: Track, payload: Template, db: Session = Depends(get_db),
                     actor: Employee = Depends(evaluation_participant)):
    require_admin(actor)
    rows(db, "SELECT pg_advisory_xact_lock(hashtext(:key))", key=f"ppr_template_{track}")
    row = select_one(db, """
        INSERT INTO ppr_templates(track,version,criteria,created_by)
        SELECT :track,coalesce(max(version),0)+1,CAST(:criteria AS jsonb),:actor
        FROM ppr_templates WHERE track=:track RETURNING version
    """, track=track, criteria=dumps(payload.model_dump(mode="json")["criteria"]), actor=actor.id)
    db.commit()
    return {"version": row.version}


@router.get("/administration/templates/{track}")
def current_template(track: Track, db: Session = Depends(get_db), actor: Employee = Depends(evaluation_participant)):
    require_admin(actor)
    return dict(select_one(db, """
        SELECT version,criteria FROM ppr_templates WHERE track=:track ORDER BY version DESC LIMIT 1
    """, track=track))


@router.get("/administration/evaluations/{evaluation_id}/metadata")
def reassignment_metadata(evaluation_id: int, db: Session = Depends(get_db),
                          actor: Employee = Depends(evaluation_participant)):
    require_admin(actor)
    record = select_one(db, """
        SELECT version,status FROM ppr_evaluations WHERE id=:id AND status NOT IN ('FINALIZED_LOCKED','DISCARDED')
    """, id=evaluation_id)
    if not record:
        fail(404, "Open evaluation not found.")
    return dict(record)


@router.post("/administration/evaluations/{evaluation_id}/correct-reviewer-authority")
def correct_reviewer_authority(evaluation_id: Identifier, payload: AuthorityCorrection,
                               db: Session = Depends(get_db), actor: Employee = Depends(evaluation_participant)):
    require_admin(actor)
    require_authority_schema(db)
    record = get_record(db, evaluation_id, actor, lock=True, administer=True)
    require_independent_reviewer_change(db, actor.id, record.subject_id, record.project_id, record.reviewer_id)
    if (record.version, record.subject_id, record.reviewer_id) != (
            payload.version, payload.subject_id, payload.reviewer_id):
        fail(409, "Evaluation version, subject, or reviewer has changed.")
    require_state(record, "DRAFT")
    reason = payload.reason.strip()
    if not reason:
        fail(422, "Enter a reason for correcting reviewer authority.")
    if (record.track != "employee" or record.project_id is not None or record.assignment_id is not None
            or record.supersedes_id is not None or record.reviewer_authority != "project_manager"
            or not fullmatch(r"[0-9]{4}-Q[1-4]", record.period_key)):
        fail(409, "This evaluation is not eligible for a reporting-manager authority correction.")

    # Lock the subject so a new designation cannot acquire its foreign-key lock
    # between checking the fallback and committing the correction.
    select_one(db, "SELECT id FROM employees WHERE id=:id FOR UPDATE", id=record.subject_id)
    evidence = select_one(db, """
        SELECT h.employee_id FROM employee_employment h
        JOIN employees r ON r.id=h.reporting_manager_id
        WHERE h.employee_id=:subject AND r.id=:reviewer AND r.is_active
          AND lower(r.role)=ANY(CAST(:reviewer_roles AS text[]))
        AND h.updated_at<=:created_at
        AND NOT EXISTS (SELECT FROM ppr_individual_reviewers WHERE subject_id=h.employee_id)
        FOR SHARE OF h,r
    """, subject=record.subject_id, reviewer=record.reviewer_id, created_at=record.created_at,
        reviewer_roles=REVIEWER_ROLES)
    provenance = select_one(db, """
        SELECT count(*) FILTER (WHERE action='created')=1
           AND count(*) FILTER (WHERE action='created' AND actor_id=:subject AND from_status IS NULL AND to_status='DRAFT'
             AND details->>'reviewer_id'=:reviewer AND details->>'authority'='project_manager')=1
           AND count(*) FILTER (WHERE action IN ('reassign','reviewer_authority_corrected'))=0 AS verified
        FROM ppr_audit_events WHERE evaluation_id=:id
    """, id=record.id, subject=record.subject_id, reviewer=str(record.reviewer_id))
    if not evidence or not provenance.verified:
        fail(409, "The original reporting-manager fallback could not be verified.")

    corrected = "reporting_manager"
    rows(db, """
        UPDATE ppr_evaluations SET reviewer_authority=:authority,version=version+1 WHERE id=:id
    """, id=record.id, authority=corrected)
    audit(db, record.id, actor.id, "reviewer_authority_corrected", record.status, record.status,
          {"previous_authority": record.reviewer_authority, "corrected_authority": corrected,
           "reviewer_id": record.reviewer_id, "reason": reason})
    db.commit()
    return {"id": record.id, "version": record.version + 1, "reviewer_authority": corrected}
