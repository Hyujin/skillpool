"""Official legal identity facts and evidence, independent of account names."""

from datetime import datetime
from typing import Annotated, Literal
import unicodedata

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, StringConstraints, field_validator
from sqlalchemy import text


NamePart = Annotated[str, StringConstraints(min_length=1, max_length=120)]
VerificationStatus = Literal["unavailable", "unrecorded", "unverified", "rejected", "verified"]


class LegalIdentity(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)

    full_legal_name: Annotated[str, StringConstraints(min_length=1, max_length=240)]
    given_name: NamePart | None = None
    middle_name: NamePart | None = None
    family_name: NamePart | None = None
    suffix: Annotated[str, StringConstraints(min_length=1, max_length=40)] | None = None

    @field_validator("*", mode="before")
    @classmethod
    def normalize_name(cls, value):
        if isinstance(value, str):
            if any(unicodedata.category(char) in {"Cc", "Cs"} for char in value):
                raise ValueError("Names cannot contain control characters.")
            return unicodedata.normalize("NFC", " ".join(value.split()))
        return value


class IdentityRevision(LegalIdentity):
    id: int
    previous_id: int | None
    recorded_by: int
    recorded_at: datetime


class IdentityEvidence(BaseModel):
    id: int
    revision_id: int
    method: Literal["in_person", "approved_record"]
    outcome: Literal["verified", "rejected"]
    reviewed_by: int
    reviewed_at: datetime


class OfficialIdentityPage(BaseModel):
    version: int
    current: IdentityRevision | None
    evidence: IdentityEvidence | None
    revisions: list[IdentityRevision]
    next_cursor: int | None


def available(db):
    return db.scalar(text("SELECT to_regclass('public.hr_official_identity_revisions') IS NOT NULL"))


def require_schema(db):
    if not available(db):
        raise HTTPException(503, "Official identity requires migration 026. Contact your administrator.")


def revisions(db, personnel_id, *, before=None, limit=1):
    return db.execute(text("""
        SELECT id, previous_id, full_legal_name, given_name, middle_name, family_name, suffix,
               recorded_by, recorded_at
        FROM hr_official_identity_revisions
        WHERE personnel_id=:person AND (CAST(:before AS bigint) IS NULL OR id<:before)
        ORDER BY id DESC LIMIT :limit
    """), dict(person=personnel_id, before=before, limit=limit)).mappings().all()


def latest_evidence(db, personnel_id, revision_id):
    return db.execute(text("""
        SELECT id, revision_id, method, outcome, reviewed_by, reviewed_at
        FROM hr_official_identity_evidence
        WHERE personnel_id=:person AND revision_id=:revision ORDER BY id DESC LIMIT 1
    """), dict(person=personnel_id, revision=revision_id)).mappings().first()


def verification_status(db, personnel_id) -> VerificationStatus:
    """Return the prerequisite status without exposing legal names or evidence."""
    if not db.scalar(text("""
        SELECT to_regclass('public.hr_official_identity_revisions') IS NOT NULL
           AND to_regclass('public.hr_official_identity_evidence') IS NOT NULL
    """)):
        return "unavailable"
    result = db.execute(text("""
        SELECT evidence.outcome
        FROM hr_official_identity_revisions revision
        LEFT JOIN LATERAL (
            SELECT outcome FROM hr_official_identity_evidence
            WHERE personnel_id=revision.personnel_id AND revision_id=revision.id
            ORDER BY id DESC LIMIT 1
        ) evidence ON true
        WHERE revision.personnel_id=:person
        ORDER BY revision.id DESC LIMIT 1
    """), {"person": personnel_id}).one_or_none()
    if result is None:
        return "unrecorded"
    return result.outcome if result.outcome in ("verified", "rejected") else "unverified"


def save_revision(db, personnel_id, actor_id, identity, previous_id=None):
    db.execute(text("""
        INSERT INTO hr_official_identity_revisions
            (personnel_id, previous_id, full_legal_name, given_name, middle_name, family_name, suffix, recorded_by)
        VALUES (:person, :previous, :full_legal_name, :given_name, :middle_name, :family_name, :suffix, :actor)
    """), dict(person=personnel_id, previous=previous_id, actor=actor_id, **identity.model_dump()))


def invalidate_handoff_evidence(db, personnel_id, actor_id):
    db.execute(text("UPDATE hr_personnel SET version=version+1 WHERE id=:id"), {"id": personnel_id})
    db.execute(text("""
        INSERT INTO hr_onboarding_events(personnel_id, actor_id, operation)
        SELECT :person, :actor, 'verification_invalidated'
        WHERE EXISTS (SELECT 1 FROM hr_onboarding_verifications WHERE personnel_id=:person)
    """), dict(person=personnel_id, actor=actor_id))
