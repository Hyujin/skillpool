"""Employee-number issuance and display for HR employment."""

from sqlalchemy import text


def available(db):
    return db.scalar(text("SELECT to_regclass('public.hr_employee_number_claims') IS NOT NULL"))


def issued_number(db, personnel_id):
    if not available(db):
        return None
    return db.scalar(text("""
        SELECT upper(number_key) FROM hr_employee_number_claims WHERE personnel_id=:person
    """), {"person": personnel_id})


def issue_number(db, personnel_id, episode_id, actor_id):
    return db.scalar(text("SELECT hr_issue_employee_number(:person, :episode, :actor)"),
                     dict(person=personnel_id, episode=episode_id, actor=actor_id))
