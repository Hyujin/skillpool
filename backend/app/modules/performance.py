"""Confidential performance evaluations and their review transitions."""

from calendar import monthrange
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from json import dumps
from re import fullmatch
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, HttpUrl, model_validator
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.authorization import Permission, enforce_permission, has_permission, privileged_roles_for
from app.modules.auth.router import get_db, require_permission
from app.modules.employment_authority import EmploymentAuthority, has_historical_corrections, history_impact
from app.modules.manager.assignment_lifecycle import today_in_manila
from app.modules.manager.assignments import rows
from app.shared.models import Employee

router = APIRouter(prefix="/performance", tags=["Performance evaluations"])
Track = Literal["employee", "manager", "project"]
Note = Annotated[str, Field(min_length=1, max_length=4000, pattern=r"^[^\x00]+$")]
Key = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]{0,39}$")]
Rating = Annotated[int, Field(strict=True, ge=1, le=5)]
Identifier = Annotated[int, Field(gt=0, le=2147483647)]
LOCKED = "FINALIZED_LOCKED"
evaluation_participant = require_permission(Permission.EVALUATION_PARTICIPATE)
REVIEWER_ROLES = list(privileged_roles_for(Permission.PERFORMANCE_REVIEW))
ASSIGNMENT_REVIEWER_ROLES = [role for role in REVIEWER_ROLES
                            if role in privileged_roles_for(Permission.PERFORMANCE_TRACK_MANAGE)]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Criterion(Input):
    key: Key
    label: Note
    weight: int = Field(strict=True, ge=1, le=100)


class Template(Input):
    criteria: list[Criterion] = Field(min_length=1, max_length=20)

    @model_validator(mode="after")
    def validate_weights(self):
        if sum(item.weight for item in self.criteria) != 100 or len({item.key for item in self.criteria}) != len(self.criteria):
            raise ValueError("Criterion keys must be unique and weights must total 100.")
        return self


class RatedItem(Input):
    rating: Rating | None = None
    evidence: str = Field(default="", max_length=4000, pattern=r"^[^\x00]*$")


class Assessment(Input):
    criteria: dict[Key, RatedItem] = Field(max_length=20)
    comments: str = Field(default="", max_length=4000, pattern=r"^[^\x00]*$")
    development: Note | None = None


class Review(Input):
    ratings: dict[Key, Rating | None] = Field(max_length=20)
    reasons: dict[Key, Note] = Field(default_factory=dict, max_length=20)
    comments: Note
    development: Note | None = None


class Discussion(Input):
    kind: Literal["in_person", "external_video", "exception", "consultation"]
    scheduled_at: datetime | None = None
    meeting_url: HttpUrl | None = None
    completed: bool = False
    notes: Note

    @model_validator(mode="after")
    def validate_meeting(self):
        if self.kind == "exception":
            if not any(character.isalnum() for character in self.notes):
                raise ValueError("Explain why a one-on-one meeting is not required.")
            if self.scheduled_at or self.completed:
                raise ValueError("A one-on-one waiver cannot include meeting scheduling or completion.")
        if self.scheduled_at and self.scheduled_at.utcoffset() is None:
            raise ValueError("Use a timezone-aware meeting timestamp.")
        if self.completed and self.scheduled_at and self.scheduled_at > datetime.now(timezone.utc):
            raise ValueError("A future discussion cannot be recorded as completed.")
        if self.meeting_url and self.kind != "external_video":
            raise ValueError("Meeting links are for external video discussions.")
        return self


class Start(Input):
    track: Track
    year: int | None = Field(default=None, ge=2000, le=2200)
    quarter: int | None = Field(default=None, ge=1, le=4)
    project_id: Identifier | None = None
    assignment_id: Identifier | None = None
    post_project: bool = False
    calendar: Literal["fiscal", "legacy"] = "legacy"


class Action(Input):
    version: int = Field(gt=0)
    action: Literal["save", "submit", "begin_review", "return", "review", "respond", "discussion",
                    "finalize", "amend", "reassign", "discard"]
    assessment: Assessment | None = None
    review: Review | None = None
    discussion: Discussion | None = None
    note: Note | None = None
    reviewer_id: Identifier | None = None


class Designation(Input):
    reviewer_id: Identifier


class AuthorityCorrection(Input):
    version: int = Field(gt=0)
    subject_id: Identifier
    reviewer_id: Identifier
    reason: Note


class CycleChange(Input):
    year: int | None = Field(default=None, ge=2000, le=2200)
    quarter: int | None = Field(default=None, ge=1, le=4)
    project_id: Identifier | None = None
    is_open: bool
    reason: Note


class EarlyReviewException(Input):
    reason: Note


def fail(code, message):
    raise HTTPException(code, message)


def period(year, quarter):
    month = 3 * quarter
    return date(year, 1 if quarter == 4 else month - 2, 1), date(year, month, monthrange(year, month)[1])


def cycle_start(year, quarter):
    return date(year, (quarter - 1) * 3 + 1, 1)


def equivalent_review_keys(key):
    match = fullmatch(r"(FY)?([0-9]{4})-Q([1-4])", key)
    if match:
        fiscal, year, quarter = match[1], match[2], int(match[3])
        if fiscal and quarter in (1, 2):
            return [f"{year}-Q{quarter + 1}", key]
        if not fiscal and quarter in (2, 3):
            return [key, f"FY{year}-Q{quarter - 1}"]
    return [key]


def fiscal_governs_legacy_period(year, quarter, today):
    return quarter in (2, 3) and cycle_start(year, quarter) <= today <= period(year, quarter)[1]


def fiscal_quarter(year, quarter):
    """Fiscal years are named by their April start year."""
    month = (quarter * 3) % 12 + 1
    year += quarter == 4
    last_month = month + 2
    return date(year, month, 1), date(year, last_month, monthrange(year, last_month)[1])


def current_fiscal_quarter(today):
    return today.year - (today.month < 4), ((today.month - 4) % 12) // 3 + 1


def fiscal_schedule(year, quarter):
    start, end = fiscal_quarter(year, quarter)
    deadline = end - timedelta(days=30)
    return {
        "self_evaluation": (start, deadline),
        "discussion": (deadline + timedelta(days=1), deadline + timedelta(days=14)),
        "counterremarks": (deadline + timedelta(days=15), deadline + timedelta(days=28)),
        "closure": (end - timedelta(days=1), end),
    }


FISCAL_ACTIONS = {
    "save": ("self_evaluation",), "submit": ("self_evaluation",),
    "begin_review": ("discussion",), "discussion": ("discussion",),
    "return": ("discussion",), "review": ("discussion", "counterremarks"),
    "respond": ("counterremarks",), "finalize": ("counterremarks",),
    "amend": (), "reassign": ("discussion", "counterremarks"),
}


def fiscal_dates(record):
    key = fullmatch(r"FY([0-9]{4})-Q([1-4])(?:-assignment-[1-9][0-9]*)?", record.period_key)
    return fiscal_schedule(int(key[1]), int(key[2])) if key else None


def effective_fiscal_dates(db, record):
    schedule = fiscal_dates(record)
    if schedule is None:
        return None
    for event in rows(db, """
        SELECT DISTINCT ON (details->>'phase') details->>'phase' AS phase, details->>'until' AS until
        FROM ppr_audit_events WHERE evaluation_id=:id AND action='fiscal_deadline_exception'
        ORDER BY details->>'phase', id DESC
    """, id=record.id):
        starts, _ = schedule[event.phase]
        schedule[event.phase] = (starts, date.fromisoformat(event.until))
    return schedule


def fiscal_action_allowed(schedule, action, today, late=False):
    if schedule is not None:
        start, _ = schedule["self_evaluation"]
        _, close = schedule["closure"]
        if start <= today <= close and (
            action in {"save", "submit"} or
            (late and action in {"begin_review", "discussion", "return", "review", "respond", "finalize"})
        ):
            return True
    return schedule is None or any(
        schedule[phase][0] <= today <= schedule[phase][1] for phase in FISCAL_ACTIONS[action]
    )


def fiscal_overdue(schedule, record_status, today, late=False):
    if schedule is None or record_status == LOCKED:
        return False
    phase = {"DRAFT": "self_evaluation", "SUBMITTED": "discussion"}.get(record_status, "counterremarks")
    deadline = schedule[phase][1]
    if late and record_status != "DRAFT":
        deadline = max(deadline, schedule["closure"][1])
    return today > deadline


def submission_from_event(event):
    if event is None or "original_deadline" not in event["details"]:
        return None
    return {"late": event["details"]["late"], "original_deadline": event["details"]["original_deadline"],
            "submitted_at": event["occurred_at"]}


def late_submission(db, evaluation_id):
    event = select_one(db, """
        SELECT details->>'late' AS late FROM ppr_audit_events
        WHERE evaluation_id=:id AND action='submit' ORDER BY id DESC LIMIT 1
    """, id=evaluation_id)
    return bool(event and event.late == "true")


def discussion_satisfied(record):
    return bool(record.discussion and (record.discussion["kind"] == "exception" or record.discussion["completed"]))


def require_cycle_schema(db: Session = Depends(get_db), _: Employee = Depends(evaluation_participant)):
    if not select_one(db, """
        SELECT 1 WHERE to_regclass('public.ppr_review_cycles') IS NOT NULL
          AND to_regclass('public.ppr_review_cycle_events') IS NOT NULL
    """):
        fail(503, "Review cycles are unavailable until database migration 011 is applied. Contact your administrator.")


def require_open_cycle(db, key):
    if not select_one(db, """
        SELECT cycle_key FROM ppr_review_cycles WHERE cycle_key=:key AND is_open FOR SHARE
    """, key=key):
        fail(409, "This review cycle is closed. Contact a performance administrator.")


def require_authority_schema(db):
    if not select_one(db, """
        SELECT 1 FROM pg_constraint WHERE conrelid=to_regclass('public.ppr_evaluations')
          AND conname='ppr_evaluations_reviewer_authority_values' AND convalidated
    """):
        fail(503, "Reviewer authority requires database migration 012. Contact your administrator.")


def employment_record(db, actor, *, reconciled=False):
    return select_one(db, """
        SELECT h.hire_date,h.separation_date,h.reporting_manager_id,d.reviewer_id AS designated_reviewer_id
        FROM employees e LEFT JOIN employee_employment h ON h.employee_id=e.id
        LEFT JOIN ppr_individual_reviewers d ON d.subject_id=e.id
        WHERE e.id=:actor AND (h.employee_id IS NOT NULL OR :reconciled)
    """, actor=actor, reconciled=reconciled)


def individual_authority(employment, track):
    if track == "manager":
        return employment.designated_reviewer_id, "line_manager"
    if employment.designated_reviewer_id is not None:
        return employment.designated_reviewer_id, "designated_reviewer"
    return employment.reporting_manager_id, "reporting_manager"


def overlaps(employment, start, end):
    return bool(employment and employment.hire_date and employment.hire_date <= end and
                (employment.separation_date is None or employment.separation_date >= start))


def annual_end(record):
    if fullmatch(r"[0-9]{4}-Q4", record.period_key):
        return date(int(record.period_key[:4]), 12, 31)
    return None


def early_exception(db, evaluation_id):
    return select_one(db, """
        SELECT id FROM ppr_audit_events WHERE evaluation_id=:id AND action='early_annual_approval'
    """, id=evaluation_id)


def score(criteria, ratings):
    applicable = [(item["weight"], ratings[item["key"]]) for item in criteria if ratings[item["key"]] is not None]
    if not applicable:
        fail(422, "At least one criterion must have a rating.")
    return (Decimal(sum(weight * rating for weight, rating in applicable)) /
            sum(weight for weight, _ in applicable)).quantize(Decimal(".01"), rounding=ROUND_HALF_UP)


def select_one(db, sql, **params):
    return rows(db, sql, **params).first()


def require_admin(actor):
    enforce_permission(actor, Permission.PERFORMANCE_ADMINISTER,
                       detail="Performance administration requires an administrator.")


def performance_admin(actor):
    return has_permission(actor.role, Permission.PERFORMANCE_ADMINISTER, active=actor.is_active)


def require_independent_reviewer_change(db, actor_id, subject_id, project_id=None, reviewer_id=None):
    if actor_id in (subject_id, reviewer_id) or (project_id is not None and select_one(db, """
        SELECT 1 FROM projects WHERE id=:project AND created_by=:actor FOR SHARE
    """, project=project_id, actor=actor_id)):
        fail(403, "A different administrator must handle this reviewer change.")


def manager_account(actor):
    return has_permission(actor.role, Permission.PERFORMANCE_TRACK_MANAGE, active=actor.is_active)


def reviewer_account(actor):
    return has_permission(actor.role, Permission.PERFORMANCE_REVIEW, active=actor.is_active)


def reviewer(db, employee_id, subject_id, authority=None):
    if employee_id == subject_id:
        fail(422, "The reviewer must be different from the assessment author.")
    result = select_one(db, """
        SELECT id FROM employees WHERE id=:id AND is_active AND lower(role)=ANY(CAST(:reviewer_roles AS text[]))
    """, id=employee_id, reviewer_roles=ASSIGNMENT_REVIEWER_ROLES if authority == "project_manager" else REVIEWER_ROLES)
    if result is None:
        fail(409, "An active and authorized reviewer must be designated before continuing.")
    return result.id


ASSIGNMENTS = """
SELECT x.id,x.start_date,
       CASE WHEN x.assignment_status='COMPLETED' THEN x.effective_end_date ELSE x.end_date END AS end_date,
       p.id AS project_id,p.name,p.created_by
FROM employee_projects x JOIN projects p ON p.id=x.project_id
WHERE x.employee_id=:actor AND p.source='manager' AND x.start_date IS NOT NULL
  AND ((x.assignment_status='COMPLETED' AND x.effective_end_date BETWEEN x.start_date AND :today)
    OR (p.status='COMPLETED' AND x.assignment_status='ACTIVE' AND x.source_invitation_id IS NOT NULL
        AND x.end_date BETWEEN x.start_date AND :today))
"""

QUARTER_ASSIGNMENT_INTERVAL = """(x.assignment_status='ACTIVE' OR (x.assignment_status='COMPLETED' AND x.effective_end_date IS NOT NULL))
  AND x.start_date <= :end AND COALESCE(x.effective_end_date,x.end_date) >= :start
  AND x.start_date <= COALESCE(x.effective_end_date,x.end_date)
"""


QUARTER_ASSIGNMENTS = """
SELECT x.id,x.start_date,COALESCE(x.effective_end_date,x.end_date) AS end_date,
       p.id AS project_id,p.name,p.created_by
FROM employee_projects x JOIN projects p ON p.id=x.project_id
JOIN employees owner ON owner.id=p.created_by AND owner.is_active
    AND lower(owner.role)=ANY(CAST(:reviewer_roles AS text[]))
WHERE x.employee_id=:actor AND p.source='manager'
  AND """ + QUARTER_ASSIGNMENT_INTERVAL

def staffed_project_ids(db, actor_id, start, end):
    return {row.project_id for row in rows(db, """
        SELECT DISTINCT x.project_id FROM employee_projects x JOIN projects p ON p.id=x.project_id
        WHERE p.created_by=:actor AND p.source='manager' AND
    """ + QUARTER_ASSIGNMENT_INTERVAL, actor=actor_id, start=start, end=end)}


PROJECTS = """
SELECT p.id,p.name,p.start_date,p.end_date,p.status,p.created_by,g.reviewer_id
FROM projects p LEFT JOIN ppr_project_reviewers g ON g.project_id=p.id
WHERE p.created_by=:actor AND p.source='manager'
"""

EVALUATION = """
SELECT e.*, t.criteria, r.full_name AS reviewer_name
FROM ppr_evaluations e JOIN ppr_templates t ON t.track=e.track AND t.version=e.template_version
JOIN employees r ON r.id=e.reviewer_id
WHERE e.id=:id
"""


def get_record(db, evaluation_id, actor, *, lock=False, administer=False):
    admin_access = administer and performance_admin(actor)
    row = select_one(db, EVALUATION + """
        AND e.status<>'DISCARDED'
        AND (:admin OR e.subject_id=:actor OR (e.reviewer_id=:actor AND e.status<>'DRAFT' AND (:manager OR (:can_review AND NOT (e.track='employee' AND e.assignment_id IS NOT NULL)))))
    """ + (" FOR UPDATE OF e" if lock else ""),
        id=evaluation_id, actor=actor.id, admin=admin_access, manager=manager_account(actor), can_review=reviewer_account(actor))
    if row is None:
        fail(404, "Evaluation not found.")
    return row


def audit(db, record_id, actor_id, action, before, after, details):
    rows(db, """
        INSERT INTO ppr_audit_events(evaluation_id,actor_id,action,from_status,to_status,details)
        VALUES(:id,:actor,:action,:before,:after,CAST(:details AS jsonb))
    """, id=record_id, actor=actor_id, action=action, before=before, after=after, details=dumps(details))


@router.get("/options", dependencies=[Depends(require_cycle_schema)])
def options(db: Session = Depends(get_db), actor: Employee = Depends(evaluation_participant)):
    today = today_in_manila()
    individual_tracks = ["employee", "manager"] if manager_account(actor) else ["employee"]
    projects = rows(db, PROJECTS, actor=actor.id).all() if manager_account(actor) else []
    authority = EmploymentAuthority(db, actor.id)
    employment = employment_record(db, actor.id, reconciled=authority.reconciled)
    eligible_period = authority.covers if authority.reconciled else lambda start, end: overlaps(employment, start, end)
    reviewer_roles = {row.id: row.role for row in rows(db, """
        SELECT id,lower(role) AS role FROM employees
        WHERE is_active AND lower(role)=ANY(CAST(:reviewer_roles AS text[])) AND id<>:actor
    """, actor=actor.id, reviewer_roles=REVIEWER_ROLES)}
    reviewer_ids = reviewer_roles.keys()
    eligible_tracks = [track for track in individual_tracks
                       if employment and individual_authority(employment, track)[0] in reviewer_ids]
    existing = {(row.track, row.project_id, row.period_key) for row in rows(db, """
        SELECT track,project_id,period_key FROM ppr_evaluations WHERE subject_id=:actor
        OR (:manager AND track='project' AND project_id IN (SELECT id FROM projects WHERE created_by=:actor AND source='manager'))
    """, actor=actor.id, manager=manager_account(actor))}
    open_keys = {row.cycle_key for row in rows(db, "SELECT cycle_key FROM ppr_review_cycles WHERE is_open")}
    periods = []
    for key in sorted(open_keys, reverse=True):
        if "-Q" not in key:
            continue
        year, quarter = int(key[:4]), int(key[-1])
        if cycle_start(year, quarter) > today or fiscal_governs_legacy_period(year, quarter, today):
            continue
        start, end = period(year, quarter)
        equivalents = equivalent_review_keys(key)
        available_tracks = [track for track in eligible_tracks if eligible_period(start, end)
                            and all((track, None, alias) not in existing for alias in equivalents)]
        eligible_projects = [p.id for p in projects if p.start_date and p.start_date <= min(end, today)
                             and (p.end_date is None or p.end_date >= max(start, p.start_date))
                             and p.reviewer_id in reviewer_ids
                             and (not authority.reconciled or authority.covers(
                                 max(start, p.start_date), min(end, p.end_date or end)))
                             and all(("project", p.id, alias) not in existing for alias in equivalents)]
        if available_tracks or eligible_projects:
            periods.append({"key": key, "year": year, "quarter": quarter,
                            "individual": bool(available_tracks), "individual_tracks": available_tracks, "project_ids": eligible_projects})
    year, quarter = current_fiscal_quarter(today)
    start, end = fiscal_quarter(year, quarter)
    key = f"FY{year}-Q{quarter}"
    quarterly_assignments = []
    if today <= end:
        equivalents = equivalent_review_keys(key)
        personal_start = fiscal_quarter(year, 1)[0] if authority.reconciled and quarter == 4 else start
        available_tracks = [track for track in eligible_tracks if eligible_period(personal_start, end)
                            and all((track, None, alias) not in existing for alias in equivalents)]
        staffed = staffed_project_ids(db, actor.id, start, today) if projects else set()
        eligible_projects = [p.id for p in projects if p.id in staffed and p.start_date and p.start_date <= today
                             and (p.end_date is None or p.end_date >= max(start, p.start_date))
                             and p.reviewer_id in reviewer_ids
                             and (not authority.reconciled or authority.covers(
                                 max(personal_start, p.start_date), min(end, p.end_date or end)))
                             and all(("project", p.id, alias) not in existing for alias in equivalents)]
        quarterly_assignments = [
            {"id": a.id, "name": a.name} for a in rows(
                db, QUARTER_ASSIGNMENTS, actor=actor.id, start=start, end=today, reviewer_roles=ASSIGNMENT_REVIEWER_ROLES)
            if ("employee", a.project_id, f"{key}-assignment-{a.id}") not in existing
            and (not authority.reconciled or authority.covers(max(start, a.start_date), min(end, a.end_date)))
        ]
        if available_tracks or eligible_projects or quarterly_assignments:
            periods.insert(0, {"key": key, "calendar": "fiscal", "year": year, "quarter": quarter,
                               "individual": bool(available_tracks), "individual_tracks": available_tracks,
                               "project_ids": eligible_projects, "closes_on": end,
                               "submission_deadline": fiscal_schedule(year, quarter)["self_evaluation"][1]})
    return {
        "today": today, "tracks": [*individual_tracks, "project"] if manager_account(actor) else individual_tracks,
        "projects": [{"id": p.id, "name": p.name, "post_project": p.status == "COMPLETED"
                     and p.start_date is not None and p.end_date is not None and p.start_date <= p.end_date <= today
                     and p.reviewer_id in reviewer_ids
                     and (not authority.reconciled or authority.covers(p.start_date, p.end_date))
                     and f"project-{p.id}" in open_keys and ("project", p.id, "post-project") not in existing}
                     for p in projects],
        "assignments": [{"id": row.id, "name": row.name}
                        for row in rows(db, ASSIGNMENTS, actor=actor.id, today=today)
                        if f"project-{row.project_id}" in open_keys and
                        reviewer_roles.get(row.created_by) in ASSIGNMENT_REVIEWER_ROLES and
                        (not authority.reconciled or authority.covers(row.start_date, row.end_date)) and
                        ("employee", row.project_id, f"assignment-{row.id}") not in existing],
        "periods": periods, "quarterly_assignments": quarterly_assignments,
        "employment_warning": ("No employment record is linked to your account." if employment is None else
                               "Your employment record is missing a hire date." if not authority.reconciled and employment.hire_date is None else
                               "No active reviewer is linked to your individual reviews." if not eligible_tracks else None),
        "admin": performance_admin(actor),
    }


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


def resolve_context(db, actor, payload, *, reconciled=False):
    today = today_in_manila()
    track = payload.track
    if track != "employee" and not manager_account(actor):
        fail(403, "This evaluation track is unavailable to your account.")
    if payload.post_project:
        if payload.year or payload.quarter or track == "manager":
            fail(422, "Post-project reviews use the recorded project period.")
    elif not payload.year or not payload.quarter:
        fail(422, "Select a review year and quarter.")
    if payload.post_project and payload.calendar != "legacy":
        fail(422, "Post-project reviews use the recorded project period.")
    fiscal = not payload.post_project and payload.calendar == "fiscal"
    if fiscal:
        year, quarter = payload.year, payload.quarter
        start, end = fiscal_quarter(year, quarter)
        if not start <= today <= end:
            fail(409, "The fiscal evaluation cycle is closed or has not started.")
        key = f"FY{year}-Q{quarter}"
    elif not payload.post_project:
        start, end = period(payload.year, payload.quarter)
        key = f"{payload.year}-Q{payload.quarter}"
        if cycle_start(payload.year, payload.quarter) > today:
            fail(422, "This review period has not opened.")
        if fiscal_governs_legacy_period(payload.year, payload.quarter, today):
            fail(409, "Use the active fiscal cycle for this review period.")
        require_open_cycle(db, key)
    if track == "project":
        if payload.project_id is None or payload.assignment_id is not None:
            fail(422, "Select an owned project.")
        project = select_one(db, PROJECTS + " AND p.id=:project", actor=actor.id, project=payload.project_id)
        if not project:
            fail(404, "Project not found.")
        if payload.post_project:
            if (project.status != "COMPLETED" or not project.start_date or not project.end_date
                    or not project.start_date <= project.end_date <= today):
                fail(422, "A completed project with recorded dates is required.")
            require_open_cycle(db, f"project-{project.id}")
            start, end, key = project.start_date, project.end_date, "post-project"
        else:
            if not project.start_date:
                fail(422, "A recorded project start date is required.")
            start, end = max(start, project.start_date), min(end, project.end_date or end)
        if end < start or start > today:
            fail(422, "The project does not overlap this review period.")
        if fiscal:
            if project.id not in staffed_project_ids(db, actor.id, start, min(end, today)):
                fail(422, "An overlapping recorded assignment is required for a fiscal project review.")
            if payload.quarter == 4:
                start = max(fiscal_quarter(payload.year, 1)[0], project.start_date)
        return project.reviewer_id, "area_head", project.id, project.name, None, key, start, end
    if payload.post_project:
        if not payload.assignment_id or payload.project_id:
            fail(422, "Select an eligible completed assignment.")
        assignment = select_one(db, ASSIGNMENTS + " AND x.id=:assignment", actor=actor.id,
                                today=today, assignment=payload.assignment_id)
        if not assignment:
            fail(404, "Eligible assignment not found.")
        require_open_cycle(db, f"project-{assignment.project_id}")
        return (assignment.created_by, "project_manager", assignment.project_id, assignment.name,
                assignment.id, f"assignment-{assignment.id}", assignment.start_date, assignment.end_date)
    if fiscal and track == "employee" and payload.assignment_id and not payload.project_id:
        assignment = select_one(db, QUARTER_ASSIGNMENTS + " AND x.id=:assignment", actor=actor.id,
                                start=start, end=min(end, today), assignment=payload.assignment_id,
                                reviewer_roles=ASSIGNMENT_REVIEWER_ROLES)
        if not assignment:
            fail(404, "Eligible assignment not found.")
        return (assignment.created_by, "project_manager", assignment.project_id, assignment.name,
                assignment.id, f"{key}-assignment-{assignment.id}", max(start, assignment.start_date),
                min(end, assignment.end_date))
    if payload.project_id or payload.assignment_id:
        fail(422, "Quarterly individual evaluations are separate from projects.")
    employment = employment_record(db, actor.id, reconciled=reconciled)
    if not employment:
        fail(422, "No employment record is linked to your account. Contact your administrator.")
    if not reconciled and employment.hire_date is None:
        fail(422, "Your employment record is missing a hire date. Contact your administrator.")
    if not reconciled and not overlaps(employment, start, end):
        fail(422, "Recorded employment must overlap this review period.")
    if fiscal and payload.quarter == 4:
        start = fiscal_quarter(payload.year, 1)[0]
    reviewer_id, authority = individual_authority(employment, track)
    return reviewer_id, authority, None, None, None, key, start, end


@router.post("", status_code=201, dependencies=[Depends(require_cycle_schema)])
def create(payload: Start, db: Session = Depends(get_db), actor: Employee = Depends(evaluation_participant)):
    require_authority_schema(db)
    select_one(db, "SELECT id FROM employees WHERE id=:id FOR UPDATE", id=actor.id)
    employment_authority = EmploymentAuthority(db, actor.id)
    assigned, authority, project_id, project_name, assignment_id, key, start, end = resolve_context(
        db, actor, payload, reconciled=employment_authority.reconciled)
    if employment_authority.reconciled and not employment_authority.covers(start, end):
        fail(422, "The review period must fall within verified employment.")
    reviewer_id = reviewer(db, assigned, actor.id, authority)
    keys = equivalent_review_keys(key)
    if len(keys) > 1:
        identity = project_id if payload.track == "project" else actor.id
        lock_key = f"ppr-period:{payload.track}:{identity}:{keys[0]}"
        rows(db, "SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))", key=lock_key)
        if select_one(db, """
            SELECT 1 FROM ppr_evaluations WHERE track=:track AND supersedes_id IS NULL AND status<>'DISCARDED'
              AND (CASE WHEN track='project' THEN project_id ELSE subject_id END)=:identity
              AND period_key=ANY(CAST(:keys AS text[]))
        """, track=payload.track, identity=identity, keys=keys):
            fail(409, "An evaluation already exists for the equivalent review period.")
    result = select_one(db, """
        INSERT INTO ppr_evaluations(track,subject_id,subject_name,reviewer_id,reviewer_authority,
            project_id,project_name,assignment_id,period_key,period_start,period_end,template_version)
        SELECT :track,:actor,:name,:reviewer,:authority,:project,:project_name,:assignment,:key,:start,:end,max(version)
        FROM ppr_templates WHERE track=:track
        ON CONFLICT DO NOTHING RETURNING id
    """, track=payload.track, actor=actor.id, name=actor.full_name, reviewer=reviewer_id, authority=authority,
        project=project_id, project_name=project_name, assignment=assignment_id, key=key, start=start, end=end)
    if not result:
        fail(409, "An evaluation already exists for this period.")
    audit(db, result.id, actor.id, "created", None, "DRAFT",
          {"reviewer_id": reviewer_id, "authority": authority})
    db.commit()
    return {"id": result.id}


def require_state(record, *states):
    if record.status not in states:
        fail(409, "This action is unavailable at the current review stage.")


def require_note(payload):
    if not payload.note:
        fail(422, "Written comments are required for this action.")
    return payload.note


def assess(db, record, payload):
    assessment = payload.assessment
    if not assessment:
        fail(422, "Enter an assessment.")
    keys = {criterion["key"] for criterion in record.criteria}
    if not set(assessment.criteria) <= keys:
        fail(422, "The assessment contains unknown criteria.")
    if payload.action == "submit":
        if (set(assessment.criteria) != keys or not assessment.comments or
                any("rating" not in item.model_fields_set or not item.evidence for item in assessment.criteria.values())):
            fail(422, "Record each rating or N/A justification, supporting evidence, and overall comments.")
        score(record.criteria, {key: item.rating for key, item in assessment.criteria.items()})
        end = annual_end(record)
        if end and today_in_manila() <= end and not early_exception(db, record.id):
            fail(409, "Submit after the annual review period ends or request an administrator exception.")
        if not end and not fiscal_dates(record) and "-Q" in record.period_key and record.period_end >= today_in_manila():
            fail(409, "Submit after the assessment period has ended.")
    return assessment.model_dump(mode="json", exclude_unset=True)


def review_terms(record, review):
    if review is None:
        fail(422, "Enter reviewer ratings and comments.")
    original = {key: item["rating"] for key, item in record.self_assessment["criteria"].items()}
    if set(review.ratings) != set(original) or not set(review.reasons) <= set(original):
        fail(422, "Reviewer ratings must match the template criteria.")
    changed = {key for key, rating in review.ratings.items() if original[key] != rating}
    if not changed <= review.reasons.keys():
        fail(422, "Every adjustment requires a written justification.")
    score(record.criteria, review.ratings)
    return ("ADJUSTMENT_PENDING_RESPONSE" if changed else "FINAL_REVIEW"), review.model_dump(mode="json")


def amend(db, record, actor, payload):
    require_state(record, LOCKED)
    note = require_note(payload)
    result = select_one(db, """
        INSERT INTO ppr_evaluations(track,subject_id,subject_name,reviewer_id,reviewer_authority,project_id,project_name,
            assignment_id,period_key,period_start,period_end,template_version,supersedes_id,self_assessment)
        SELECT track,subject_id,subject_name,reviewer_id,reviewer_authority,project_id,project_name,assignment_id,
               period_key,period_start,period_end,template_version,id,self_assessment FROM ppr_evaluations WHERE id=:id
        ON CONFLICT DO NOTHING RETURNING id
    """, id=record.id)
    if not result:
        fail(409, "This evaluation already has an amendment.")
    audit(db, result.id, actor.id, "amendment_created", None, "DRAFT", {"reason": note, "original": record.id})
    db.commit()
    return {"id": result.id}


def reassignment_authority(db, record, reviewer_id):
    if record.track == "employee" and record.assignment_id is None:
        return "designated_reviewer"
    if record.track == "manager":
        assignment = select_one(db, """
            SELECT reviewer_id FROM ppr_individual_reviewers WHERE subject_id=:id FOR SHARE
        """, id=record.subject_id)
        authority = "line_manager"
    elif record.track == "project":
        assignment = select_one(db, """
            SELECT reviewer_id FROM ppr_project_reviewers WHERE project_id=:id FOR SHARE
        """, id=record.project_id)
        authority = "area_head"
    else:
        assignment = select_one(db, """
            SELECT created_by AS reviewer_id FROM projects WHERE id=:id AND source='manager' FOR SHARE
        """, id=record.project_id)
        authority = "project_manager"
    if not assignment or assignment.reviewer_id != reviewer_id:
        fail(422, "Choose the current authorized reviewer for this evaluation track.")
    return authority


def discard_draft(db, evaluation_id, actor_id, version):
    record = select_one(db, """
        SELECT id,status,version,supersedes_id FROM ppr_evaluations
        WHERE id=:id AND subject_id=:subject FOR UPDATE
    """, id=evaluation_id, subject=actor_id)
    if not record:
        fail(404, "Evaluation not found.")
    if record.version != version:
        fail(409, "This evaluation changed. Reload before continuing.")
    require_state(record, "DRAFT")
    if record.supersedes_id is not None or select_one(db, """
        SELECT 1 FROM ppr_audit_events WHERE evaluation_id=:id AND action='submit' LIMIT 1
    """, id=record.id):
        fail(409, "Only original drafts that have never been submitted can be discarded.")
    if not select_one(db, "SELECT 1 WHERE to_regclass('public.ppr_active_initial_review') IS NOT NULL"):
        fail(503, "Discarding drafts requires database migration 016.")
    rows(db, "UPDATE ppr_evaluations SET status='DISCARDED', version=version+1 WHERE id=:id", id=record.id)
    audit(db, record.id, actor_id, "discard", "DRAFT", "DISCARDED", {})
    db.commit()
    return {"id": record.id}


@router.post("/{evaluation_id:int}/actions")
def transition(evaluation_id: int, payload: Action, db: Session = Depends(get_db),
               actor: Employee = Depends(evaluation_participant)):
    action = payload.action
    if action == "discard":
        return discard_draft(db, evaluation_id, actor.id, payload.version)
    if action == "reassign":
        require_admin(actor)
        if payload.reviewer_id == actor.id:
            fail(403, "Administrators cannot assign themselves as reviewer.")
    record = get_record(db, evaluation_id, actor, lock=True, administer=action == "reassign")
    if action == "reassign":
        require_independent_reviewer_change(db, actor.id, record.subject_id, record.project_id, record.reviewer_id)
    if record.version != payload.version:
        fail(409, "This evaluation changed. Reload before continuing.")
    if action in {"save", "submit", "respond"}:
        if actor.id != record.subject_id:
            fail(403, "Only the assessment author can perform this action.")
    elif action != "reassign" and (actor.id != record.reviewer_id or actor.id == record.subject_id or not reviewer_account(actor)
                                   or (record.track == "employee" and record.assignment_id is not None and not manager_account(actor))):
        fail(403, "Only the designated reviewer can perform this action.")
    today = today_in_manila()
    schedule = effective_fiscal_dates(db, record)
    late = schedule is not None and late_submission(db, record.id)
    if not fiscal_action_allowed(schedule, action, today, late):
        fail(409, "This action is outside the fiscal evaluation window.")
    if action == "amend":
        return amend(db, record, actor, payload)
    if record.status == LOCKED:
        fail(409, "Finalized evaluations are locked. Start an amendment to correct one.")
    status = record.status
    updates = {}
    event = {}
    if action in {"save", "submit"}:
        require_state(record, "DRAFT")
        updates["self_assessment"] = assess(db, record, payload)
        if action == "submit":
            reviewer(db, record.reviewer_id, record.subject_id, record.reviewer_authority)
            status = "SUBMITTED"
            if schedule:
                original_deadline = fiscal_dates(record)["self_evaluation"][1]
                event = {"late": today > original_deadline, "original_deadline": original_deadline.isoformat()}
                if event["late"] and record.discussion:
                    updates["discussion"] = None
                    if record.discussion["kind"] == "exception":
                        event["previous_waiver_reason"] = record.discussion["notes"]
    elif action == "begin_review":
        require_state(record, "SUBMITTED")
        status = "UNDER_REVIEW"
    elif action == "return":
        require_state(record, "SUBMITTED", "UNDER_REVIEW")
        status, event = "DRAFT", {"reason": require_note(payload)}
    elif action == "review":
        require_state(record, "UNDER_REVIEW", "FINAL_REVIEW")
        status, updates["review"] = review_terms(record, payload.review)
        updates["response"] = None
    elif action == "respond":
        if late and record.track != "manager":
            require_state(record, "ADJUSTMENT_PENDING_RESPONSE", "FINAL_REVIEW")
            if record.response:
                fail(409, "Counterremarks have already been recorded for this assessment.")
            if not discussion_satisfied(record):
                fail(409, "Record a completed discussion or waiver before counterremarks.")
        else:
            require_state(record, "ADJUSTMENT_PENDING_RESPONSE")
        status, updates["response"] = "FINAL_REVIEW", require_note(payload)
    elif action == "discussion":
        require_state(record, "UNDER_REVIEW", "ADJUSTMENT_PENDING_RESPONSE", "FINAL_REVIEW")
        discussion = payload.discussion
        allowed = {"employee": {"in_person", "external_video", "exception"}, "manager": set(),
                   "project": {"consultation"}}[record.track]
        if record.track == "project" and late:
            allowed.add("exception")
        if not discussion or discussion.kind not in allowed:
            fail(422, "Select a permitted discussion type for this evaluation.")
        if discussion.kind != "exception" and not discussion.scheduled_at and not discussion.completed:
            fail(422, "Schedule the discussion or mark it completed.")
        if record.discussion and record.discussion["kind"] == "exception":
            event["previous_waiver_reason"] = record.discussion["notes"]
        updates["discussion"] = discussion.model_dump(mode="json")
        if late and record.response:
            updates["response"] = None
    elif action == "finalize":
        require_state(record, "FINAL_REVIEW")
        end = annual_end(record)
        if end and today_in_manila() <= end and not early_exception(db, record.id):
            fail(409, "Finalization must wait until the annual review period ends or an administrator approves an exception.")
        if (record.track == "employee" or (record.track == "project" and schedule)) and not discussion_satisfied(record):
            fail(409, "Record a completed one-on-one or a justified exception.")
        if late and record.track != "manager" and not record.response:
            fail(409, "The author must record counterremarks or acknowledge the review before final approval.")
        status, updates["final_decision"] = LOCKED, require_note(payload)
        updates["final_score"] = float(score(record.criteria, record.review["ratings"]))
    elif action == "reassign":
        require_authority_schema(db)
        reassigned = reviewer(db, payload.reviewer_id, record.subject_id)
        if reassigned == record.reviewer_id:
            fail(422, "Choose a different reviewer.")
        authority = reassignment_authority(db, record, reassigned)
        if authority == "project_manager":
            reviewer(db, reassigned, record.subject_id, authority)
        event = {"reason": require_note(payload), "previous_reviewer": record.reviewer_id,
                 "previous_authority": record.reviewer_authority}
        if record.discussion and record.discussion["kind"] == "exception":
            event["previous_waiver_reason"] = record.discussion["notes"]
        updates.update(reviewer_id=reassigned, reviewer_authority=authority, review=None, response=None, discussion=None)
        status = "DRAFT" if record.status == "DRAFT" else "SUBMITTED"

    setters = ["status=:status", "version=version+1"]
    params = {"id": record.id, "status": status}
    for field, value in updates.items():
        if field in {"self_assessment", "review", "discussion"}:
            setters.append(f"{field}=CAST(:{field} AS jsonb)")
            params[field] = dumps(value) if value is not None else None
        else:
            setters.append(f"{field}=:{field}")
            params[field] = value
    if status == LOCKED:
        setters.append("finalized_at=clock_timestamp()")
    rows(db, f"UPDATE ppr_evaluations SET {', '.join(setters)} WHERE id=:id", **params)
    if action != "save":
        audit(db, record.id, actor.id, action, record.status, status, {**event, **updates})
    db.commit()
    return {"id": record.id}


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


class FiscalDeadlineException(Input):
    phase: Literal["self_evaluation", "discussion", "counterremarks"]
    until: date
    reason: Note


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
