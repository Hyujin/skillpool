"""Department-scoped HR lifecycle, independent of account and staffing policy."""

from datetime import date, datetime
import hmac
import re
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, BeforeValidator, Field
from sqlalchemy import text

from app.core.authorization import Permission
from app.core.security import SECRET_KEY
from app.modules.auth.router import require_permission
from app.modules import hr_scope
from app.modules.hr import Db, Input, Positive, PrivateRoute, lock_actor, lock_scope, mappings, personnel_scope
from app.modules.hr_scope import SCOPED
from app.shared.models import Employee

router = APIRouter(prefix="/hr/personnel/{record_id}/employment", tags=["HR employment"], route_class=PrivateRoute)
Read = Annotated[Employee, Depends(require_permission(Permission.HR_PERSONNEL_READ))]
Write = Annotated[Employee, Depends(require_permission(Permission.HR_PERSONNEL_WRITE))]
Classification = Literal["REGULAR", "PROBATIONARY", "CONTRACTUAL", "PROJECT_BASED", "INTERN"]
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


class Episode(BaseModel):
    id: int
    starts_on: date | None
    ends_before: date | None
    classification: Classification | None


class Placement(BaseModel):
    id: int
    effective_on: date
    ends_before: date | None
    department_id: int
    department_name: str
    unit_id: int | None
    unit_name: str | None
    job_title_id: int
    job_title: str


class Summary(BaseModel):
    as_of: date
    version: str
    status: Literal["pre_employment", "scheduled", "active", "separation_scheduled", "separated"]
    episode: Episode | None
    placement: Placement | None
    account_followup: bool
    staffing_followup: bool


class Receipt(BaseModel):
    episode_id: int
    version: str


class Event(BaseModel):
    id: int
    actor_id: int | None
    operation: Literal["commenced", "moved", "separated", "rehired"]
    effective_on: date
    recorded_at: datetime
    separation_category: Category | None
    justification: str | None


class HistoryPage(BaseModel):
    records: list[Episode | Placement | Event]
    next_cursor: int | None


def conflict(message):
    raise HTTPException(409, message)


def ready(db):
    if not hr_scope.has_lifecycle(db):
        raise HTTPException(503, "Employment lifecycle requires migration 019. Contact your administrator.")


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
    return Summary(as_of=current_date, version=etag(person.id, actor.id, version(db, person)),
                   status=status, episode=episode, placement=placement,
                   account_followup=bool(separation and person.employee_id), staffing_followup=staffing)


@router.get("/history", response_model=HistoryPage)
def history(record_id: Positive, db: Db, actor: Read,
            kind: Literal["episodes", "placements", "events"] = "episodes",
            before: Positive | None = None, limit: Annotated[int, Query(ge=1, le=50)] = 20):
    person = scoped_person(db, record_id, actor)
    queries = {
        "episodes": f"""SELECT id,starts_on,ends_before,classification FROM hr_employment_episodes e
                      WHERE personnel_id=:person AND ({hr_scope.episode_visibility(True)})""",
        "placements": PLACEMENTS,
        "events": f"""SELECT event.id,
                     CASE WHEN {hr_scope.episode_visibility(True)} THEN event.actor_id END AS actor_id,
                     event.operation,event.effective_on,event.recorded_at,event.separation_category,
                     CASE WHEN {hr_scope.episode_visibility(True)} THEN event.justification END AS justification
                     FROM hr_employment_events event
                     JOIN hr_employment_episodes e ON e.id=event.episode_id
                     LEFT JOIN hr_employment_placements old ON old.id=event.previous_placement_id
                     LEFT JOIN hr_employment_placements new ON new.id=event.placement_id
                     WHERE event.personnel_id=:person
                       AND (old.id IS NULL OR old.department_id IN ({SCOPED}))
                       AND (new.id IS NULL OR new.department_id IN ({SCOPED}))
                       AND (coalesce(old.id,new.id) IS NOT NULL OR :intake IN ({SCOPED}))""",
    }
    rows = mappings(db, f"""
        SELECT * FROM ({queries[kind]}) entries WHERE (CAST(:before AS integer) IS NULL OR id<:before)
        ORDER BY id DESC LIMIT :limit
    """, person=person.id, actor=actor.id, intake=person.intake_department_id,
        before=before, limit=limit+1).all()
    return {"records": [dict(row) for row in rows[:limit]],
            "next_cursor": rows[limit-1].id if len(rows)>limit else None}


def prepare(db, record_id, actor, expected):
    person = scoped_person(db, record_id, actor, mutation=True)
    if not hmac.compare_digest(etag(person.id, actor.id, version(db, person)), expected):
        conflict("Personnel record changed. Reload before trying again.")
    return person, latest_episode(db, person), hr_scope.today(db)


def add_placement(db, actor, episode_id, payload):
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
    return db.scalar(text("""
        INSERT INTO hr_employment_placements(episode_id,effective_on,department_id,unit_id,job_title_id,
          department_name,unit_name,job_title)
        VALUES (:episode,:effective_on,:department_id,:unit_id,:job_title_id,:department_name,:unit_name,:job_title)
        RETURNING id
    """), {"episode": episode_id, "department_name": department_name, "unit_name": unit_name,
           "job_title": job_title, **payload.model_dump(include={"effective_on","department_id","unit_id","job_title_id"})})


def save(db, person, actor, episode, operation, effective, *, previous=None, placement=None, separation=None):
    prior_version = version(db, person)
    db.execute(text("""
        INSERT INTO hr_employment_events(personnel_id,episode_id,actor_id,operation,effective_on,
          previous_placement_id,placement_id,separation_category,justification,previous_version)
        VALUES (:person,:episode,:actor,:operation,:effective,:previous,:placement,:category,:justification,:version)
    """), dict(person=person.id, episode=episode, actor=actor.id, operation=operation, effective=effective,
               previous=previous, placement=placement, category=separation.category if separation else None,
               justification=separation.justification if separation else None, version=prior_version))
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
    episode = db.scalar(text("""
        INSERT INTO hr_employment_episodes(personnel_id,starts_on,classification)
        VALUES (:person,:start,:classification) RETURNING id
    """), {"person": person.id, "start": payload.effective_on, "classification": payload.classification})
    placement = add_placement(db, actor, episode, payload)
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


@router.post("/{episode_id}/separate", status_code=201, response_model=Receipt)
def separate(record_id: Positive, episode_id: Positive, payload: Separation, db: Db, actor: Write):
    person, episode, day = prepare(db, record_id, actor, payload.version)
    if not episode or episode.id!=episode_id:
        raise HTTPException(404, "Employment episode not found.")
    if episode.starts_on>day or episode.ends_before:
        conflict("Only an active episode without a scheduled separation can be closed.")
    if payload.effective_on<day or payload.effective_on<=episode.starts_on:
        raise HTTPException(422, "Separation must be today or later and after the employment start.")
    previous = latest_placement(db, episode.id)
    if previous:
        lock_scope(db, actor.id, previous.department_id, Permission.HR_PERSONNEL_WRITE)
    if previous and payload.effective_on<=previous.effective_on:
        conflict("Separation must follow the latest placement. Review scheduled moves.")
    db.execute(text("UPDATE hr_employment_episodes SET ends_before=:day WHERE id=:episode"),
               {"day": payload.effective_on, "episode": episode.id})
    return save(db, person, actor, episode.id, "separated", payload.effective_on,
                previous=previous.id if previous else None, separation=payload)
