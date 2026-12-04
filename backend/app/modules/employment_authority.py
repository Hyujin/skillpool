"""Resolve eligibility through the explicitly confirmed employment authority."""

from datetime import date

from sqlalchemy import text


def reconciliation_available(db):
    return db.scalar(text("SELECT to_regclass('hr_employment_reconciliations') IS NOT NULL"))


def has_historical_corrections(db):
    return db.scalar(text("SELECT to_regclass('hr_historical_corrections') IS NOT NULL"))


def offboarding_available(db):
    return db.scalar(text("SELECT to_regclass('hr_project_offboarding_tasks') IS NOT NULL"))


def directory_eligibility(db, legacy, employee_column):
    if not reconciliation_available(db):
        return legacy
    return f"""coalesce((
        SELECT EXISTS (SELECT 1 FROM hr_employment_episodes episode
            WHERE episode.personnel_id=p.id
            AND daterange(episode.starts_on,episode.ends_before,'[)') @>
                ((statement_timestamp() AT TIME ZONE 'Asia/Manila')::date))
        FROM hr_personnel p JOIN hr_employment_reconciliations r ON r.personnel_id=p.id
        WHERE p.employee_id={employee_column}
    ), ({legacy}))"""


def history_impact(employee, start, end):
    """Return an SQL predicate over bounded dates without exposing HR evidence."""
    return f"""EXISTS (
        SELECT 1 FROM hr_personnel hp JOIN hr_employment_episodes ep ON ep.personnel_id=hp.id
        WHERE hp.employee_id={employee} AND (
            EXISTS (
                SELECT 1 FROM hr_employment_date_corrections dc WHERE dc.episode_id=ep.id
                AND least(dc.previous_ends_before,dc.corrected_ends_before)<={end}
                AND greatest(dc.previous_ends_before,dc.corrected_ends_before)>{start}
            ) OR EXISTS (
                SELECT 1 FROM hr_historical_corrections hc WHERE hc.episode_id=ep.id
                AND hc.kind IN ('commencement','placement')
                AND least((hc.original->'placement'->>'effective_on')::date,
                          (hc.corrected->'placement'->>'effective_on')::date,
                          (hc.original->'episode'->>'starts_on')::date)<={end}
                AND (ep.ends_before IS NULL OR ep.ends_before>{start})
            )
        )
    )"""




class EmploymentAuthority:
    def __init__(self, db, employee_id):
        self.db = db
        self.personnel_id = db.scalar(text("""
            SELECT p.id FROM hr_personnel p
            JOIN hr_employment_reconciliations r ON r.personnel_id=p.id
            WHERE p.employee_id=:employee
        """), {"employee": employee_id}) if reconciliation_available(db) else None

    @property
    def reconciled(self):
        return self.personnel_id is not None

    def covers(self, start: date, end: date) -> bool:
        """Require one HR episode to cover an inclusive business date range."""
        if not self.reconciled or start > end:
            return False
        return bool(self.db.scalar(text("""
            SELECT EXISTS (
                SELECT 1 FROM hr_employment_episodes
                WHERE personnel_id=:personnel AND starts_on<=:start
                AND (ends_before IS NULL OR ends_before>:end)
            )
        """), {"personnel": self.personnel_id, "start": start, "end": end}))
