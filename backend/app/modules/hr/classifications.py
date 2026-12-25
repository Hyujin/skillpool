"""Effective classification periods shared by HR and the employee's official record."""

from datetime import date
from typing import Literal

from pydantic import BaseModel
from sqlalchemy import text

Classification = Literal["REGULAR", "PROBATIONARY", "CONTRACTUAL", "PROJECT_BASED", "INTERN"]


class Period(BaseModel):
    starts_on: date
    ends_before: date | None
    classification: Classification | None


class Pending(BaseModel):
    id: int
    effective_on: date
    classification: Classification
    reason: str
    can_review: bool


def available(db):
    return db.scalar(text("SELECT to_regclass('hr_classification_periods') IS NOT NULL"))


def periods(db, person_id, episode_id=None):
    return db.execute(text("""
        SELECT starts_on,ends_before,classification FROM hr_classification_periods
        WHERE personnel_id=:person AND (CAST(:episode AS integer) IS NULL OR episode_id=:episode)
        ORDER BY starts_on
    """), {"person": person_id, "episode": episode_id}).mappings().all()


def pending(db, episode_id, actor_id, day):
    return db.execute(text("""
        SELECT r.id,r.effective_on,r.classification,r.reason,r.requested_by<>:actor AS can_review
        FROM hr_classification_requests r JOIN hr_personnel p ON p.id=r.personnel_id
        WHERE r.episode_id=:episode AND r.employment_version+1=p.employment_version
          AND r.effective_on>=:day
          AND NOT EXISTS (SELECT FROM hr_classification_decisions WHERE request_id=r.id)
    """), {"episode": episode_id, "actor": actor_id, "day": day}).mappings().one_or_none()
