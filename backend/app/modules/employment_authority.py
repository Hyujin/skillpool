"""Resolve eligibility through the explicitly confirmed employment authority."""

from datetime import date, timedelta
from dataclasses import dataclass
from zoneinfo import ZoneInfo
from fastapi import HTTPException

from sqlalchemy import text


def reconciliation_available(db):
    return db.scalar(text("SELECT to_regclass('hr_employment_reconciliations') IS NOT NULL"))


def has_historical_corrections(db):
    return db.scalar(text("SELECT to_regclass('hr_historical_corrections') IS NOT NULL"))


def offboarding_available(db):
    return db.scalar(text("SELECT to_regclass('hr_project_offboarding_tasks') IS NOT NULL"))


def reporting_available(db):
    return bool(db.scalar(text("SELECT to_regclass('public.hr_reporting_intervals') IS NOT NULL")))


def reporting_corrections_available(db):
    return bool(db.scalar(text("SELECT to_regclass('hr_effective_reporting') IS NOT NULL")))


def lock_reporting_graph(db):
    if reporting_available(db):
        db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended('skillpool:reporting-hierarchy',0))"))


def access_available(db):
    state=db.execute(text("""
        SELECT to_regprocedure('public.skillpool_account_access(integer,date)') IS NOT NULL AS decision,
               to_regclass('public.hr_episode_access_authorizations') IS NOT NULL AS episodes,
               to_regclass('public.account_technical_authorizations') IS NOT NULL AS technical
    """)).one()
    if any(state) and not all(state):
        raise HTTPException(503,"Employment access schema is incomplete. Contact an administrator.")
    return state.decision


def business_day(db):
    return manila_business_date(db.scalar(text("SELECT transaction_timestamp()")))


def manila_business_date(instant):
    return instant.astimezone(ZoneInfo("Asia/Manila")).date()


@dataclass(frozen=True)
class AccountAccess:
    category: str
    episode_id: int | None
    employment_version: int | None
    eligibility: str
    reactivation_required: bool
    account_active: bool

    @property
    def code(self):
        return self.eligibility if self.account_active else "ACCOUNT_INACTIVE"


def account_access(db, employee, on=None):
    """Use the installed employment access contract for both login and requests."""
    if not access_available(db):
        # Migration 031 is the explicit rollout boundary for this new policy.
        return AccountAccess("unavailable", None, None, "ELIGIBLE", False, employee.is_active)
    row = db.execute(text("""
        SELECT * FROM public.skillpool_account_access(:employee,:day)
    """), {"employee":employee.id,"day":on or business_day(db)}).mappings().one_or_none()
    if row is None:
        return AccountAccess("unclassified", None, None, "ACCOUNT_CLASSIFICATION_REQUIRED", False, False)
    return AccountAccess(**row)


def workforce_access(db, employee_id, on=None):
    if not access_available(db):
        return True
    return bool(db.scalar(text("""
        SELECT category='workforce' AND account_active AND eligibility='ELIGIBLE'
        FROM public.skillpool_account_access(:employee,:day)
    """), {"employee":employee_id,"day":on or business_day(db)}))


def current_job_title_sql(db, employee_column: str, legacy_title: str) -> str:
    """Resolve current placement in the caller's snapshot. Arguments are internal SQL identifiers."""
    if not db.scalar(text("SELECT to_regclass('hr_employment_placements') IS NOT NULL")):
        return legacy_title
    return f"""(SELECT CASE WHEN current_episode.id IS NULL THEN {legacy_title} ELSE (
            SELECT placement.job_title FROM hr_employment_placements placement
            WHERE placement.episode_id=current_episode.id AND placement.effective_on<=clock.day
            ORDER BY placement.effective_on DESC LIMIT 1
        ) END
        FROM (SELECT (statement_timestamp() AT TIME ZONE 'Asia/Manila')::date AS day) clock
        LEFT JOIN hr_personnel person ON person.employee_id={employee_column}
        LEFT JOIN hr_employment_episodes current_episode ON current_episode.personnel_id=person.id
            AND current_episode.starts_on<=clock.day
            AND (current_episode.ends_before IS NULL OR current_episode.ends_before>clock.day))"""


def directory_eligibility(db, legacy, employee_column):
    if access_available(db):
        return f"""EXISTS (
            SELECT 1 FROM public.skillpool_account_access({employee_column},
                (statement_timestamp() AT TIME ZONE 'Asia/Manila')::date) access
            WHERE access.category='workforce' AND access.account_active AND access.eligibility='ELIGIBLE'
              AND (access.episode_id IS NOT NULL OR ({legacy}))
        )"""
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
        self.employee_id = employee_id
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

    def reporting_manager(self, on: date) -> int | None:
        """Resolve the official relationship on an explicit business date."""
        assignment = self.reporting_assignment(on)
        return assignment.reporting_manager_id if assignment else None

    def reporting_assignment(self, on: date):
        if not reporting_available(self.db):
            return None
        if reporting_corrections_available(self.db):
            return self.db.execute(text("""
                SELECT id,reporting_manager_id,correction_id FROM hr_effective_reporting
                WHERE subject_id=:employee AND valid_during @> CAST(:day AS date)
            """), {"employee": self.employee_id, "day": on}).one_or_none()
        return self.db.execute(text("""
            SELECT id,reporting_manager_id FROM hr_reporting_intervals
            WHERE subject_id=:employee AND valid_during @> CAST(:day AS date)
        """), {"employee": self.employee_id, "day": on}).one_or_none()

    def reporting_manager_covers(self, start: date, exclusive_end: date | None) -> bool:
        if not reporting_available(self.db):
            return False
        return bool(self.db.scalar(text("""
            SELECT hr_reporting_employment_covers(:employee,:start,:end)
        """), {"employee": self.employee_id, "start": start, "end": exclusive_end}))

    def reporting_manager_eligible_on(self, on: date) -> bool:
        return self.reporting_manager_covers(on, on + timedelta(days=1))

    def official_reporting_defined(self, on: date) -> bool:
        """An explicitly ended reporting relationship remains authoritative."""
        if not access_available(self.db):
            return False
        return bool(self.db.scalar(text("""
            SELECT EXISTS (
                SELECT FROM hr_reporting_intervals r JOIN hr_employment_episodes ep ON ep.id=r.episode_id
                WHERE r.subject_id=:employee AND r.effective_on<=:day AND NOT isempty(r.valid_during)
                  AND (ep.ends_before IS NULL OR ep.ends_before>:day)
            )
        """),{"employee":self.employee_id,"day":on}))

    def access_episode_covers(self, start:date,end:date) -> bool:
        if not access_available(self.db):
            return True
        return bool(self.db.scalar(text("""
            SELECT CASE WHEN EXISTS (
                SELECT FROM hr_personnel p JOIN hr_employment_episodes e ON e.personnel_id=p.id
                WHERE p.employee_id=:employee
            ) THEN EXISTS (
                SELECT FROM hr_personnel p JOIN hr_employment_episodes e ON e.personnel_id=p.id
                WHERE p.employee_id=:employee AND e.starts_on<=:start AND (e.ends_before IS NULL OR e.ends_before>:end)
            ) ELSE EXISTS (
                SELECT FROM employee_employment WHERE employee_id=:employee AND hire_date<=:start
                  AND (separation_date IS NULL OR separation_date>:end)
            ) END
        """),{"employee":self.employee_id,"start":start,"end":end}))
