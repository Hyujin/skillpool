"""Confidential performance evaluations and their review transitions."""

from calendar import monthrange
from datetime import date, datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
from json import dumps
from re import fullmatch
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, HttpUrl, model_validator
from sqlalchemy.orm import Session

from app.modules.auth.router import get_current_employee, get_db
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


class Action(Input):
    version: int = Field(gt=0)
    action: Literal["save", "submit", "begin_review", "return", "review", "respond", "discussion",
                    "finalize", "amend", "reassign"]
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


def require_cycle_schema(db: Session = Depends(get_db), _: Employee = Depends(get_current_employee)):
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


def employment_record(db, actor):
    return select_one(db, """
        SELECT h.hire_date,h.separation_date,h.reporting_manager_id,d.reviewer_id AS designated_reviewer_id
        FROM employee_employment h LEFT JOIN ppr_individual_reviewers d ON d.subject_id=h.employee_id
        WHERE h.employee_id=:actor
    """, actor=actor)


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
    if record.period_key.endswith("-Q4"):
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
    if actor.role.lower() != "admin":
        fail(403, "Performance administration requires an administrator.")


def manager_account(actor):
    return actor.role.lower() in ("manager", "admin")


def reviewer(db, employee_id, subject_id):
    if employee_id == subject_id:
        fail(422, "The reviewer must be different from the assessment author.")
    result = select_one(db, """
        SELECT id FROM employees WHERE id=:id AND is_active AND lower(role) IN ('manager','admin')
    """, id=employee_id)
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
    admin_access = administer and actor.role.lower() == "admin"
    row = select_one(db, EVALUATION + """
        AND (:admin OR e.subject_id=:actor OR (:manager AND e.reviewer_id=:actor AND e.status<>'DRAFT'))
    """ + (" FOR UPDATE OF e" if lock else ""),
        id=evaluation_id, actor=actor.id, admin=admin_access, manager=manager_account(actor))
    if row is None:
        fail(404, "Evaluation not found.")
    return row


def audit(db, record_id, actor_id, action, before, after, details):
    rows(db, """
        INSERT INTO ppr_audit_events(evaluation_id,actor_id,action,from_status,to_status,details)
        VALUES(:id,:actor,:action,:before,:after,CAST(:details AS jsonb))
    """, id=record_id, actor=actor_id, action=action, before=before, after=after, details=dumps(details))


@router.get("/options", dependencies=[Depends(require_cycle_schema)])
def options(db: Session = Depends(get_db), actor: Employee = Depends(get_current_employee)):
    today = today_in_manila()
    employee_account = actor.role.lower() == "employee"
    projects = rows(db, PROJECTS, actor=actor.id).all() if manager_account(actor) else []
    employment = employment_record(db, actor.id)
    reviewer_ids = {row.id for row in rows(db, """
        SELECT id FROM employees WHERE is_active AND lower(role) IN ('manager','admin') AND id<>:actor
    """, actor=actor.id)}
    individual_track = "employee" if employee_account else "manager"
    individual_reviewer = employment is not None and individual_authority(employment, individual_track)[0] in reviewer_ids
    existing = {(row.track, row.project_id, row.period_key) for row in rows(db, """
        SELECT track,project_id,period_key FROM ppr_evaluations WHERE subject_id=:actor
        OR (track='project' AND project_id IN (SELECT id FROM projects WHERE created_by=:actor AND source='manager'))
    """, actor=actor.id)}
    open_keys = {row.cycle_key for row in rows(db, "SELECT cycle_key FROM ppr_review_cycles WHERE is_open")}
    periods = []
    for key in sorted(open_keys, reverse=True):
        if "-Q" not in key:
            continue
        year, quarter = int(key[:4]), int(key[-1])
        if cycle_start(year, quarter) > today:
            continue
        start, end = period(year, quarter)
        eligible = individual_reviewer and overlaps(employment, start, end) and (individual_track, None, key) not in existing
        eligible_projects = [p.id for p in projects if p.start_date and p.start_date <= min(end, today)
                             and (p.end_date is None or p.end_date >= max(start, p.start_date))
                             and p.reviewer_id in reviewer_ids
                             and ("project", p.id, key) not in existing]
        if eligible or eligible_projects:
            periods.append({"key": key, "year": year, "quarter": quarter,
                            "individual": eligible, "project_ids": eligible_projects})
    return {
        "today": today, "tracks": ["manager", "project"] if manager_account(actor) else ["employee"] if employee_account else [],
        "projects": [{"id": p.id, "name": p.name, "post_project": p.status == "COMPLETED"
                     and p.start_date is not None and p.end_date is not None and p.start_date <= p.end_date <= today
                     and p.reviewer_id in reviewer_ids
                     and f"project-{p.id}" in open_keys and ("project", p.id, "post-project") not in existing}
                     for p in projects],
        "assignments": [{"id": row.id, "name": row.name}
                        for row in rows(db, ASSIGNMENTS, actor=actor.id, today=today)
                        if f"project-{row.project_id}" in open_keys and
                        row.created_by in reviewer_ids and
                        ("employee", row.project_id, f"assignment-{row.id}") not in existing] if employee_account else [],
        "periods": periods,
        "employment_warning": ("No employment record is linked to your account." if employment is None else
                               "Your employment record is missing a hire date." if employment.hire_date is None else
                               "No active reviewer is linked to your individual reviews." if not individual_reviewer else None),
        "admin": actor.role.lower() == "admin",
    }


@router.get("")
def list_evaluations(db: Session = Depends(get_db), actor: Employee = Depends(get_current_employee)):
    return [dict(row) for row in rows(db, """
        SELECT id,track,subject_name,project_name,period_key,period_start,period_end,status,final_score,supersedes_id,
               subject_id=:actor AS mine
        FROM ppr_evaluations WHERE subject_id=:actor OR (:manager AND reviewer_id=:actor AND status<>'DRAFT')
        ORDER BY id DESC
    """, actor=actor.id, manager=manager_account(actor))]


@router.get("/{evaluation_id:int}")
def detail(evaluation_id: int, db: Session = Depends(get_db), actor: Employee = Depends(get_current_employee)):
    record = get_record(db, evaluation_id, actor)
    end = annual_end(record)
    return {**dict(record), "mine": record.subject_id == actor.id, "can_review": record.reviewer_id == actor.id,
            "annual_wait_until": end if end and record.status != LOCKED and today_in_manila() <= end
            and not early_exception(db, record.id) else None,
            "audit": [dict(row) for row in rows(db, """
                SELECT actor_id,action,from_status,to_status,occurred_at,details
                FROM ppr_audit_events WHERE evaluation_id=:id ORDER BY id
            """, id=evaluation_id)]}


def resolve_context(db, actor, payload):
    today = today_in_manila()
    track = payload.track
    if (track == "employee" and actor.role.lower() != "employee") or (track != "employee" and not manager_account(actor)):
        fail(403, "This evaluation track is unavailable to your account.")
    if payload.post_project:
        if payload.year or payload.quarter or track == "manager":
            fail(422, "Post-project reviews use the recorded project period.")
    elif not payload.year or not payload.quarter:
        fail(422, "Select a review year and quarter.")
    if not payload.post_project:
        start, end = period(payload.year, payload.quarter)
        key = f"{payload.year}-Q{payload.quarter}"
        if cycle_start(payload.year, payload.quarter) > today:
            fail(422, "This review period has not opened.")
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
    if payload.project_id or payload.assignment_id:
        fail(422, "Quarterly individual evaluations are separate from projects.")
    employment = employment_record(db, actor.id)
    if not employment:
        fail(422, "No employment record is linked to your account. Contact your administrator.")
    if employment.hire_date is None:
        fail(422, "Your employment record is missing a hire date. Contact your administrator.")
    if not overlaps(employment, start, end):
        fail(422, "Recorded employment must overlap this review period.")
    reviewer_id, authority = individual_authority(employment, track)
    return reviewer_id, authority, None, None, None, key, start, end


@router.post("", status_code=201, dependencies=[Depends(require_cycle_schema)])
def create(payload: Start, db: Session = Depends(get_db), actor: Employee = Depends(get_current_employee)):
    require_authority_schema(db)
    assigned, authority, project_id, project_name, assignment_id, key, start, end = resolve_context(db, actor, payload)
    reviewer_id = reviewer(db, assigned, actor.id)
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
        if not end and "-Q" in record.period_key and record.period_end >= today_in_manila():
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


@router.post("/{evaluation_id:int}/actions")
def transition(evaluation_id: int, payload: Action, db: Session = Depends(get_db),
               actor: Employee = Depends(get_current_employee)):
    action = payload.action
    if action == "reassign":
        require_admin(actor)
    record = get_record(db, evaluation_id, actor, lock=True, administer=action == "reassign")
    if record.version != payload.version:
        fail(409, "This evaluation changed. Reload before continuing.")
    if action in {"save", "submit", "respond"}:
        if actor.id != record.subject_id:
            fail(403, "Only the assessment author can perform this action.")
    elif action != "reassign" and (actor.id != record.reviewer_id or not manager_account(actor)):
        fail(403, "Only the designated reviewer can perform this action.")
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
            reviewer(db, record.reviewer_id, record.subject_id)
            status = "SUBMITTED"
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
        require_state(record, "ADJUSTMENT_PENDING_RESPONSE")
        status, updates["response"] = "FINAL_REVIEW", require_note(payload)
    elif action == "discussion":
        require_state(record, "UNDER_REVIEW", "ADJUSTMENT_PENDING_RESPONSE", "FINAL_REVIEW")
        discussion = payload.discussion
        allowed = {"employee": {"in_person", "external_video", "exception"}, "manager": set(),
                   "project": {"consultation"}}[record.track]
        if not discussion or discussion.kind not in allowed:
            fail(422, "Select a permitted discussion type for this evaluation.")
        if discussion.kind != "exception" and not discussion.scheduled_at and not discussion.completed:
            fail(422, "Schedule the discussion or mark it completed.")
        if record.discussion and record.discussion["kind"] == "exception":
            event["previous_waiver_reason"] = record.discussion["notes"]
        updates["discussion"] = discussion.model_dump(mode="json")
    elif action == "finalize":
        require_state(record, "FINAL_REVIEW")
        end = annual_end(record)
        if end and today_in_manila() <= end and not early_exception(db, record.id):
            fail(409, "Finalization must wait until the annual review period ends or an administrator approves an exception.")
        if record.track == "employee" and not (record.discussion and
                (record.discussion["kind"] == "exception" or record.discussion["completed"])):
            fail(409, "Record a completed one-on-one or a justified exception.")
        status, updates["final_decision"] = LOCKED, require_note(payload)
        updates["final_score"] = float(score(record.criteria, record.review["ratings"]))
    elif action == "reassign":
        require_authority_schema(db)
        reassigned = reviewer(db, payload.reviewer_id, record.subject_id)
        if reassigned == record.reviewer_id:
            fail(422, "Choose a different reviewer.")
        authority = reassignment_authority(db, record, reassigned)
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
def list_cycles(db: Session = Depends(get_db), actor: Employee = Depends(get_current_employee)):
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
                 actor: Employee = Depends(get_current_employee)):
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


@router.post("/administration/evaluations/{evaluation_id}/early-annual-approval", status_code=204)
def approve_early_annual(evaluation_id: Identifier, payload: EarlyReviewException, db: Session = Depends(get_db),
                         actor: Employee = Depends(get_current_employee)):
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


@router.put("/administration/projects/{project_id}/reviewer", status_code=204)
def designate(project_id: Identifier, payload: Designation, db: Session = Depends(get_db),
              actor: Employee = Depends(get_current_employee)):
    require_admin(actor)
    project = select_one(db, "SELECT created_by FROM projects WHERE id=:id AND source='manager'", id=project_id)
    if not project:
        fail(404, "Project not found.")
    assigned = reviewer(db, payload.reviewer_id, project.created_by)
    rows(db, """
        INSERT INTO ppr_project_reviewers(project_id,reviewer_id,designated_by) VALUES(:id,:reviewer,:actor)
        ON CONFLICT(project_id) DO UPDATE SET reviewer_id=excluded.reviewer_id,
          designated_by=excluded.designated_by,designated_at=clock_timestamp()
    """, id=project_id, reviewer=assigned, actor=actor.id)
    db.commit()


@router.put("/administration/individuals/{subject_id}/reviewer", status_code=204)
def designate_individual(subject_id: Identifier, payload: Designation, db: Session = Depends(get_db),
                         actor: Employee = Depends(get_current_employee)):
    require_admin(actor)
    if not select_one(db, "SELECT id FROM employees WHERE id=:id AND is_active", id=subject_id):
        fail(404, "Assessment author not found.")
    assigned = reviewer(db, payload.reviewer_id, subject_id)
    rows(db, """
        INSERT INTO ppr_individual_reviewers(subject_id,reviewer_id,designated_by) VALUES(:id,:reviewer,:actor)
        ON CONFLICT(subject_id) DO UPDATE SET reviewer_id=excluded.reviewer_id,
          designated_by=excluded.designated_by,designated_at=clock_timestamp()
    """, id=subject_id, reviewer=assigned, actor=actor.id)
    db.commit()


@router.post("/administration/templates/{track}", status_code=201)
def publish_template(track: Track, payload: Template, db: Session = Depends(get_db),
                     actor: Employee = Depends(get_current_employee)):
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
def current_template(track: Track, db: Session = Depends(get_db), actor: Employee = Depends(get_current_employee)):
    require_admin(actor)
    return dict(select_one(db, """
        SELECT version,criteria FROM ppr_templates WHERE track=:track ORDER BY version DESC LIMIT 1
    """, track=track))


@router.get("/administration/evaluations/{evaluation_id}/metadata")
def reassignment_metadata(evaluation_id: int, db: Session = Depends(get_db),
                          actor: Employee = Depends(get_current_employee)):
    require_admin(actor)
    record = select_one(db, """
        SELECT version,status FROM ppr_evaluations WHERE id=:id AND status<>'FINALIZED_LOCKED'
    """, id=evaluation_id)
    if not record:
        fail(404, "Open evaluation not found.")
    return dict(record)


@router.post("/administration/evaluations/{evaluation_id}/correct-reviewer-authority")
def correct_reviewer_authority(evaluation_id: Identifier, payload: AuthorityCorrection,
                               db: Session = Depends(get_db), actor: Employee = Depends(get_current_employee)):
    require_admin(actor)
    require_authority_schema(db)
    record = get_record(db, evaluation_id, actor, lock=True, administer=True)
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
        WHERE h.employee_id=:subject AND r.id=:reviewer AND r.is_active AND lower(r.role) IN ('manager','admin')
        AND h.updated_at<=:created_at
        AND NOT EXISTS (SELECT FROM ppr_individual_reviewers WHERE subject_id=h.employee_id)
        FOR SHARE OF h,r
    """, subject=record.subject_id, reviewer=record.reviewer_id, created_at=record.created_at)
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
