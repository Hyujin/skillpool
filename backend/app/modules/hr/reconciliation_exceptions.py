"""Department-scoped employment exceptions and versioned review acknowledgements."""

from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Query
from pydantic import Field
from sqlalchemy import text

from app.modules.hr import scope as hr_scope
from app.modules.hr.personnel import Db, Input, Positive, PrivateRoute, mappings
from app.modules.hr.employment import CORRECTION_SCOPE, Read, Write, etag, lock_historical_episode, prepare, version

router = APIRouter(prefix="/hr/reconciliation-exceptions", tags=["HR reconciliation"], route_class=PrivateRoute)
Kind = Literal["awaiting_reconciliation", "legacy_status", "open_offboarding", "history_corrected"]


class Review(Input):
    version: Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]
    reason: Annotated[str, Field(min_length=1, max_length=500, pattern=r"^[^\x00-\x1f\x7f]+$")]


def ready(db):
    if db.scalar(text("SELECT to_regclass('hr_reconciliation_exception_reviews') IS NULL")):
        raise HTTPException(503, "The reconciliation queue requires migration 025.")


EXCEPTIONS = f"""
    SELECT p.id,p.employment_version,coalesce(employee.full_name,p.prospect_name) AS display_name,
           f.kind,(review.personnel_id IS NOT NULL) AS acknowledged,review.recorded_at AS acknowledged_at
    FROM hr_personnel p {hr_scope.scope_joins(True)}
    LEFT JOIN employees employee ON employee.id=p.employee_id
    LEFT JOIN employee_employment legacy ON legacy.employee_id=p.employee_id
    LEFT JOIN hr_employment_reconciliations cutover ON cutover.personnel_id=p.id
    CROSS JOIN LATERAL (VALUES
      ('awaiting_reconciliation', p.employee_id IS NOT NULL AND cutover.personnel_id IS NULL),
      ('legacy_status', cutover.personnel_id IS NOT NULL AND
          CASE WHEN legacy.employment_status='ACTIVE' THEN
            episode.id IS NULL OR episode.starts_on>:day OR episode.ends_before<=:day
          WHEN legacy.employment_status='SEPARATED' THEN
            episode.starts_on<=:day AND (episode.ends_before IS NULL OR episode.ends_before>:day)
          ELSE false END),
      ('open_offboarding', EXISTS (
          SELECT 1 FROM hr_employment_events f
          JOIN hr_project_offboarding_tasks task ON task.separation_event_id=f.id
          JOIN employee_projects assignment ON assignment.id=task.assignment_id
          JOIN hr_employment_episodes e ON e.id=f.episode_id
          WHERE f.personnel_id=p.id AND e.ends_before<=:day AND assignment.assignment_status IN ('ACTIVE','UNKNOWN')
            AND ({hr_scope.episode_visibility(True)}) AND ({CORRECTION_SCOPE})
      )),
      ('history_corrected', EXISTS (
          SELECT 1 FROM hr_employment_episodes e WHERE e.personnel_id=p.id
            AND ({hr_scope.episode_visibility(True)}) AND ({CORRECTION_SCOPE})
            AND (EXISTS (SELECT 1 FROM hr_employment_date_corrections c WHERE c.episode_id=e.id)
              OR EXISTS (SELECT 1 FROM hr_historical_corrections c WHERE c.episode_id=e.id))
      ))
    ) f(kind, applies)
    LEFT JOIN hr_reconciliation_exception_reviews review ON review.personnel_id=p.id
      AND review.kind=f.kind AND review.employment_version=p.employment_version
    WHERE f.applies AND {hr_scope.department(True)} IN ({hr_scope.SCOPED})
"""
# The correlated history predicates use the scoped personnel row's intake department.
EXCEPTIONS = EXCEPTIONS.replace(":intake", "p.department_id")


@router.get("")
def list_exceptions(db: Db, actor: Read, cursor: Annotated[int, Query(ge=0)] = 0,
                    after_kind: Kind | None = None):
    ready(db)
    result = mappings(db, EXCEPTIONS + """
        AND (p.id>CAST(:cursor AS integer) OR (p.id=:cursor AND f.kind>CAST(:after AS text)))
        ORDER BY p.id,f.kind LIMIT 21
    """, actor=actor.id, day=hr_scope.today(db), cursor=cursor, after=after_kind).all()
    records = [{"personnel_id": row.id, "display_name": row.display_name, "kind": row.kind,
                "acknowledged": row.acknowledged, "acknowledged_at": row.acknowledged_at,
                "version": etag(row.id, actor.id, row.employment_version)} for row in result[:20]]
    return {"records": records, "next": {"cursor": records[-1]["personnel_id"], "after_kind": records[-1]["kind"]}
            if len(result)>20 else None}


@router.post("/{personnel_id}/{kind}/acknowledge", status_code=201)
def acknowledge(personnel_id: Positive, kind: Kind, payload: Review, db: Db, actor: Write):
    ready(db)
    person, _, day = prepare(db, personnel_id, actor, payload.version)
    if kind in {"history_corrected", "open_offboarding"}:
        qualifying = """EXISTS (SELECT 1 FROM hr_employment_date_corrections c WHERE c.episode_id=e.id)
                     OR EXISTS (SELECT 1 FROM hr_historical_corrections c WHERE c.episode_id=e.id)"""
        if kind == "open_offboarding":
            qualifying = """e.ends_before<=:day AND EXISTS (
                SELECT 1 FROM hr_employment_events f
                JOIN hr_project_offboarding_tasks t ON t.separation_event_id=f.id
                JOIN employee_projects x ON x.id=t.assignment_id
                WHERE f.episode_id=e.id AND x.assignment_status IN ('ACTIVE','UNKNOWN'))"""
        episodes = db.execute(text(f"""
            SELECT e.id FROM hr_employment_episodes e WHERE e.personnel_id=:person
              AND ({hr_scope.episode_visibility(True)}) AND ({CORRECTION_SCOPE}) AND ({qualifying})
            ORDER BY e.id
        """), {"person": person.id, "actor": actor.id, "intake": person.intake_department_id,
               "day": day}).scalars().all()
        for episode in episodes:
            lock_historical_episode(db, personnel_id, episode, actor, payload.version)
    current = mappings(db, EXCEPTIONS + " AND p.id=:id AND f.kind=:kind", actor=actor.id, day=day,
                       id=person.id, kind=kind).one_or_none()
    if current is None:
        raise HTTPException(404, "Current reconciliation exception not found.")
    if current.acknowledged:
        raise HTTPException(409, "The current exception has already been acknowledged.")
    db.execute(text("""
        INSERT INTO hr_reconciliation_exception_reviews(personnel_id,kind,employment_version,actor_id,reason)
        VALUES (:person,:kind,:version,:actor,:reason)
    """), {"person": person.id, "kind": kind, "version": version(db, person), "actor": actor.id, "reason": payload.reason})
    db.commit()
    return {"acknowledged": True}
