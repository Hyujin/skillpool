"""Department-scoped HR lifecycle, independent of account and staffing policy."""

from datetime import date, datetime
import hmac
import json
import re
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, BeforeValidator, Field
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.core.authorization import Permission
from app.core.security import SECRET_KEY
from app.modules.auth.router import require_permission
from app.modules.hr import scope as hr_scope
from app.modules.hr import classifications, employee_numbers, official_identity
from app.modules.hr.classifications import Classification
from app.modules.employment_authority import (
    EmploymentAuthority, has_historical_corrections, offboarding_available, reconciliation_available,
    lock_reporting_graph, reporting_available, access_available,
    reporting_corrections_available,
)
from app.modules.hr.personnel import Db, Input, Positive, PrivateRoute, lock_actor, lock_scope, mappings, personnel_scope
from app.modules.hr.scope import SCOPED
from app.shared.models import Employee

router = APIRouter(prefix="/hr/personnel/{record_id}/employment", tags=["HR employment"], route_class=PrivateRoute)
Read = Annotated[Employee, Depends(require_permission(Permission.HR_PERSONNEL_READ))]
Write = Annotated[Employee, Depends(require_permission(Permission.HR_PERSONNEL_WRITE))]
Category = Literal["resignation", "end_of_contract", "redundancy", "termination", "retirement", "other"]


def iso_date(value):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        raise ValueError("Use a calendar date in YYYY-MM-DD format.")
    return value


BusinessDate = Annotated[date, Field(strict=False), BeforeValidator(iso_date)]


class VersionedDate(Input):
    version: Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]
    effective_on: BusinessDate


class PlacementChange(VersionedDate):
    department_id: Positive
    unit_id: Positive | None = None
    job_title_id: Positive


class Commencement(PlacementChange):
    classification: Classification


class Separation(VersionedDate):
    category: Category
    justification: Annotated[str, Field(min_length=1, max_length=500, pattern=r"^[^\x00-\x1f\x7f]+$")]


class ResignationNotice(VersionedDate):
    received_on: BusinessDate
    justification: Annotated[str, Field(min_length=1, max_length=500, pattern=r"^[^\x00-\x1f\x7f]+$")]


class SeparationCorrection(VersionedDate):
    reason: Annotated[str, Field(min_length=1, max_length=500, pattern=r"^[^\x00-\x1f\x7f]+$")]


class PlacementCorrection(PlacementChange):
    reason: Annotated[str, Field(min_length=1, max_length=500, pattern=r"^[^\x00-\x1f\x7f]+$")]


class CommencementCorrection(PlacementCorrection):
    placement_effective_on: BusinessDate
    placement_confirmed: Literal[True]


class CategoryCorrection(Input):
    version: Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]
    category: Category
    reason: Annotated[str, Field(min_length=1, max_length=500, pattern=r"^[^\x00-\x1f\x7f]+$")]


class ClassificationCorrection(Input):
    version: Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]
    classification: Classification
    reason: Annotated[str, Field(min_length=1, max_length=500, pattern=r"^[^\x00-\x1f\x7f]+$")]


class Reconciliation(Input):
    version: Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]


class ClassificationProposal(ClassificationCorrection):
    effective_on: BusinessDate


class ClassificationDecision(Reconciliation):
    approved: bool


class Episode(BaseModel):
    classification_periods: list[classifications.Period] | None = Field(default=None, exclude_if=lambda v: v is None)
    notice_received_on: date | None = Field(default=None, exclude_if=lambda v: v is None)
    initial_placement_missing: bool | None = Field(default=None, exclude_if=lambda value: value is None)
    id: int
    starts_on: date | None
    ends_before: date | None
    classification: Classification | None


class Placement(BaseModel):
    id: int
    episode_id: int
    effective_on: date
    ends_before: date | None
    department_id: int
    department_name: str
    unit_id: int | None
    unit_name: str | None
    job_title_id: int
    job_title: str


class Summary(BaseModel):
    can_manage: bool = True
    reporting_corrections_available: Literal[True] | None = Field(default=None, exclude_if=lambda v: v is None)
    classification_periods: list[classifications.Period] | None = Field(default=None, exclude_if=lambda v: v is None)
    pending_classification: classifications.Pending | None = Field(default=None, exclude_if=lambda v: v is None)
    employee_number: str | None = Field(default=None, exclude_if=lambda value: value is None)
    as_of: date
    version: str
    status: Literal["pre_employment", "scheduled", "active", "separation_scheduled", "separated"]
    identity_verification_status: official_identity.VerificationStatus
    reporting_available: Literal[True] | None = Field(default=None, exclude_if=lambda value: value is None)
    employment_access_available: Literal[True] | None = Field(default=None, exclude_if=lambda value: value is None)
    episode: Episode | None
    placement: Placement | None
    account_followup: bool
    staffing_followup: bool
    employment_authority: Literal["hr", "legacy"] | None = None
    can_reconcile: bool = False
    resignation_notice_available: bool = False
    notice_received_on: date | None = None
    offboarding_pending: int | None = None
    offboarding_complete: int | None = None
    offboarding_open_assignments: int | None = None
    legacy_employment_conflict: bool = False
    date_corrections_available: bool = False
    historical_corrections_available: bool = False
    classification_corrections_available: Literal[True] | None = Field(default=None, exclude_if=lambda value: value is None)


class Receipt(BaseModel):
    episode_id: int
    version: str


class Event(BaseModel):
    id: int
    episode_id: int
    actor_id: int | None
    operation: Literal["commenced", "moved", "separated", "rehired"]
    effective_on: date
    recorded_at: datetime
    separation_category: Category | None
    justification: str | None


class DateCorrection(BaseModel):
    id: int
    episode_id: int
    actor_id: int
    previous_ends_before: date
    corrected_ends_before: date
    reason: str
    recorded_at: datetime


class HistoricalCorrection(BaseModel):
    id: int
    episode_id: int
    actor_id: int
    kind: str
    original: dict
    corrected: dict
    reason: str
    recorded_at: datetime


class HistoryPage(BaseModel):
    records: list[Episode | Placement | Event | DateCorrection | HistoricalCorrection]
    next_cursor: int | None


def conflict(message):
    raise HTTPException(409, message)


def ready(db):
    if not hr_scope.has_lifecycle(db):
        raise HTTPException(503, "Employment lifecycle requires migration 019. Contact your administrator.")


def corrections_available(db):
    return db.scalar(text("SELECT to_regclass('hr_employment_date_corrections') IS NOT NULL"))


def historical_corrections_available(db):
    return has_historical_corrections(db)


def classification_corrections_available(db):
    return db.scalar(text("""
        SELECT EXISTS (
            SELECT 1 FROM pg_constraint
            WHERE conrelid=to_regclass('public.hr_historical_corrections')
              AND conname='hr_historical_corrections_kind_with_classification'
        )
    """))


CORRECTION_SCOPE = hr_scope.AUDITED_DEPARTMENTS_VISIBLE


def scoped_person(db, record_id, actor, *, mutation=False):
    ready(db)
    if mutation:
        lock_actor(db, actor.id, Permission.HR_PERSONNEL_WRITE)
    person = personnel_scope(db, actor.id, record_id, lock=mutation)
    if mutation:
        lock_scope(db, actor.id, person.department_id, Permission.HR_PERSONNEL_WRITE)
        if person.employee_id == actor.id:
            raise HTTPException(403, "You cannot change your own employment record.")
    return person


def etag(person, actor_id, version):
    # Bind the write token to this actor and record without publishing the
    # number of employment events recorded while the person was out of scope.
    return hmac.digest(SECRET_KEY.encode(), f"hr-employment:{person}:{actor_id}:{version}".encode(), "sha256").hex()


def version(db, person):
    return db.scalar(text("SELECT employment_version FROM hr_personnel WHERE id=:id"), {"id": person.id})


def latest_episode(db, person):
    return mappings(db, """
        SELECT id,starts_on,ends_before,classification FROM hr_employment_episodes
        WHERE personnel_id=:id ORDER BY starts_on DESC LIMIT 1
    """, id=person.id).one_or_none()


def reconcilable_episode(db, person, actor_id):
    if person.employee_id is None or not reconciliation_available(db):
        return None
    archival = CORRECTION_SCOPE if historical_corrections_available(db) else "true"
    return db.scalar(text(f"""
        SELECT e.id FROM hr_employment_episodes e
        WHERE e.personnel_id=:id AND e.classification IS NOT NULL
          AND NOT EXISTS (SELECT 1 FROM hr_employment_episodes newer
                          WHERE newer.personnel_id=e.personnel_id AND newer.starts_on>e.starts_on)
          AND EXISTS (SELECT 1 FROM hr_employment_placements p
                      WHERE p.episode_id=e.id AND p.effective_on=e.starts_on)
          AND ({hr_scope.VISIBLE_EPISODE}) AND ({archival})
    """), {"id": person.id, "actor": actor_id})


def identity_prerequisite(db, person):
    status = official_identity.verification_status(db, person.id)
    # Current-placement HR can see commencement eligibility. Detailed identity
    # status remains restricted to actors who also have intake department scope.
    if person.intake_reference is None and status != "verified":
        return "unverified"
    return status


PLACEMENTS = f"""
    SELECT p.*, CASE
        WHEN next.id IS NOT NULL AND next.department_id IN ({SCOPED}) THEN next.effective_on
        WHEN next.id IS NULL THEN e.ends_before END AS ends_before
    FROM hr_employment_placements p JOIN hr_employment_episodes e ON e.id=p.episode_id
    LEFT JOIN LATERAL (
        SELECT id,department_id,effective_on FROM hr_employment_placements
        WHERE episode_id=p.episode_id AND effective_on>p.effective_on
        ORDER BY effective_on LIMIT 1
    ) next ON true
    WHERE e.personnel_id=:person AND p.department_id IN ({SCOPED})
"""


@router.get("", response_model=Summary)
def employment(record_id: Positive, db: Db, actor: Read):
    person = scoped_person(db, record_id, actor)
    current_date = hr_scope.today(db)
    episode = mappings(db, f"""
        SELECT episode.id,
            CASE WHEN first.department_id IN ({SCOPED}) OR
                (first.id IS NULL AND p.department_id IN ({SCOPED})) THEN episode.starts_on END AS starts_on,
            CASE WHEN last.department_id IN ({SCOPED}) OR
                (last.id IS NULL AND p.department_id IN ({SCOPED})) THEN episode.ends_before END AS ends_before,
            CASE WHEN first.department_id IN ({SCOPED}) OR
                (first.id IS NULL AND p.department_id IN ({SCOPED})) THEN episode.classification END AS classification
        FROM hr_personnel p {hr_scope.EPISODE}
        LEFT JOIN LATERAL (SELECT id,department_id FROM hr_employment_placements
            WHERE episode_id=episode.id ORDER BY effective_on LIMIT 1) first ON true
        LEFT JOIN LATERAL (SELECT id,department_id FROM hr_employment_placements
            WHERE episode_id=episode.id ORDER BY effective_on DESC LIMIT 1) last ON true
        WHERE p.id=:id AND episode.id IS NOT NULL
    """, id=person.id, actor=actor.id, day=current_date).one_or_none()
    status = person.employment_status
    if status == "separation_scheduled" and episode and episode.ends_before is None:
        status = "active"
    placement = None
    if episode:
        placement = mappings(db, f"""
            SELECT * FROM ({PLACEMENTS}) placement
            WHERE episode_id=:episode AND effective_on<=greatest(:day,coalesce(:start,:day))
            ORDER BY effective_on DESC LIMIT 1
        """, person=person.id, actor=actor.id, episode=episode.id, day=current_date,
            start=episode.starts_on).one_or_none()
    separation = status in {"separation_scheduled", "separated"}
    followup_date = episode.ends_before if separation else None
    if placement and not separation:
        followup_date = db.scalar(text("""
            SELECT max(effective_on) FROM hr_employment_events
            WHERE episode_id=:episode AND operation='moved' AND placement_id=:placement
        """), {"episode": episode.id, "placement": placement.id})
    staffing = bool(person.employee_id and followup_date and db.scalar(text("""
        SELECT EXISTS(SELECT 1 FROM employee_projects WHERE employee_id=:employee
          AND assignment_status IN ('ACTIVE','UNKNOWN') AND (end_date IS NULL OR end_date>=:ends))
    """), {"employee": person.employee_id, "ends": followup_date}))
    authority = EmploymentAuthority(db, person.employee_id) if person.employee_id is not None else None
    legacy_conflict = bool(authority and authority.reconciled and db.scalar(text("""
        SELECT CASE WHEN employment_status='ACTIVE' THEN NOT :employed
                    WHEN employment_status='SEPARATED' THEN :employed ELSE false END
        FROM employee_employment WHERE employee_id=:employee
    """), {"employed": authority.covers(current_date, current_date), "employee": person.employee_id}))
    notices_available = offboarding_available(db)
    historical = historical_corrections_available(db)
    archival = CORRECTION_SCOPE if historical else "true"
    offboarding = mappings(db, f"""
        SELECT n.received_on,
            count(task.id) FILTER (WHERE last.status IS DISTINCT FROM 'complete') AS pending,
            count(task.id) FILTER (WHERE last.status='complete') AS complete,
            count(task.id) FILTER (WHERE x.assignment_status IN ('ACTIVE','UNKNOWN')) AS open_assignments
        FROM hr_employment_events event
        LEFT JOIN hr_resignation_notices n ON n.separation_event_id=event.id
        JOIN hr_employment_episodes e ON e.id=event.episode_id
        LEFT JOIN hr_project_offboarding_tasks task ON task.separation_event_id=event.id
        LEFT JOIN employee_projects x ON x.id=task.assignment_id
        LEFT JOIN LATERAL (SELECT status FROM hr_project_offboarding_events
           WHERE separation_event_id=event.id AND assignment_id=task.assignment_id ORDER BY id DESC LIMIT 1) last ON true
        WHERE event.episode_id=:episode AND event.operation='separated'
          AND ({hr_scope.episode_visibility(True)}) AND ({archival})
        GROUP BY n.received_on
    """, episode=episode.id, actor=actor.id, intake=person.intake_department_id
    ).one_or_none() if notices_available and episode and episode.ends_before else None
    number = employee_numbers.issued_number(db, person.id) if person.intake_reference is not None else None
    periods = pending = None
    if episode and episode.starts_on and classifications.available(db):
        visible = db.scalar(text(f"""
            SELECT EXISTS (SELECT FROM hr_employment_episodes e WHERE e.id=:episode
                AND ({hr_scope.episode_visibility(True)}) AND ({CORRECTION_SCOPE}))
        """), {"episode": episode.id, "actor": actor.id, "intake": person.intake_department_id})
        if visible:
            periods = classifications.periods(db, person.id, episode.id)
            if person.employee_id != actor.id:
                pending = classifications.pending(db, episode.id, actor.id, current_date)
        current = db.scalar(text("""
            SELECT classification FROM hr_classification_periods
            WHERE episode_id=:episode AND starts_on<=:day ORDER BY starts_on DESC LIMIT 1
        """), {"episode": episode.id, "day": current_date})
        if current:
            episode = {**episode, "classification": current}
    return Summary(can_manage=person.employee_id != actor.id,
                   as_of=current_date, version=etag(person.id, actor.id, version(db, person)), employee_number=number,
                   classification_periods=periods, pending_classification=pending,
                   identity_verification_status=identity_prerequisite(db, person),
                   reporting_available=True if reporting_available(db) else None,
                   reporting_corrections_available=True if reporting_corrections_available(db) else None,
                   employment_access_available=True if access_available(db) else None,
                   status=status, episode=episode, placement=placement,
                   account_followup=bool(separation and person.employee_id), staffing_followup=staffing,
                   employment_authority=("hr" if authority.reconciled else "legacy") if authority else None,
                   legacy_employment_conflict=legacy_conflict,
                   date_corrections_available=corrections_available(db),
                   historical_corrections_available=historical,
                   classification_corrections_available=True if classification_corrections_available(db) else None,
                   resignation_notice_available=notices_available,
                   notice_received_on=offboarding.received_on if offboarding else None,
                   offboarding_pending=offboarding.pending if offboarding else None,
                   offboarding_complete=offboarding.complete if offboarding else None,
                   offboarding_open_assignments=offboarding.open_assignments if offboarding else None,
                   can_reconcile=bool(authority and not authority.reconciled and person.employee_id != actor.id
                                      and reconcilable_episode(db, person, actor.id)))


@router.get("/history", response_model=HistoryPage)
def history(record_id: Positive, db: Db, actor: Read,
            kind: Literal["episodes", "placements", "events", "corrections", "historical_corrections"] = "episodes",
            before: Positive | None = None, limit: Annotated[int, Query(ge=1, le=50)] = 20,
            timeline: bool = False):
    person = scoped_person(db, record_id, actor)
    if kind == "corrections" and not corrections_available(db):
        return {"records": [], "next_cursor": None}
    expanded = historical_corrections_available(db)
    if kind == "historical_corrections" and not expanded:
        return {"records": [], "next_cursor": None}
    audited_scope = CORRECTION_SCOPE if expanded else "true"
    queries = {
        "episodes": f"""SELECT id,starts_on,ends_before,classification,
                      CASE WHEN NOT EXISTS (SELECT FROM hr_employment_placements p
                          WHERE p.episode_id=e.id AND p.effective_on=e.starts_on)
                          THEN true END AS initial_placement_missing FROM hr_employment_episodes e
                      WHERE personnel_id=:person AND ({hr_scope.episode_visibility(True)}) AND ({audited_scope})""",
        "placements": PLACEMENTS,
        "corrections": f"""SELECT correction.id,correction.episode_id,correction.actor_id,
                         correction.previous_ends_before,correction.corrected_ends_before,correction.reason,
                         correction.recorded_at
                         FROM hr_employment_date_corrections correction
                         JOIN hr_employment_episodes e ON e.id=correction.episode_id
                         WHERE correction.personnel_id=:person AND ({hr_scope.episode_visibility(True)}) AND ({audited_scope})""",
        "historical_corrections": f"""SELECT c.id,c.episode_id,c.actor_id,c.kind,c.original,c.corrected,c.reason,c.recorded_at
                             FROM hr_historical_corrections c JOIN hr_employment_episodes e ON e.id=c.episode_id
                             WHERE c.personnel_id=:person AND ({hr_scope.episode_visibility(True)}) AND ({audited_scope})""",
        "events": f"""SELECT event.id,event.episode_id,
                     CASE WHEN {hr_scope.episode_visibility(True)} THEN event.actor_id END AS actor_id,
                     event.operation,event.effective_on,event.recorded_at,event.separation_category,
                     CASE WHEN {hr_scope.episode_visibility(True)} THEN event.justification END AS justification
                     FROM hr_employment_events event
                     JOIN hr_employment_episodes e ON e.id=event.episode_id
                     LEFT JOIN hr_employment_placements old ON old.id=event.previous_placement_id
                     LEFT JOIN hr_employment_placements new ON new.id=event.placement_id
                     WHERE event.personnel_id=:person
                       AND ({audited_scope})
                       AND (old.id IS NULL OR old.department_id IN ({SCOPED}))
                       AND (new.id IS NULL OR new.department_id IN ({SCOPED}))
                       AND (coalesce(old.id,new.id) IS NOT NULL OR :intake IN ({SCOPED}))""",
    }
    rows = mappings(db, f"""
        SELECT * FROM ({queries[kind]}) entries WHERE (CAST(:before AS integer) IS NULL OR id<:before)
        ORDER BY id DESC LIMIT :limit
    """, person=person.id, actor=actor.id, intake=person.intake_department_id,
        before=before, limit=limit+1).all()
    records = [dict(row) for row in rows[:limit]]
    if timeline and kind == "episodes" and records and expanded:
        # Enrich only the page already filtered by placement and correction scope.
        visible = {item["id"]: item for item in records}
        if classifications.available(db):
            for period in mappings(db, """
                SELECT episode_id,starts_on,ends_before,classification FROM hr_classification_periods
                WHERE episode_id=ANY(:ids) ORDER BY starts_on
            """, ids=list(visible)):
                visible[period.episode_id].setdefault("classification_periods", []).append(period)
        if offboarding_available(db):
            for notice in mappings(db, """
                SELECT e.episode_id,n.received_on FROM hr_resignation_notices n
                JOIN hr_employment_events e ON e.id=n.separation_event_id WHERE e.episode_id=ANY(:ids)
            """, ids=list(visible)):
                visible[notice.episode_id]["notice_received_on"] = notice.received_on
    return {"records": records,
            "next_cursor": rows[limit-1].id if len(rows)>limit else None}


def prepare(db, record_id, actor, expected):
    # All employment mutations acquire the hierarchy lock before personnel rows.
    lock_reporting_graph(db)
    person = scoped_person(db, record_id, actor, mutation=True)
    if person.employee_id is not None:
        db.execute(text("SELECT id FROM employees WHERE id=:id FOR UPDATE"), {"id": person.employee_id})
    if not hmac.compare_digest(etag(person.id, actor.id, version(db, person)), expected):
        conflict("Personnel record changed. Reload before trying again.")
    return person, latest_episode(db, person), hr_scope.today(db)


@router.post("/reconcile", status_code=201, response_model=Receipt)
def reconcile(record_id: Positive, payload: Reconciliation, db: Db, actor: Write):
    if not reconciliation_available(db):
        raise HTTPException(503, "Employment reconciliation requires migration 021.")
    person, _, _ = prepare(db, record_id, actor, payload.version)
    if person.employee_id is None:
        conflict("Verify and link the employee account before confirming employment authority.")
    if EmploymentAuthority(db, person.employee_id).reconciled:
        conflict("HR employment authority has already been confirmed.")
    episode = reconcilable_episode(db, person, actor.id)
    if episode is None:
        conflict("A verified, fully visible employment episode is required.")
    if historical_corrections_available(db):
        lock_historical_episode(db, record_id, episode, actor, payload.version)
    departments = db.execute(text("""
        SELECT DISTINCT department_id FROM hr_employment_placements
        WHERE episode_id=:episode ORDER BY department_id
    """), {"episode": episode}).scalars().all()
    for department in departments:
        lock_scope(db, actor.id, department, Permission.HR_PERSONNEL_WRITE)
    prior = version(db, person)
    db.execute(text("""
        INSERT INTO hr_employment_reconciliations(personnel_id, episode_id, actor_id, employment_version)
        VALUES (:person, :episode, :actor, :version)
    """), {"person": person.id, "episode": episode, "actor": actor.id, "version": prior})
    db.execute(text("UPDATE hr_personnel SET employment_version=employment_version+1 WHERE id=:id"), {"id": person.id})
    db.commit()
    return Receipt(episode_id=episode, version=etag(person.id, actor.id, prior+1))


def placement_snapshot(db, actor, payload):
    lock_scope(db, actor.id, payload.department_id, Permission.HR_PERSONNEL_WRITE)
    department_name = db.scalar(text("SELECT name FROM departments WHERE id=:id"), {"id": payload.department_id})
    unit_name = None
    if payload.unit_id is not None:
        unit_name = db.scalar(text("""
            SELECT name FROM hr_org_units WHERE id=:id AND department_id=:department AND is_active FOR SHARE
        """), {"id": payload.unit_id, "department": payload.department_id})
        if not unit_name:
            raise HTTPException(422, "Select an active unit from the destination department.")
    job_title = db.scalar(text("SELECT title FROM job_titles WHERE id=:id AND is_active FOR SHARE"),
                          {"id": payload.job_title_id})
    if not job_title:
        raise HTTPException(422, "Select an active job title.")
    return {"department_name": department_name, "unit_name": unit_name, "job_title": job_title,
            **payload.model_dump(mode="json", include={"effective_on","department_id","unit_id","job_title_id"})}


def add_placement(db, actor, episode_id, payload):
    snapshot = placement_snapshot(db, actor, payload)
    return db.scalar(text("""
        INSERT INTO hr_employment_placements(episode_id,effective_on,department_id,unit_id,job_title_id,
          department_name,unit_name,job_title)
        VALUES (:episode,CAST(:effective_on AS date),:department_id,:unit_id,:job_title_id,:department_name,:unit_name,:job_title)
        RETURNING id
    """), {"episode": episode_id, **snapshot})


def save(db, person, actor, episode, operation, effective, *, previous=None, placement=None, separation=None,
         received_on=None):
    prior_version = version(db, person)
    event = db.scalar(text("""
        INSERT INTO hr_employment_events(personnel_id,episode_id,actor_id,operation,effective_on,
          previous_placement_id,placement_id,separation_category,justification,previous_version)
        VALUES (:person,:episode,:actor,:operation,:effective,:previous,:placement,:category,:justification,:version)
        RETURNING id
    """), dict(person=person.id, episode=episode, actor=actor.id, operation=operation, effective=effective,
               previous=previous, placement=placement, category=separation.category if separation else None,
               justification=separation.justification if separation else None, version=prior_version))
    if received_on is not None:
        db.execute(text("""
            INSERT INTO hr_resignation_notices(separation_event_id,received_on) VALUES (:event,:received)
        """), {"event": event, "received": received_on})
    if separation and person.employee_id and offboarding_available(db):
        db.execute(text("""
            INSERT INTO hr_project_offboarding_tasks(separation_event_id,assignment_id)
            SELECT :event,id FROM employee_projects WHERE employee_id=:employee
              AND assignment_status IN ('ACTIVE','UNKNOWN')
              AND (end_date IS NULL OR end_date>=(SELECT starts_on FROM hr_employment_episodes WHERE id=:episode))
        """), {"event": event, "employee": person.employee_id, "episode": episode})
    db.execute(text("UPDATE hr_personnel SET employment_version=employment_version+1 WHERE id=:id"), {"id": person.id})
    db.commit()
    return Receipt(episode_id=episode, version=etag(person.id, actor.id, prior_version+1))


def start(db, record_id, actor, payload, *, rehire=False):
    person, current, day = prepare(db, record_id, actor, payload.version)
    if rehire:
        if not current or current.ends_before is None or current.ends_before>day or payload.effective_on<current.ends_before:
            conflict("Rehire requires a separated episode and a nonoverlapping start date.")
    elif current:
        conflict("Employment already exists. Use rehire after separation.")
    lock_scope(db, actor.id, payload.department_id, Permission.HR_PERSONNEL_WRITE)
    # prepare() holds the personnel row lock also used by identity revisions
    # and verification writes, so the prerequisite stays current until commit.
    identity_status = identity_prerequisite(db, person)
    if identity_status != "verified":
        raise HTTPException(409, detail={
            "code": "official_identity_verification_required",
            "message": "Verify the current official legal identity before commencing employment or rehiring.",
            "identity_verification_status": identity_status,
        })
    issue_number = not rehire and employee_numbers.available(db)
    if not rehire and not issue_number and official_identity.available(db):
        raise HTTPException(503, "Employee-number issuance requires migration 027. Contact your administrator.")
    episode = db.scalar(text("""
        INSERT INTO hr_employment_episodes(personnel_id,starts_on,classification)
        VALUES (:person,:start,:classification) RETURNING id
    """), {"person": person.id, "start": payload.effective_on, "classification": payload.classification})
    placement = add_placement(db, actor, episode, payload)
    if issue_number:
        employee_numbers.issue_number(db, person.id, episode, actor.id)
    return save(db, person, actor, episode, "rehired" if rehire else "commenced", payload.effective_on,
                placement=placement)


@router.post("/commence", status_code=201, response_model=Receipt)
def commence(record_id: Positive, payload: Commencement, db: Db, actor: Write):
    return start(db, record_id, actor, payload)


@router.post("/rehire", status_code=201, response_model=Receipt)
def rehire_employee(record_id: Positive, payload: Commencement, db: Db, actor: Write):
    return start(db, record_id, actor, payload, rehire=True)


def latest_placement(db, episode):
    return mappings(db, """
        SELECT id,department_id,unit_id,job_title_id,effective_on
        FROM hr_employment_placements WHERE episode_id=:id ORDER BY effective_on DESC LIMIT 1
    """, id=episode).one_or_none()


@router.post("/{episode_id}/move", status_code=201, response_model=Receipt)
def move(record_id: Positive, episode_id: Positive, payload: PlacementChange, db: Db, actor: Write):
    person, episode, day = prepare(db, record_id, actor, payload.version)
    if not episode or episode.id!=episode_id:
        raise HTTPException(404, "Employment episode not found.")
    if episode.starts_on>day or (episode.ends_before and payload.effective_on>=episode.ends_before):
        conflict("Placement changes require active employment and must precede separation.")
    if payload.effective_on<day:
        raise HTTPException(422, "Placement changes cannot be backdated.")
    lock_scope(db, actor.id, payload.department_id, Permission.HR_PERSONNEL_WRITE)
    previous = latest_placement(db, episode.id)
    if previous:
        lock_scope(db, actor.id, previous.department_id, Permission.HR_PERSONNEL_WRITE)
    if previous and payload.effective_on<=previous.effective_on:
        conflict("Choose an effective date after the last recorded placement.")
    if previous and (previous.department_id, previous.unit_id, previous.job_title_id)==(
        payload.department_id, payload.unit_id, payload.job_title_id
    ):
        conflict("The proposed placement is unchanged.")
    placement = add_placement(db, actor, episode.id, payload)
    return save(db, person, actor, episode.id, "moved", payload.effective_on,
                previous=previous.id if previous else None, placement=placement)


def record_separation(record_id, episode_id, payload, db, actor, *, received_on=None):
    person, episode, day = prepare(db, record_id, actor, payload.version)
    if not episode or episode.id!=episode_id:
        raise HTTPException(404, "Employment episode not found.")
    if episode.starts_on>day or episode.ends_before:
        conflict("Only an active episode without a scheduled separation can be closed.")
    if payload.effective_on<day or payload.effective_on<=episode.starts_on:
        raise HTTPException(422, "Separation must be today or later and after the employment start.")
    if received_on is not None and not episode.starts_on <= received_on <= day:
        raise HTTPException(422, "The notice receipt date must fall between employment commencement and today.")
    previous = latest_placement(db, episode.id)
    if previous:
        lock_scope(db, actor.id, previous.department_id, Permission.HR_PERSONNEL_WRITE)
    if previous and payload.effective_on<=previous.effective_on:
        conflict("Separation must follow the latest placement. Review scheduled moves.")
    if classifications.available(db) and db.scalar(text("""
        SELECT EXISTS (SELECT FROM hr_classification_periods WHERE episode_id=:episode AND starts_on>=:end)
    """), {"episode": episode.id, "end": payload.effective_on}):
        conflict("Separation must follow approved classification changes.")
    if access_available(db):
        dependencies = reporting_dependencies(db,person,actor,payload.effective_on)
        if dependencies["blocked"]:
            raise HTTPException(409, detail={"code":"REPORTING_DEPENDENCIES",
                "message":"Resolve reporting relationships before this separation.", **dependencies})
    try:
        with db.begin_nested():
            db.execute(text("UPDATE hr_employment_episodes SET ends_before=:day WHERE id=:episode"),
                       {"day": payload.effective_on, "episode": episode.id})
    except IntegrityError as error:
        if getattr(error.orig, "sqlstate", None) != "23514":
            raise
        conflict("Separation conflicts with reporting history. Review affected reporting assignments first.")
    return save(db, person, actor, episode.id, "separated", payload.effective_on,
                previous=previous.id if previous else None, separation=payload, received_on=received_on)


def reporting_dependencies(db, person, actor, effective_on):
    rows = mappings(db, f"""
        SELECT r.id AS assignment_id,r.episode_id,r.personnel_id,e.full_name AS employee_name,
               r.effective_on,upper(r.valid_during) AS ends_before,
               (r.subject_department_id IN ({SCOPED}) AND r.manager_department_id IN ({SCOPED})
                 AND {hr_scope.department(True)} IN ({SCOPED})) AS visible
        FROM hr_reporting_intervals r
        JOIN hr_personnel p ON p.id=r.personnel_id JOIN employees e ON e.id=p.employee_id
        {hr_scope.scope_joins(True)}
        WHERE r.reporting_manager_id=:manager AND NOT isempty(r.valid_during)
          AND (upper_inf(r.valid_during) OR upper(r.valid_during)>:effective)
        ORDER BY r.effective_on,r.id
    """, actor=actor.id, manager=person.employee_id, effective=effective_on, day=hr_scope.today(db)).all()
    return {"blocked":bool(rows),"restricted_dependencies":any(not row.visible for row in rows),
            "dependencies":[{key:value.isoformat() if isinstance(value,date) else value
                             for key,value in row.items() if key!="visible"} for row in rows if row.visible]}


@router.get("/{episode_id}/separation-dependencies")
def separation_dependencies(record_id: Positive, episode_id: Positive, db: Db, actor: Read,
                            effective_on: date):
    ready(db)
    person = scoped_person(db,record_id,actor)
    episode = latest_episode(db,person)
    if not episode or episode.id!=episode_id:
        raise HTTPException(404,"Employment episode not found.")
    if not access_available(db):
        raise HTTPException(503,"Separation dependency review requires migration 031.")
    return reporting_dependencies(db,person,actor,effective_on)


@router.post("/{episode_id}/separate", status_code=201, response_model=Receipt)
def separate(record_id: Positive, episode_id: Positive, payload: Separation, db: Db, actor: Write):
    return record_separation(record_id, episode_id, payload, db, actor)


@router.post("/{episode_id}/resignation-notice", status_code=201, response_model=Receipt)
def resignation_notice(record_id: Positive, episode_id: Positive, payload: ResignationNotice, db: Db, actor: Write):
    if not db.scalar(text("SELECT to_regclass('hr_resignation_notices') IS NOT NULL")):
        raise HTTPException(503, "Resignation notices require migration 022.")
    separation = Separation.model_construct(version=payload.version, effective_on=payload.effective_on,
                                            category="resignation", justification=payload.justification)
    return record_separation(record_id, episode_id, separation, db, actor, received_on=payload.received_on)


@router.post("/{episode_id}/separation-date-correction", status_code=201, response_model=Receipt)
def correct_separation_date(record_id: Positive, episode_id: Positive, payload: SeparationCorrection, db: Db, actor: Write):
    if not corrections_available(db):
        raise HTTPException(503, "Historical date corrections require migration 023.")
    if historical_corrections_available(db):
        person, _ = lock_historical_episode(db, record_id, episode_id, actor, payload.version)
    else:
        person, _, _ = prepare(db, record_id, actor, payload.version)
    target = mappings(db, f"""
        SELECT e.id,e.starts_on,e.ends_before,
               (SELECT max(effective_on) FROM hr_employment_placements WHERE episode_id=e.id) AS last_placement
        FROM hr_employment_episodes e
        WHERE id=:episode AND personnel_id=:person AND ({hr_scope.episode_visibility(True)})
        FOR UPDATE OF e
    """, episode=episode_id, person=person.id, actor=actor.id, intake=person.intake_department_id).one_or_none()
    if target is None:
        raise HTTPException(404, "Employment episode not found.")
    if target.ends_before is None or target.ends_before == payload.effective_on:
        conflict("Select an already closed episode and a different separation date.")
    departments = db.execute(text("""
        SELECT DISTINCT department_id FROM hr_employment_placements WHERE episode_id=:episode ORDER BY department_id
    """), {"episode": episode_id}).scalars().all()
    for department in departments or [person.intake_department_id]:
        lock_scope(db, actor.id, department, Permission.HR_PERSONNEL_WRITE)
    if payload.effective_on <= max(target.starts_on, target.last_placement or target.starts_on):
        raise HTTPException(422, "The corrected separation date must follow commencement and all recorded placements.")
    if offboarding_available(db) and db.scalar(text("""
        SELECT 1 FROM hr_resignation_notices n JOIN hr_employment_events e ON e.id=n.separation_event_id
        WHERE e.episode_id=:episode AND n.received_on>:effective
    """), {"episode": episode_id, "effective": payload.effective_on}):
        raise HTTPException(422, "The corrected separation date precedes recorded notice receipt.")
    prior = version(db, person)
    try:
        with db.begin_nested():
            db.execute(text("""
                INSERT INTO hr_employment_date_corrections(personnel_id,episode_id,actor_id,
                    previous_ends_before,corrected_ends_before,employment_version,reason)
                VALUES (:person,:episode,:actor,:previous,:effective,:version,:reason)
            """), {"person": person.id, "episode": episode_id, "actor": actor.id, "previous": target.ends_before,
                   "effective": payload.effective_on, "version": prior, "reason": payload.reason})
            db.execute(text("UPDATE hr_employment_episodes SET ends_before=:end WHERE id=:id"),
                       {"id": episode_id, "end": payload.effective_on})
            db.execute(text("UPDATE hr_personnel SET employment_version=employment_version+1 WHERE id=:id"),
                       {"id": person.id})
    except IntegrityError as error:
        if getattr(error.orig, "sqlstate", None) == "23514":
            conflict("The corrected date conflicts with recorded reporting history.")
        if getattr(error.orig, "sqlstate", None) != "23P01":
            raise
        conflict("The corrected date would overlap another employment episode.")
    db.commit()
    return Receipt(episode_id=episode_id, version=etag(person.id, actor.id, prior+1))


def lock_historical_episode(db, record_id, episode_id, actor, expected):
    if not historical_corrections_available(db):
        raise HTTPException(503, "Historical corrections require migration 024.")
    person, _, _ = prepare(db, record_id, actor, expected)
    episode = mappings(db, f"""
        SELECT e.* FROM hr_employment_episodes e WHERE e.id=:episode AND e.personnel_id=:person
          AND ({hr_scope.episode_visibility(True)}) AND ({CORRECTION_SCOPE})
        FOR UPDATE OF e
    """, episode=episode_id, person=person.id, actor=actor.id, intake=person.intake_department_id).one_or_none()
    if episode is None:
        raise HTTPException(404, "Employment episode not found.")
    departments = db.execute(text("""
        SELECT department_id FROM hr_employment_placements WHERE episode_id=:episode
        UNION
        SELECT department_id
        FROM hr_historical_corrections c
        CROSS JOIN LATERAL (VALUES
            ((c.original->'placement'->>'department_id')::integer),
            ((c.corrected->'placement'->>'department_id')::integer),
            ((c.original->>'intake_department_id')::integer)) past(department_id)
        WHERE c.episode_id=:episode AND department_id IS NOT NULL
        ORDER BY 1
    """), {"episode": episode_id}).scalars().all()
    for department in departments or [person.intake_department_id]:
        lock_scope(db, actor.id, department, Permission.HR_PERSONNEL_WRITE)
    return person, episode


def write_correction(db, person, episode, actor_id, kind, original, corrected, reason, *, apply=None):
    if original == corrected:
        conflict("The proposed correction is unchanged.")
    prior = version(db, person)
    try:
        with db.begin_nested():
            db.execute(text("""
                INSERT INTO hr_historical_corrections(personnel_id,episode_id,actor_id,kind,original,corrected,
                    reason,employment_version)
                VALUES (:person,:episode,:actor,:kind,CAST(:original AS jsonb),CAST(:corrected AS jsonb),:reason,:version)
            """), {"person": person.id, "episode": episode.id, "actor": actor_id, "kind": kind,
                   "original": json.dumps(original, default=date.isoformat),
                   "corrected": json.dumps(corrected, default=date.isoformat), "reason": reason, "version": prior})
            if apply is not None:
                apply()
            db.execute(text("SET CONSTRAINTS hr_corrected_placement_chronology IMMEDIATE"))
            db.execute(text("SET CONSTRAINTS hr_corrected_placement_chronology DEFERRED"))
            db.execute(text("UPDATE hr_personnel SET employment_version=employment_version+1 WHERE id=:id"),
                       {"id": person.id})
    except IntegrityError as error:
        if getattr(error.orig, "sqlstate", None) not in {"23P01", "23505", "23514"}:
            raise
        conflict("The correction conflicts with recorded employment or placement chronology.")
    db.commit()
    return Receipt(episode_id=episode.id, version=etag(person.id, actor_id, prior+1))


def placement_correction(db, person, episode, actor, payload, *, placement_id=None):
    placements = mappings(db, """
        SELECT * FROM hr_employment_placements WHERE episode_id=:id ORDER BY effective_on
    """, id=episode.id).all()
    commencement = placement_id is None
    has_initial = bool(placements and placements[0].effective_on == episode.starts_on)
    initial_missing = commencement and not has_initial
    if not commencement and not has_initial:
        conflict("Verify the initial placement through a commencement correction first.")
    if initial_missing:
        lock_scope(db, actor.id, person.intake_department_id, Permission.HR_PERSONNEL_WRITE)
    index = 0 if commencement else next((i for i, row in enumerate(placements) if row.id == placement_id), None)
    if index is None:
        raise HTTPException(404, "Placement not found.")
    old = None if initial_missing else placements[index]
    day = payload.effective_on
    if commencement:
        if payload.placement_effective_on != day or day == episode.starts_on:
            raise HTTPException(422, "Confirm the initial placement on the corrected commencement date.")
        if offboarding_available(db) and db.scalar(text("""
            SELECT 1 FROM hr_resignation_notices n JOIN hr_employment_events f ON f.id=n.separation_event_id
            WHERE f.episode_id=:episode AND n.received_on<:start
        """), {"episode": episode.id, "start": day}):
            raise HTTPException(422, "Commencement cannot follow the recorded resignation notice.")
    elif (index == 0 and day != episode.starts_on) or (index > 0 and day <= placements[index-1].effective_on):
        raise HTTPException(422, "Keep the initial placement at commencement and transfers in chronological order.")
    following = 0 if initial_missing else index+1
    if ((following < len(placements) and day >= placements[following].effective_on)
            or (episode.ends_before is not None and day >= episode.ends_before)):
        raise HTTPException(422, "The corrected date must precede the next transfer or separation.")
    changes = placement_snapshot(db, actor, payload)
    original_placement = {**old, "effective_on": old.effective_on.isoformat()} if old is not None else None
    corrected_placement = {**(original_placement or {"episode_id": episode.id}), **changes}
    original = {"placement": original_placement}
    corrected = {"placement": corrected_placement}
    if commencement:
        original["episode"] = dict(episode)
        corrected["episode"] = {**episode, "starts_on": day}
    if initial_missing:
        original["intake_department_id"] = person.intake_department_id

    def apply():
        if commencement:
            db.execute(text("UPDATE hr_employment_episodes SET starts_on=:day WHERE id=:id"),
                       {"day": day, "id": episode.id})
        if initial_missing:
            db.execute(text("""
                INSERT INTO hr_employment_placements(episode_id,effective_on,department_id,unit_id,job_title_id,
                    department_name,unit_name,job_title)
                VALUES (:episode_id,CAST(:effective_on AS date),:department_id,:unit_id,:job_title_id,
                    :department_name,:unit_name,:job_title)
            """), corrected_placement)
            return
        db.execute(text("""
            UPDATE hr_employment_placements SET effective_on=CAST(:effective_on AS date),
              department_id=:department_id,unit_id=:unit_id,job_title_id=:job_title_id,
              department_name=:department_name,unit_name=:unit_name,job_title=:job_title WHERE id=:id
        """), corrected_placement)

    return write_correction(db, person, episode, actor.id, "commencement" if commencement else "placement",
                            original, corrected, payload.reason, apply=apply)


@router.post("/{episode_id}/initial-placement-correction", status_code=201, response_model=Receipt)
def repair_initial_placement(record_id: Positive, episode_id: Positive, payload: PlacementCorrection,
                             db: Db, actor: Write):
    person, episode = lock_historical_episode(db, record_id, episode_id, actor, payload.version)
    if payload.effective_on != episode.starts_on or not payload.reason.strip():
        raise HTTPException(422, "Use the recorded commencement date and document the placement evidence.")
    lock_scope(db, actor.id, person.intake_department_id, Permission.HR_PERSONNEL_WRITE)
    if db.scalar(text("""
        SELECT EXISTS (SELECT FROM hr_employment_placements WHERE episode_id=:episode AND effective_on<=:day)
    """), {"episode": episode.id, "day": episode.starts_on}):
        conflict("An initial placement already exists. Correct the recorded placement instead.")
    placement_id = add_placement(db, actor, episode.id, payload)
    placement = db.scalar(text("SELECT to_jsonb(p) FROM hr_employment_placements p WHERE id=:id"),
                          {"id": placement_id})
    return write_correction(db, person, episode, actor.id, "placement",
                            {"placement": None, "intake_department_id": person.intake_department_id},
                            {"placement": placement}, payload.reason.strip())


@router.post("/{episode_id}/commencement-correction", status_code=201, response_model=Receipt)
def correct_commencement(record_id: Positive, episode_id: Positive, payload: CommencementCorrection, db: Db, actor: Write):
    person, episode = lock_historical_episode(db, record_id, episode_id, actor, payload.version)
    return placement_correction(db, person, episode, actor, payload)


@router.post("/{episode_id}/placements/{placement_id}/correction", status_code=201, response_model=Receipt)
def correct_placement(record_id: Positive, episode_id: Positive, placement_id: Positive,
                      payload: PlacementCorrection, db: Db, actor: Write):
    person, episode = lock_historical_episode(db, record_id, episode_id, actor, payload.version)
    return placement_correction(db, person, episode, actor, payload, placement_id=placement_id)


@router.post("/{episode_id}/separation-category-correction", status_code=201, response_model=Receipt)
def correct_category(record_id: Positive, episode_id: Positive, payload: CategoryCorrection, db: Db, actor: Write):
    person, episode = lock_historical_episode(db, record_id, episode_id, actor, payload.version)
    event = mappings(db, """
        SELECT f.id, coalesce((SELECT corrected->>'category' FROM hr_historical_corrections
                              WHERE episode_id=f.episode_id AND kind='separation_category' ORDER BY id DESC LIMIT 1),
                              f.separation_category) AS category
        FROM hr_employment_events f WHERE f.episode_id=:id AND f.operation='separated'
    """, id=episode.id).one_or_none()
    if event is None:
        conflict("A recorded separation event is required.")
    return write_correction(db, person, episode, actor.id, "separation_category", dict(event),
                            {"id": event.id, "category": payload.category}, payload.reason)


def classification_target(db, record_id, episode_id, actor, expected):
    if not classifications.available(db):
        raise HTTPException(503, "Classification changes require migration 032.")
    person, episode = lock_historical_episode(db, record_id, episode_id, actor, expected)
    day = hr_scope.today(db)
    if episode.starts_on > day or (episode.ends_before and episode.ends_before <= day):
        conflict("Select the active employment episode.")
    return person, episode, day


def save_classification(db, person, episode, actor):
    revision = db.scalar(text("""
        UPDATE hr_personnel SET employment_version=employment_version+1 WHERE id=:id RETURNING employment_version
    """), {"id": person.id})
    db.commit()
    return Receipt(episode_id=episode.id, version=etag(person.id, actor.id, revision))


@router.post("/{episode_id}/classification-requests", status_code=201, response_model=Receipt)
def propose_classification(record_id: Positive, episode_id: Positive, payload: ClassificationProposal,
                           db: Db, actor: Write):
    person, episode, day = classification_target(db, record_id, episode_id, actor, payload.version)
    last = classifications.periods(db, person.id, episode.id)[-1]
    if not last.classification:
        conflict("Correct the missing original classification first.")
    if payload.classification == last.classification:
        conflict("Select a different classification.")
    if (payload.effective_on < day or payload.effective_on <= last.starts_on
            or (episode.ends_before and payload.effective_on >= episode.ends_before)):
        raise HTTPException(422, "Choose today or later, after the latest classification and before separation.")
    if classifications.pending(db, episode.id, actor.id, day):
        conflict("An independent HR review is already pending.")
    db.execute(text("""
        INSERT INTO hr_classification_requests(personnel_id,episode_id,requested_by,employment_version,
            effective_on,previous_classification,classification,reason)
        VALUES (:person,:episode,:actor,:revision,:day,:previous,:target,:reason)
    """), {"person": person.id, "episode": episode.id, "actor": actor.id, "revision": version(db, person),
           "day": payload.effective_on, "previous": last.classification,
           "target": payload.classification, "reason": payload.reason})
    return save_classification(db, person, episode, actor)


@router.post("/{episode_id}/classification-requests/{request_id}/decision", status_code=201, response_model=Receipt)
def decide_classification(record_id: Positive, episode_id: Positive, request_id: Positive,
                          payload: ClassificationDecision, db: Db, actor: Write):
    person, episode, day = classification_target(db, record_id, episode_id, actor, payload.version)
    pending = classifications.pending(db, episode.id, actor.id, day)
    if pending is None or pending.id != request_id:
        conflict("This proposal has expired or changed. Review the current employment record.")
    if not pending.can_review:
        raise HTTPException(403, "A different scoped HR reviewer must decide this request.")
    db.execute(text("""
        INSERT INTO hr_classification_decisions(request_id,reviewed_by,approved)
        VALUES (:request,:actor,:approved)
    """), {"request": request_id, "actor": actor.id, "approved": payload.approved})
    return save_classification(db, person, episode, actor)


@router.post("/{episode_id}/classification-correction", status_code=201, response_model=Receipt)
def correct_classification(record_id: Positive, episode_id: Positive, payload: ClassificationCorrection,
                           db: Db, actor: Write):
    if not classification_corrections_available(db):
        raise HTTPException(503, "Classification corrections require migration 029.")
    person, episode = lock_historical_episode(db, record_id, episode_id, actor, payload.version)

    def apply():
        db.execute(text("UPDATE hr_employment_episodes SET classification=:classification WHERE id=:id"),
                   {"classification": payload.classification, "id": episode.id})

    return write_correction(db, person, episode, actor.id, "classification", {"episode": dict(episode)},
                            {"episode": {**episode, "classification": payload.classification}},
                            payload.reason, apply=apply)
