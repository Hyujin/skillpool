"""Subject-only official records and scoped identity correction decisions."""

from datetime import date, datetime
import json
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import text

from app.core.authorization import Permission
from app.modules.auth.router import require_permission
from app.modules.hr import classifications, employee_numbers, official_identity as identity, scope
from app.modules.hr.personnel import (
    Db, Input, Positive, PrivateRoute, Reader, Writer, apply_official_identity, identity_record, lock_actor,
)
from app.shared.models import Employee


router = APIRouter(tags=["HR identity corrections"], route_class=PrivateRoute)
Self = Annotated[Employee, Depends(require_permission(Permission.PROFILE_READ))]
SELF = "/employees/me/official-record"
QUEUE = "/hr/identity-corrections"
RevisionId = Annotated[int, Field(gt=0)]
State = Literal["pending", "approved", "rejected"]


class OfficialRecord(BaseModel):
    classification_periods: list[classifications.Period] | None = Field(default=None, exclude_if=lambda v: v is None)
    legal_identity: identity.LegalIdentity | None
    revision_id: int | None
    verification_status: Literal["verified", "rejected", "unverified"]
    personnel_reference: str
    employee_number: str | None
    as_of: date
    employment_status: str
    starts_on: date | None
    ends_before: date | None
    department_name: str | None
    unit_name: str | None
    job_title: str | None
    placement_effective_on: date | None


class CorrectionSubmission(Input):
    revision_id: RevisionId | None
    proposed: identity.LegalIdentity


class CorrectionDecision(Input):
    personnel_version: Positive
    decision: Literal["approved", "rejected"]


class Correction(BaseModel):
    id: int
    revision_id: int | None
    proposed: identity.LegalIdentity
    state: State
    stale: bool
    submitted_at: datetime
    decided_at: datetime | None


class CorrectionReview(Correction):
    display_name: str
    personnel_version: int
    current: identity.LegalIdentity | None
    current_revision_id: int | None
    decided_by: int | None


class SelfRecord(BaseModel):
    record: OfficialRecord | None
    requests: list[Correction]
    next_cursor: int | None


class ReviewQueue(BaseModel):
    records: list[CorrectionReview]
    next_cursor: int | None


COLUMNS = "id,revision_id,proposed,state,submitted_at,decided_at"
NAME_FIELDS = tuple(identity.LegalIdentity.model_fields)


def require_schema(db):
    if not db.scalar(text("SELECT to_regclass('public.hr_identity_correction_requests') IS NOT NULL")):
        raise HTTPException(503, "Official-record corrections require migration 028.")


def owned_person(db, employee_id, *, lock=False):
    if not db.scalar(text("SELECT to_regclass('public.hr_personnel') IS NOT NULL")):
        return None
    lock_clause = "FOR UPDATE" if lock else "FOR SHARE"
    return db.execute(text(f"""
        SELECT id,intake_reference FROM hr_personnel WHERE employee_id=:employee {lock_clause}
    """), {"employee": employee_id}).mappings().first()


def legal_name(row):
    return {field: row[field] for field in NAME_FIELDS} if row is not None else None


def current_identity(db, person_id):
    rows = identity.revisions(db, person_id)
    return rows[0] if rows else None


def correction(row, current):
    return Correction(**row, stale=row.state == "pending" and row.revision_id != (current.id if current else None))


@router.get(SELF, response_model=SelfRecord)
def self_record(db: Db, actor: Self, before: Positive | None = None, limit: Annotated[int, Query(ge=1, le=50)] = 20):
    person = owned_person(db, actor.id)
    if person is None:
        return SelfRecord(record=None, requests=[], next_cursor=None)
    require_schema(db)
    current = current_identity(db, person.id)
    evidence = identity.latest_evidence(db, person.id, current.id) if current else None
    day = scope.today(db)
    authoritative = db.execute(text(f"""
        SELECT {scope.status(False)} AS employment_status, episode.starts_on, episode.ends_before,
            CASE WHEN episode.starts_on<=:day AND (episode.ends_before IS NULL OR episode.ends_before>:day)
                 THEN placement.department_name END AS department_name,
            CASE WHEN episode.starts_on<=:day AND (episode.ends_before IS NULL OR episode.ends_before>:day)
                 THEN placement.unit_name END AS unit_name,
            CASE WHEN episode.starts_on<=:day AND (episode.ends_before IS NULL OR episode.ends_before>:day)
                 THEN placement.job_title END AS job_title,
            CASE WHEN episode.starts_on<=:day AND (episode.ends_before IS NULL OR episode.ends_before>:day)
                 THEN placement.effective_on END AS placement_effective_on
        FROM hr_personnel p {scope.scope_joins(True)} WHERE p.id=:person
    """), dict(person=person.id, day=day)).mappings().one()
    rows = db.execute(text(f"""
        SELECT {COLUMNS} FROM hr_identity_correction_requests
        WHERE personnel_id=:person AND requester_id=:employee AND (CAST(:before AS integer) IS NULL OR id<:before)
        ORDER BY id DESC LIMIT :limit
    """), dict(person=person.id, employee=actor.id, before=before, limit=limit+1)).mappings().all()
    record = OfficialRecord(**authoritative, as_of=day, legal_identity=legal_name(current),
        classification_periods=classifications.periods(db, person.id) if classifications.available(db) else None,
        revision_id=current.id if current else None, verification_status=evidence.outcome if evidence else "unverified",
        personnel_reference=person.intake_reference, employee_number=employee_numbers.issued_number(db, person.id))
    return SelfRecord(record=record, requests=[correction(row,current) for row in rows[:limit]],
                      next_cursor=rows[limit-1].id if len(rows)>limit else None)


@router.post(SELF + "/corrections", response_model=Correction, status_code=201)
def submit_correction(payload: CorrectionSubmission, db: Db, actor: Self):
    lock_actor(db, actor.id, Permission.PROFILE_READ)
    person = owned_person(db, actor.id, lock=True)
    if person is None:
        raise HTTPException(404, "No official HR record is linked to your account.")
    require_schema(db)
    current = current_identity(db, person.id)
    if payload.revision_id != (current.id if current else None):
        raise HTTPException(409, "Official identity changed. Reload before submitting a correction.")
    proposed = payload.proposed.model_dump()
    if proposed == legal_name(current):
        raise HTTPException(422, "Change at least one legal-name field.")
    row = db.execute(text(f"""
        INSERT INTO hr_identity_correction_requests(personnel_id,requester_id,revision_id,proposed)
        VALUES (:person,:employee,:revision,CAST(:proposed AS jsonb))
        ON CONFLICT (personnel_id) WHERE state='pending' DO NOTHING
        RETURNING {COLUMNS}
    """), dict(person=person.id, employee=actor.id, revision=payload.revision_id, proposed=json.dumps(proposed))).mappings().first()
    if row is None:
        raise HTTPException(409, "An identity correction is already pending.")
    result = correction(row, current)
    db.commit()
    return result


def review_projection(row):
    current = row.current
    return CorrectionReview(id=row.id, revision_id=row.revision_id, proposed=row.proposed, state=row.state,
        stale=row.state=="pending" and row.revision_id!=row.current_revision_id,
        submitted_at=row.submitted_at, decided_at=row.decided_at, decided_by=row.decided_by,
        current=current, current_revision_id=row.current_revision_id,
        display_name=row.display_name, personnel_version=row.personnel_version)


@router.get(QUEUE, response_model=ReviewQueue)
def review_queue(db: Db, actor: Reader, pending_only: bool = True, before: Positive | None = None,
                 limit: Annotated[int, Query(ge=1, le=50)] = 20):
    require_schema(db)
    rows = db.execute(text(f"""
        SELECT r.id,r.revision_id,r.proposed,r.state,r.submitted_at,r.decided_at,r.decided_by,
            e.full_name AS display_name,p.version AS personnel_version,
            latest.id AS current_revision_id,latest.legal_name AS current
        FROM hr_identity_correction_requests r JOIN hr_personnel p ON p.id=r.personnel_id
        JOIN employees e ON e.id=p.employee_id AND e.id=r.requester_id
        {scope.scope_joins(True)}
        LEFT JOIN LATERAL (
            SELECT v.id,jsonb_build_object('full_legal_name',v.full_legal_name,'given_name',v.given_name,
                'middle_name',v.middle_name,'family_name',v.family_name,'suffix',v.suffix) AS legal_name
            FROM hr_official_identity_revisions v WHERE v.personnel_id=p.id ORDER BY v.id DESC LIMIT 1
        ) latest ON true
        WHERE p.department_id IN ({scope.SCOPED}) AND {scope.department(True)} IN ({scope.SCOPED})
          AND (NOT :pending OR r.state='pending') AND (CAST(:before AS integer) IS NULL OR r.id<:before)
        ORDER BY r.id DESC LIMIT :limit
    """), dict(actor=actor.id, day=scope.today(db), pending=pending_only, before=before, limit=limit+1)).mappings().all()
    return ReviewQueue(records=[review_projection(row) for row in rows[:limit]],
                       next_cursor=rows[limit-1].id if len(rows)>limit else None)


@router.post(QUEUE + "/{request_id}/decision", response_model=Correction)
def decide_correction(request_id: Positive, payload: CorrectionDecision, db: Db, actor: Writer):
    require_schema(db)
    person_id = db.scalar(text("SELECT personnel_id FROM hr_identity_correction_requests WHERE id=:id"), {"id": request_id})
    if person_id is None:
        raise HTTPException(404, "Correction request not found.")
    person = identity_record(db, actor, person_id, permission=Permission.HR_PERSONNEL_WRITE, version=payload.personnel_version)
    row = db.execute(text("""
        SELECT requester_id,revision_id,proposed,state FROM hr_identity_correction_requests
        WHERE id=:id FOR UPDATE
    """), {"id": request_id}).mappings().one()
    if row.requester_id != person.employee_id:
        raise HTTPException(404, "Correction request not found.")
    if row.requester_id == actor.id:
        raise HTTPException(403, "You cannot decide your own correction request.")
    if row.state != "pending":
        raise HTTPException(409, "The correction request already has a decision.")
    current = current_identity(db, person.id)
    if payload.decision == "approved":
        if row.revision_id != (current.id if current else None):
            raise HTTPException(409, "Official identity changed. Reject this stale request before asking for a new one.")
        apply_official_identity(db, person, actor.id, identity.LegalIdentity.model_validate(row.proposed))
    decided = db.execute(text(f"""
        UPDATE hr_identity_correction_requests SET state=:state,decided_by=:actor,decided_at=clock_timestamp()
        WHERE id=:id RETURNING {COLUMNS}
    """), dict(state=payload.decision, actor=actor.id, id=request_id)).mappings().one()
    result = correction(decided, current)
    db.commit()
    return result
