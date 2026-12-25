"""Shared personnel access and history visibility for the HR workspace."""

from sqlalchemy import text


SCOPED = "SELECT department_id FROM hr_scope_grants WHERE actor_id=:actor"
BUSINESS_DAY = "CAST(:day AS date)"


def today(db):
    return db.scalar(text("SELECT (transaction_timestamp() AT TIME ZONE 'Asia/Manila')::date"))


EPISODE = f"""
    LEFT JOIN LATERAL (
        SELECT episode.* FROM hr_employment_episodes episode WHERE episode.personnel_id=p.id
        ORDER BY CASE WHEN starts_on<={BUSINESS_DAY} AND (ends_before IS NULL OR ends_before>{BUSINESS_DAY}) THEN 0
                      WHEN starts_on>{BUSINESS_DAY} THEN 1 ELSE 2 END,
                 CASE WHEN starts_on>{BUSINESS_DAY} THEN starts_on END, starts_on DESC
        LIMIT 1
    ) episode ON true
"""
PLACEMENT = f"""
    LEFT JOIN LATERAL (
        SELECT placement.* FROM hr_employment_placements placement
        WHERE placement.episode_id=episode.id
          AND placement.effective_on<=least(greatest(episode.starts_on,{BUSINESS_DAY}),episode.ends_before-1)
        ORDER BY placement.effective_on DESC LIMIT 1
    ) placement ON true
"""
def status(enabled):
    visible_end = f"""AND coalesce((SELECT ending.department_id FROM hr_employment_placements ending
                      WHERE ending.episode_id=episode.id ORDER BY effective_on DESC LIMIT 1),
                     p.department_id) IN ({SCOPED})""" if enabled else ""
    return f"""CASE WHEN episode.id IS NULL THEN 'pre_employment'
        WHEN episode.starts_on>{BUSINESS_DAY} THEN 'scheduled'
        WHEN episode.ends_before<={BUSINESS_DAY} THEN 'separated'
        WHEN episode.ends_before IS NOT NULL {visible_end} THEN 'separation_scheduled'
        ELSE 'active' END"""


VISIBLE_EPISODE = f"""NOT EXISTS (
    SELECT 1 FROM hr_employment_placements historical
    WHERE historical.episode_id=e.id AND historical.department_id NOT IN ({SCOPED})
)"""


def has_lifecycle(db):
    return bool(db.scalar(text("SELECT to_regclass('public.hr_employment_placements') IS NOT NULL")))


AUDITED_DEPARTMENTS_VISIBLE = f"""NOT EXISTS (
    SELECT 1 FROM hr_historical_corrections prior
    CROSS JOIN LATERAL (VALUES
       ((prior.original->'placement'->>'department_id')::integer),
       ((prior.corrected->'placement'->>'department_id')::integer),
       ((prior.original->>'intake_department_id')::integer)) snapshots(department_id)
    WHERE prior.episode_id=e.id AND department_id IS NOT NULL AND department_id NOT IN ({SCOPED})
)"""


def scope_joins(enabled):
    return EPISODE + (PLACEMENT if enabled else "")


def department(enabled):
    return "coalesce(placement.department_id,p.department_id)" if enabled else "p.department_id"


def episode_visibility(enabled, *, use_personnel_alias=False):
    intake = "p.department_id" if use_personnel_alias else ":intake"
    return f"""({VISIBLE_EPISODE}) AND (
        EXISTS (SELECT 1 FROM hr_employment_placements own WHERE own.episode_id=e.id)
        OR {intake} IN ({SCOPED})
    )""" if enabled else "true"
