"""Department-scoped HR intake and organizational reference data."""

from datetime import date
import re
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.routing import APIRoute
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.authorization import Permission, enforce_permission
from app.modules.auth.router import INACTIVE_ACCOUNT, get_db, require_permission
from app.modules.hr import scope as hr_scope
from app.modules.hr import employee_numbers
from app.modules.hr import official_identity as identity
from app.modules.employment_authority import has_historical_corrections
from app.modules.hr.scope import SCOPED
from app.shared.models import Employee


class PrivateRoute(APIRoute):
    def get_route_handler(self):
        handler = super().get_route_handler()

        async def handle(request):
            response = await handler(request)
            response.headers["Cache-Control"] = "no-store"
            return response

        return handle


router = APIRouter(prefix="/hr", tags=["HR foundation"], route_class=PrivateRoute)
Db = Annotated[Session, Depends(get_db)]
Reader = Annotated[Employee, Depends(require_permission(Permission.HR_PERSONNEL_READ))]
Writer = Annotated[Employee, Depends(require_permission(Permission.HR_PERSONNEL_WRITE))]
IdentityReviewer = Annotated[Employee, Depends(require_permission(Permission.HR_ONBOARDING_VERIFY))]
OrgWriter = Annotated[Employee, Depends(require_permission(Permission.HR_ORGANIZATION_WRITE))]
Positive = Annotated[int, Field(gt=0, le=2147483647)]
Name = Annotated[str, StringConstraints(min_length=1, max_length=120, pattern=r"^[^\x00-\x1f\x7f]+$")]
ProspectName = Annotated[str, StringConstraints(min_length=1, max_length=150, pattern=r"^[^\x00-\x1f\x7f]+$")]
Reference = Annotated[str, StringConstraints(to_upper=True, pattern=r"^[A-Za-z0-9][A-Za-z0-9-]{2,39}$")]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True, hide_input_in_errors=True)


class CreatePersonnel(Input):
    department_id: Positive
    intake_reference: Reference | None = None
    prospect_name: ProspectName
    unit_id: Positive | None = None
    job_title_id: Positive | None = None
    official_identity: identity.LegalIdentity | None = None

    @field_validator("intake_reference")
    @classmethod
    def reserve_generated_namespace(cls, value):
        if value and re.fullmatch(r"HR-[0-9]{4}-[0-9]{6,}", value):
            raise ValueError("This reference format is reserved for SkillPool. Omit it to generate a reference.")
        return value


class UpdatePersonnel(Input):
    version: Positive
    unit_id: Positive | None
    job_title_id: Positive | None


class UpdateOfficialIdentity(Input):
    version: Positive
    identity: identity.LegalIdentity


class ReviewOfficialIdentity(Input):
    version: Positive
    revision_id: Annotated[int, Field(gt=0)]
    method: Literal["in_person", "approved_record"]
    outcome: Literal["verified", "rejected"]


class CreateUnit(Input):
    department_id: Positive
    name: Name


class UpdateUnit(Input):
    version: Positive
    name: Name
    is_active: bool


class Option(BaseModel):
    id: int
    name: str


class Unit(Option):
    department_id: int
    is_active: bool
    version: int


class Organization(BaseModel):
    departments: list[Option]
    titles: list[Option]


class Personnel(BaseModel):
    id: int
    display_name: str
    has_account: bool
    intake_reference: str | None
    department_id: int
    department_name: str
    unit_id: int | None
    unit_name: str | None
    job_title_id: int | None
    job_title: str | None
    version: int | None
    employment_status: str
    placement_managed: bool


class Episode(BaseModel):
    starts_on: date
    ends_before: date | None


class Details(Personnel):
    employment_episodes: list[Episode]
    employee_number: str | None = Field(default=None, exclude_if=lambda value: value is None)


class Directory(BaseModel):
    records: list[Personnel]
    next_cursor: int | None


class Units(BaseModel):
    records: list[Unit]
    next_cursor: int | None


def personnel_query(enabled):
    managed = "placement.id IS NOT NULL" if enabled else "false"
    unit = f"CASE WHEN {managed} THEN placement.unit_id ELSE p.unit_id END" if enabled else "p.unit_id"
    title = f"CASE WHEN {managed} THEN placement.job_title_id ELSE p.job_title_id END" if enabled else "p.job_title_id"
    return f"""
        SELECT p.id, coalesce(e.full_name,p.prospect_name) AS display_name, p.employee_id,
               p.employee_id IS NOT NULL AS has_account,
               CASE WHEN p.department_id IN ({SCOPED}) THEN p.intake_reference END AS intake_reference,
               p.department_id AS intake_department_id, {hr_scope.department(enabled)} AS department_id,
               d.name AS department_name, {unit} AS unit_id, u.name AS unit_name,
               {title} AS job_title_id, j.title AS job_title,
               CASE WHEN p.department_id IN ({SCOPED}) THEN p.version END AS version, p.prospect_name,
               ({hr_scope.status(enabled)}) AS employment_status, {managed} AS placement_managed
        FROM hr_personnel p {hr_scope.scope_joins(enabled)}
        JOIN departments d ON d.id={hr_scope.department(enabled)}
        LEFT JOIN employees e ON e.id=p.employee_id
        LEFT JOIN hr_org_units u ON u.id=({unit})
        LEFT JOIN job_titles j ON j.id=({title})
    """


def personnel_scope(db, actor, record_id, *, lock=False):
    enabled = hr_scope.has_lifecycle(db)
    day = hr_scope.today(db)
    query = personnel_query(enabled) + f" WHERE p.id=:id AND {hr_scope.department(enabled)} IN ({SCOPED})"
    params = dict(id=record_id, actor=actor, day=day)
    if mappings(db, query, **params).one_or_none() is None:
        raise HTTPException(404, "Record not found.")
    suffix = " FOR UPDATE" if lock else " FOR SHARE"
    db.scalar(text("SELECT id FROM hr_personnel WHERE id=:id" + suffix), {"id": record_id})
    row = mappings(db, query, **params).one_or_none()
    if row is None or not db.scalar(text("""
        SELECT 1 FROM hr_scope_grants WHERE actor_id=:actor AND department_id=:department FOR SHARE
    """), {"actor": actor, "department": row.department_id}):
        raise HTTPException(404, "Record not found.")
    return row


def ready(db):
    if not db.scalar(text("SELECT to_regclass('public.hr_personnel') IS NOT NULL")):
        raise HTTPException(503, "HR foundation requires migration 017. Contact your administrator.")


def mappings(db, sql, **params):
    return db.execute(text(sql), params).mappings()


def scoped_record(db, table, record_id, actor, *, lock=False):
    suffix = " FOR UPDATE" if lock else ""
    row = mappings(db, f"SELECT * FROM {table} WHERE id=:id AND department_id IN ({SCOPED}){suffix}",
                   id=record_id, actor=actor).one_or_none()
    if row is None:
        raise HTTPException(404, "Record not found.")
    return row


def lock_actor(db, actor_id, permission):
    actor = db.get(Employee, actor_id, populate_existing=True, with_for_update=True)
    if not actor or not actor.is_active:
        raise HTTPException(403, INACTIVE_ACCOUNT)
    enforce_permission(actor, permission, detail="Permission denied")


def lock_scope(db, actor_id, department, permission):
    lock_actor(db, actor_id, permission)
    if not db.scalar(text("""
        SELECT sg.department_id FROM hr_scope_grants sg
        JOIN departments d ON d.id=sg.department_id
        WHERE sg.actor_id=:actor AND sg.department_id=:department AND d.is_active
        FOR SHARE OF sg, d
    """), {"actor": actor_id, "department": department}):
        raise HTTPException(404, "Department not found or inactive.")


def check_references(db, department, unit, title):
    if unit is not None and not db.scalar(text("""
        SELECT id FROM hr_org_units WHERE id=:id AND department_id=:department AND is_active FOR SHARE
    """), {"id": unit, "department": department}):
        raise HTTPException(422, "Select an active unit from this department.")
    if title is not None and not db.scalar(text("""
        SELECT id FROM job_titles WHERE id=:id AND is_active FOR SHARE
    """), {"id": title}):
        raise HTTPException(422, "Select an active job title.")


def audit(db, actor, operation, fields, *, personnel=None, unit=None):
    db.execute(text("""
        INSERT INTO hr_audit_events(actor_id, operation, personnel_id, unit_id, changed_fields)
        VALUES (:actor, :operation, :personnel, :unit, CAST(:fields AS text[]))
    """), dict(actor=actor, operation=operation, personnel=personnel, unit=unit, fields=fields))


def write(db, sql, params, *duplicate_constraints):
    try:
        with db.begin_nested():
            return mappings(db, sql, **params).one()
    except IntegrityError as error:
        if getattr(getattr(error.orig, "diag", None), "constraint_name", None) in duplicate_constraints:
            raise HTTPException(409, "This reference or name is already in use in the department.") from error
        raise


def details(db, actor, record_id):
    row = personnel_scope(db, actor, record_id)
    archival = hr_scope.AUDITED_DEPARTMENTS_VISIBLE if has_historical_corrections(db) else "true"
    episodes = mappings(db, f"""
        SELECT starts_on, ends_before FROM hr_employment_episodes e
        WHERE personnel_id=:id AND ({hr_scope.episode_visibility(hr_scope.has_lifecycle(db))})
          AND ({archival})
        ORDER BY starts_on DESC, id DESC
    """, id=record_id, actor=actor, intake=row.intake_department_id).all()
    number = employee_numbers.issued_number(db, record_id) if row.intake_reference is not None else None
    return Details(**row, employment_episodes=episodes, employee_number=number)


@router.get("/personnel", response_model=Directory)
def list_personnel(db: Db, actor: Reader, q: Annotated[str, Query(max_length=120)] = "",
                   department_id: Positive | None = None, has_account: bool | None = None,
                   cursor: Annotated[int, Query(ge=0, le=2147483647)] = 0,
                   limit: Annotated[int, Query(ge=1, le=50)] = 20):
    ready(db)
    pattern = "%" + q.strip().replace("!", "!!").replace("%", "!%").replace("_", "!_") + "%"
    enabled = hr_scope.has_lifecycle(db)
    scope = hr_scope.department(enabled)
    rows = mappings(db, personnel_query(enabled) + f"""
        WHERE p.id>:cursor AND {scope} IN ({SCOPED})
          AND (CAST(:department AS integer) IS NULL OR {scope}=:department)
          AND (CAST(:linked AS boolean) IS NULL OR (p.employee_id IS NOT NULL)=:linked)
          AND (coalesce(e.full_name,p.prospect_name) ILIKE :pattern ESCAPE '!'
               OR (p.department_id IN ({SCOPED}) AND p.intake_reference ILIKE :pattern ESCAPE '!'))
        ORDER BY p.id LIMIT :limit
    """, actor=actor.id, department=department_id, linked=has_account, pattern=pattern,
        cursor=cursor, limit=limit + 1, day=hr_scope.today(db)).all()
    return Directory(records=rows[:limit], next_cursor=rows[limit - 1].id if len(rows) > limit else None)


@router.get("/classification-requests")
def classification_queue(db: Db, actor: Reader,
                         status: Literal["all", "pending", "approved", "rejected", "stale"] = "pending",
                         view: Literal["all", "mine", "review"] = "all",
                         department_id: Positive | None = None, before: Positive | None = None):
    """Return only summaries visible under both current and historical scope."""
    from app.modules.hr import classifications

    ready(db)
    if not classifications.available(db):
        return {"records": [], "next_cursor": None}
    rows = mappings(db, f"""
        WITH scoped AS (
            SELECT r.id,r.personnel_id,coalesce(account.full_name,p.prospect_name) AS display_name,
                   r.classification,r.effective_on,r.requested_by=:actor AS mine,
                   CASE WHEN decision.approved THEN 'approved'
                        WHEN decision.approved IS FALSE THEN 'rejected'
                        WHEN r.employment_version+1<>p.employment_version OR r.effective_on<:day
                             OR episode.id IS DISTINCT FROM r.episode_id THEN 'stale'
                        ELSE 'pending' END AS status
            FROM hr_classification_requests r
            JOIN hr_personnel p ON p.id=r.personnel_id
            JOIN hr_employment_episodes e ON e.id=r.episode_id AND e.personnel_id=p.id
            LEFT JOIN employees account ON account.id=p.employee_id
            LEFT JOIN hr_classification_decisions decision ON decision.request_id=r.id
            {hr_scope.scope_joins(True)}
            WHERE p.employee_id IS DISTINCT FROM :actor AND {hr_scope.department(True)} IN ({SCOPED})
              AND (CAST(:department AS integer) IS NULL OR {hr_scope.department(True)}=:department)
              AND ({hr_scope.episode_visibility(True, use_personnel_alias=True)})
              AND ({hr_scope.AUDITED_DEPARTMENTS_VISIBLE})
              AND (CAST(:before AS integer) IS NULL OR r.id<:before)
        )
        SELECT * FROM scoped WHERE (:status='all' OR status=:status)
          AND (:view='all' OR (:view='mine' AND mine) OR (:view='review' AND NOT mine AND status='pending'))
        ORDER BY id DESC LIMIT 21
    """, actor=actor.id, department=department_id, day=hr_scope.today(db),
                    status=status, view=view, before=before).all()
    return {"records": rows[:20], "next_cursor": rows[19].id if len(rows)>20 else None}


@router.get("/personnel/{record_id}", response_model=Details)
def read_personnel(record_id: Positive, db: Db, actor: Reader):
    ready(db)
    return details(db, actor.id, record_id)


@router.post("/personnel", status_code=201, response_model=Details)
def create_personnel(payload: CreatePersonnel, db: Db, actor: Writer):
    ready(db)
    lock_scope(db, actor.id, payload.department_id, Permission.HR_PERSONNEL_WRITE)
    check_references(db, payload.department_id, payload.unit_id, payload.job_title_id)
    if payload.intake_reference is None and not db.scalar(text(
        "SELECT to_regclass('public.hr_intake_reference_reservations') IS NOT NULL"
    )):
        raise HTTPException(503, "Automatic intake references require migration 020. Contact your administrator.")
    if payload.official_identity is not None:
        identity.require_schema(db)
    values = payload.model_dump(exclude={"official_identity"})
    row = write(db, """
        INSERT INTO hr_personnel(department_id,intake_reference,prospect_name,unit_id,job_title_id)
        VALUES (:department_id,:intake_reference,:prospect_name,:unit_id,:job_title_id) RETURNING id
    """, values, "hr_personnel_department_id_intake_reference_key", "hr_intake_reference_reservations_pkey")
    audit(db, actor.id, "personnel.create", list(values), personnel=row.id)
    if payload.official_identity is not None:
        identity.save_revision(db, row.id, actor.id, payload.official_identity)
    saved = details(db, actor.id, row.id)
    db.commit()
    return saved


def identity_record(db, actor, record_id, *, permission=None, version=None):
    ready(db)
    if permission is not None:
        lock_actor(db, actor.id, permission)
    person = personnel_scope(db, actor.id, record_id, lock=permission is not None)
    if person.intake_reference is None:
        raise HTTPException(404, "Record not found.")
    if permission is not None:
        lock_scope(db, actor.id, person.department_id, permission)
        lock_scope(db, actor.id, person.intake_department_id, permission)
        if person.employee_id == actor.id:
            raise HTTPException(403, "You cannot change your own official identity.")
        if person.version != version:
            raise HTTPException(409, "Record changed. Reload and try again.")
    elif not db.scalar(text("""
        SELECT 1 FROM hr_scope_grants WHERE actor_id=:actor AND department_id=:department FOR SHARE
    """), dict(actor=actor.id, department=person.intake_department_id)):
        raise HTTPException(404, "Record not found.")
    identity.require_schema(db)
    return person


def identity_page(db, person, *, before=None, limit=20):
    records = identity.revisions(db, person.id, before=before, limit=limit + 1)
    latest = identity.revisions(db, person.id) if before is not None else records
    current = latest[0] if latest else None
    evidence = identity.latest_evidence(db, person.id, current.id) if current is not None else None
    return identity.OfficialIdentityPage(
        version=person.version, current=dict(current) if current else None,
        evidence=dict(evidence) if evidence else None, revisions=[dict(row) for row in records[:limit]],
        next_cursor=records[limit - 1].id if len(records) > limit else None,
    )


@router.get("/personnel/{record_id}/official-identity", response_model=identity.OfficialIdentityPage)
def read_official_identity(record_id: Positive, db: Db, actor: Reader,
                           before: Annotated[int, Query(gt=0)] | None = None,
                           limit: Annotated[int, Query(ge=1, le=50)] = 20):
    return identity_page(db, identity_record(db, actor, record_id), before=before, limit=limit)


@router.put("/personnel/{record_id}/official-identity", response_model=identity.OfficialIdentityPage)
def update_official_identity(record_id: Positive, payload: UpdateOfficialIdentity, db: Db, actor: Writer):
    person = identity_record(db, actor, record_id, permission=Permission.HR_PERSONNEL_WRITE, version=payload.version)
    apply_official_identity(db, person, actor.id, payload.identity)
    page = identity_page(db, personnel_scope(db, actor.id, record_id))
    db.commit()
    return page


def apply_official_identity(db, person, actor_id, proposed):
    """Append a material revision in the caller's transaction."""
    current = identity.revisions(db, person.id)
    previous = current[0] if current else None
    if previous is not None and all(previous[field] == value for field, value in proposed.model_dump().items()):
        return
    identity.save_revision(db, person.id, actor_id, proposed, previous.id if previous else None)
    identity.invalidate_handoff_evidence(db, person.id, actor_id)
    audit(db, actor_id, "personnel.update", ["official_identity"], personnel=person.id)


@router.post("/personnel/{record_id}/official-identity/verification", response_model=identity.OfficialIdentityPage)
def verify_official_identity(record_id: Positive, payload: ReviewOfficialIdentity, db: Db, actor: IdentityReviewer):
    person = identity_record(db, actor, record_id, permission=Permission.HR_ONBOARDING_VERIFY, version=payload.version)
    current = identity.revisions(db, person.id)
    if not current or current[0].id != payload.revision_id:
        raise HTTPException(409, "Identity revision changed. Reload and review it again.")
    db.execute(text("""
        INSERT INTO hr_official_identity_evidence(personnel_id, revision_id, method, outcome, reviewed_by)
        VALUES (:person, :revision_id, :method, :outcome, :actor)
    """), dict(person=person.id, actor=actor.id, **payload.model_dump(exclude={"version"})))
    identity.invalidate_handoff_evidence(db, person.id, actor.id)
    person = personnel_scope(db, actor.id, record_id)
    audit(db, actor.id, "personnel.update", ["official_identity_verification"], personnel=person.id)
    page = identity_page(db, person)
    db.commit()
    return page


@router.patch("/personnel/{record_id}", response_model=Details)
def update_personnel(record_id: Positive, payload: UpdatePersonnel, db: Db, actor: Writer):
    ready(db)
    lock_actor(db, actor.id, Permission.HR_PERSONNEL_WRITE)
    current = personnel_scope(db, actor.id, record_id, lock=True)
    lock_scope(db, actor.id, current.department_id, Permission.HR_PERSONNEL_WRITE)
    if current.placement_managed:
        raise HTTPException(409, "Use the employment workflow to change placement.")
    if current.employee_id == actor.id:
        raise HTTPException(403, "You cannot edit your own personnel record.")
    if current.version != payload.version:
        raise HTTPException(409, "Record changed. Reload and try again.")
    values = payload.model_dump(exclude={"version"})
    changed = [key for key, value in values.items() if value != current[key]]
    if changed:
        check_references(db, current.department_id,
                         payload.unit_id if "unit_id" in changed else None,
                         payload.job_title_id if "job_title_id" in changed else None)
        db.execute(text("""
            UPDATE hr_personnel SET unit_id=:unit_id, job_title_id=:job_title_id, version=version+1 WHERE id=:id
        """), {"id": record_id, **values})
        audit(db, actor.id, "personnel.update", changed, personnel=record_id)
    saved = details(db, actor.id, record_id)
    db.commit()
    return saved


@router.get("/organization", response_model=Organization)
def organization(db: Db, actor: Reader):
    ready(db)
    departments = mappings(db, f"""
        SELECT id, name FROM departments WHERE id IN ({SCOPED}) ORDER BY name, id
    """, actor=actor.id).all()
    titles = mappings(db, "SELECT id, title AS name FROM job_titles WHERE is_active ORDER BY title, id").all() if departments else []
    return Organization(departments=departments, titles=titles)


@router.get("/organization/units", response_model=Units)
def list_units(db: Db, actor: Reader, department_id: Positive,
               cursor: Annotated[int, Query(ge=0, le=2147483647)] = 0,
               limit: Annotated[int, Query(ge=1, le=50)] = 20):
    ready(db)
    rows = mappings(db, f"""
        SELECT id, name, department_id, is_active, version FROM hr_org_units
        WHERE department_id=:department AND department_id IN ({SCOPED}) AND id>:cursor ORDER BY id LIMIT :limit
    """, actor=actor.id, department=department_id, cursor=cursor, limit=limit + 1).all()
    return Units(records=rows[:limit], next_cursor=rows[limit - 1].id if len(rows) > limit else None)


@router.post("/organization/units", status_code=201, response_model=Unit)
def create_unit(payload: CreateUnit, db: Db, actor: OrgWriter):
    ready(db)
    lock_scope(db, actor.id, payload.department_id, Permission.HR_ORGANIZATION_WRITE)
    row = write(db, """
        INSERT INTO hr_org_units(department_id,name) VALUES (:department_id,:name)
        RETURNING id,name,department_id,is_active,version
    """, payload.model_dump(), "hr_org_unit_name")
    audit(db, actor.id, "unit.create", ["department_id", "name"], unit=row.id)
    db.commit()
    return row


@router.patch("/organization/units/{unit_id}", response_model=Unit)
def update_unit(unit_id: Positive, payload: UpdateUnit, db: Db, actor: OrgWriter):
    ready(db)
    current = scoped_record(db, "hr_org_units", unit_id, actor.id)
    lock_scope(db, actor.id, current.department_id, Permission.HR_ORGANIZATION_WRITE)
    current = scoped_record(db, "hr_org_units", unit_id, actor.id, lock=True)
    if current.version != payload.version:
        raise HTTPException(409, "Unit changed. Reload and try again.")
    values = payload.model_dump(exclude={"version"})
    changed = [key for key, value in values.items() if value != current[key]]
    row = current
    if changed:
        row = write(db, """
            UPDATE hr_org_units SET name=:name,is_active=:is_active,version=version+1
            WHERE id=:id RETURNING id,name,department_id,is_active,version
        """, {"id": unit_id, **values}, "hr_org_unit_name")
        audit(db, actor.id, "unit.update", changed, unit=unit_id)
    db.commit()
    return row
