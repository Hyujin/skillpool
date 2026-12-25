"""Scoped onboarding verification and administrator account handoff."""

from datetime import date, datetime
from typing import Annotated, Literal
import unicodedata

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, EmailStr, StringConstraints, field_validator
from sqlalchemy import text
from app.modules.hr import official_identity, employment
from app.modules.employment_authority import access_available, account_access

from app.core.authorization import Permission, enforce_permission
from app.modules.auth.accounts import (
    AccountInput, PENDING_PASSWORD, SYNTHETIC_DOMAIN, email_key, provision, require_activation_schema,
)
from app.modules.auth.router import INACTIVE_ACCOUNT, require_permission
from app.modules.hr.personnel import Db, Input, Positive, PrivateRoute, ProspectName, audit, lock_actor, lock_scope, mappings, personnel_scope
from app.shared.models import Employee

router = APIRouter(tags=["HR onboarding"], route_class=PrivateRoute)
HR = Annotated[Employee, Depends(require_permission(Permission.HR_HANDOFF_MANAGE))]
Verifier = Annotated[Employee, Depends(require_permission(Permission.HR_ONBOARDING_VERIFY))]
Reviewer = Annotated[Employee, Depends(require_permission(Permission.HR_HANDOFF_REVIEW))]
Decider = Annotated[Employee, Depends(require_permission(Permission.HR_HANDOFF_DECIDE))]
Cursor = Annotated[int, Query(ge=0, le=2147483647)]
PageSize = Annotated[int, Query(ge=1, le=50)]
Reason = Literal["identity_mismatch", "account_conflict", "incomplete_details", "other_policy"]
HR_PATH = "/hr/personnel/{record_id}/onboarding"
ADMIN_PATH = "/administration/account-handoffs"
HISTORY_FIELDS = "id,state,version,reason,verification_id,submitted_at,decided_at"
ADMIN_FIELDS = """
 SELECT h.id, h.state, h.version, h.submitted_at, coalesce(p.prospect_name, employee.full_name) AS prospect_name,
        p.intake_reference,
        v.work_email, d.name AS department, v.verified_at,
        v.personnel_version=p.version AND p.employee_id IS NULL
            AND v.id=(SELECT max(latest.id) FROM hr_onboarding_verifications latest
                      WHERE latest.personnel_id=p.id) AS verification_current
 FROM hr_account_handoffs h JOIN hr_personnel p ON p.id=h.personnel_id
 LEFT JOIN employees employee ON employee.id=p.employee_id
 JOIN hr_onboarding_verifications v ON v.id=h.verification_id
 JOIN departments d ON d.id=p.department_id
"""


class Version(Input):
    version: Positive


class AccountDiscovery(Input):
    work_email: EmailStr


class AccountDiscoveryResult(BaseModel):
    state: Literal["no_match", "ambiguous", "linked", "available", "ineligible"]


class Identity(Version):
    prospect_name: ProspectName


class Verify(Version):
    work_email: EmailStr
    method: Literal["in_person", "approved_record"]
    evidence_reference: Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]{2,59}$")] | None = None
    identity_confirmed: Literal[True]

    @field_validator("work_email")
    @classmethod
    def valid_work_email(cls, value):
        key = email_key(value)
        if len(key) > 255 or key.endswith("@" + SYNTHETIC_DOMAIN):
            raise ValueError("Enter a valid work email outside the synthetic account domain.")
        return key


class Submit(Version):
    verification_id: Positive


class Link(Version):
    employee_id: Positive
    identity_confirmed: Literal[True]


class Review(Version):
    action: Literal["return", "reject"]
    reason: Reason


class Receipt(BaseModel):
    id: int


class VersionReceipt(BaseModel):
    version: int


class Decision(BaseModel):
    state: Literal["linked", "returned", "rejected", "cancelled"]


class Provisioned(Decision):
    activation_token: str


class Handoff(BaseModel):
    id: int
    state: Literal["pending", "returned", "rejected", "cancelled", "linked"]
    version: int
    reason: Reason | None
    verification_id: int
    submitted_at: datetime
    decided_at: datetime | None


class Verification(BaseModel):
    id: int
    personnel_version: int
    work_email: str
    method: str
    verified_at: datetime


class Onboarding(BaseModel):
    version: int
    prospect_name: str | None
    verified: bool
    verification: Verification | None
    handoff: Handoff | None
    account_status: Literal["no_account", "pending_activation", "active", "inactive"]
    legal_verification_required: bool = False
    access_code: str | None = None
    commencement_on: date | None = None
    scheduled_access_code: str | None = None


class HistoryPage(BaseModel):
    records: list[Handoff]
    next_cursor: int | None


class ReviewItem(BaseModel):
    id: int
    state: Literal["pending", "linked", "returned", "rejected", "cancelled"]
    version: int
    submitted_at: datetime
    prospect_name: str
    intake_reference: str
    department: str
    verification_current: bool


class QueuePage(BaseModel):
    records: list[ReviewItem]
    next_cursor: int | None


class ReviewDetails(ReviewItem):
    work_email: str
    verified_at: datetime
    match: Literal["none", "eligible", "conflict"]
    candidate_id: int | None
    match_issue: Literal["ambiguous", "already_linked", "identity_mismatch", "ineligible_account", "stale_verification"] | None = None


def ready(db):
    if not db.scalar(text("SELECT to_regclass('public.hr_account_handoffs') IS NOT NULL")):
        raise HTTPException(503, "HR onboarding requires migration 018. Contact your administrator.")


def event(db, actor, personnel, operation, handoff=None):
    db.execute(text("""
        INSERT INTO hr_onboarding_events(actor_id,personnel_id,operation,handoff_id)
        VALUES (:actor,:personnel,:operation,:handoff)
    """), dict(actor=actor, personnel=personnel, operation=operation, handoff=handoff))


def latest_verification(db, pid):
    return mappings(db, """
        SELECT id,personnel_version,work_email,method,verified_at FROM hr_onboarding_verifications
        WHERE personnel_id=:id ORDER BY id DESC LIMIT 1
    """, id=pid).one_or_none()


def expect_version(row, version):
    if row.version != version:
        raise HTTPException(409, "Record changed. Reload and try again.")


def hr_record(db, actor, record_id, permission=None):
    ready(db)
    if permission:
        lock_actor(db, actor.id, permission)
    row = personnel_scope(db, actor.id, record_id, lock=permission is not None)
    if row.intake_reference is None:
        raise HTTPException(404, "Record not found.")
    if permission:
        lock_scope(db, actor.id, row.department_id, permission)
        if row.employee_id is not None:
            raise HTTPException(409, "This personnel record already has an account.")
    return row


def page(rows, limit):
    records = [dict(row) for row in rows[:limit]]
    cursor = records[-1]["id"] if len(rows) > limit else None
    return {"records": records, "next_cursor": cursor}


def legal_verification_required(db, record_id):
    if not official_identity.available(db):
        return False
    revisions = official_identity.revisions(db, record_id)
    if not revisions:
        return False
    evidence = official_identity.latest_evidence(db, record_id, revisions[0].id)
    return evidence is None or evidence.outcome != "verified"


@router.get(HR_PATH, response_model=Onboarding)
def onboarding(record_id: Positive, db: Db, actor: HR):
    row = hr_record(db, actor, record_id)
    verification = latest_verification(db, record_id)
    handoff = mappings(db, f"""
        SELECT {HISTORY_FIELDS} FROM hr_account_handoffs WHERE personnel_id=:id ORDER BY id DESC LIMIT 1
    """, id=record_id).one_or_none()
    account_status = "no_account"
    if row.employee_id:
        account_status = db.scalar(text("""
            SELECT CASE WHEN hashed_password=:pending THEN 'pending_activation'
                        WHEN is_active THEN 'active' ELSE 'inactive' END
            FROM employees WHERE id=:id
        """), {"id": row.employee_id, "pending": PENDING_PASSWORD})
    access_code = scheduled_code = commencement = None
    if access_available(db):
        summary = employment.employment(record_id, db, actor)
        if summary.status == "scheduled" and summary.episode:
            commencement = summary.episode.starts_on
        if row.employee_id:
            account = db.get(Employee, row.employee_id)
            access_code = account_access(db, account).code
            if commencement:
                scheduled_code = account_access(db, account, commencement).code
    return {"version": row.version, "prospect_name": row.prospect_name,
            "legal_verification_required": legal_verification_required(db, record_id), "access_code": access_code,
            "commencement_on": commencement, "scheduled_access_code": scheduled_code,
            "verification": dict(verification) if verification else None,
            "verified": bool(verification and (row.employee_id or verification.personnel_version == row.version)),
            "handoff": dict(handoff) if handoff else None, "account_status": account_status}


@router.get(HR_PATH + "/history", response_model=HistoryPage)
def history(record_id: Positive, db: Db, actor: HR, before: Positive | None = None, limit: PageSize = 20):
    hr_record(db, actor, record_id)
    rows = mappings(db, f"""
        SELECT {HISTORY_FIELDS} FROM hr_account_handoffs
        WHERE personnel_id=:id AND (CAST(:before AS integer) IS NULL OR id<:before)
        ORDER BY id DESC LIMIT :limit
    """, id=record_id, before=before, limit=limit + 1).all()
    return page(rows, limit)


@router.patch(HR_PATH + "/identity", response_model=VersionReceipt)
def correct_identity(record_id: Positive, payload: Identity, db: Db, actor: Verifier):
    row = hr_record(db, actor, record_id, Permission.HR_ONBOARDING_VERIFY)
    expect_version(row, payload.version)
    if payload.prospect_name != row.prospect_name:
        db.execute(text("""
            UPDATE hr_personnel SET prospect_name=:name,version=version+1 WHERE id=:id
        """), {"id": record_id, "name": payload.prospect_name})
        audit(db, actor.id, "personnel.update", ["prospect_name"], personnel=record_id)
        if latest_verification(db, record_id):
            event(db, actor.id, record_id, "verification_invalidated")
    db.commit()
    return {"version": row.version + int(payload.prospect_name != row.prospect_name)}


@router.post(HR_PATH + "/verification", status_code=201, response_model=Receipt)
def verify_identity(record_id: Positive, payload: Verify, db: Db, actor: Verifier):
    row = hr_record(db, actor, record_id, Permission.HR_ONBOARDING_VERIFY)
    expect_version(row, payload.version)
    if legal_verification_required(db, record_id):
        raise HTTPException(409, "Verify the current official legal identity first.")
    if payload.method == "approved_record" and not payload.evidence_reference:
        raise HTTPException(422, "An opaque evidence reference is required for this method.")
    if latest_verification(db, record_id):
        event(db, actor.id, record_id, "verification_invalidated")
    verification = mappings(db, """
        INSERT INTO hr_onboarding_verifications(personnel_id,personnel_version,work_email,method,evidence_reference,verified_by)
        VALUES (:personnel,:version,:work_email,:method,:evidence_reference,:actor) RETURNING id
    """, personnel=record_id, actor=actor.id,
        **payload.model_dump(exclude={"identity_confirmed"})).one()
    event(db, actor.id, record_id, "verified")
    db.commit()
    return {"id": verification.id}


@router.post(HR_PATH + "/handoffs", status_code=201, response_model=Receipt)
def submit(record_id: Positive, payload: Submit, db: Db, actor: HR):
    row = hr_record(db, actor, record_id, Permission.HR_HANDOFF_MANAGE)
    expect_version(row, payload.version)
    verification = latest_verification(db, record_id)
    if not verification or verification.id != payload.verification_id or verification.personnel_version != row.version:
        raise HTTPException(409, "Verify the current identity before submitting.")
    prior = mappings(db, """
        SELECT state,verification_id FROM hr_account_handoffs WHERE personnel_id=:id ORDER BY id DESC LIMIT 1
    """, id=record_id).one_or_none()
    if prior and (prior.state not in {"returned", "cancelled"} or
                  (prior.state == "returned" and prior.verification_id == verification.id)):
        raise HTTPException(409, "A new handoff requires an eligible state and renewed verification after return.")
    handoff_id = db.scalar(text("""
        INSERT INTO hr_account_handoffs(personnel_id,verification_id,submitted_by)
        VALUES (:personnel,:verification,:actor) RETURNING id
    """), dict(personnel=record_id, verification=verification.id, actor=actor.id))
    event(db, actor.id, record_id, "resubmitted" if prior else "submitted", handoff_id)
    db.commit()
    return {"id": handoff_id}


def decide_state(db, handoff, actor, state, reason=None):
    db.execute(text("""
        UPDATE hr_account_handoffs SET state=:state,version=version+1,reason=:reason,
          decided_by=:actor,decided_at=clock_timestamp() WHERE id=:id
    """), dict(id=handoff.id, actor=actor, state=state, reason=reason))


def pending(db, record_id, handoff_id, version):
    row = mappings(db, """
        SELECT * FROM hr_account_handoffs WHERE id=:id AND personnel_id=:personnel FOR UPDATE
    """, id=handoff_id, personnel=record_id).one_or_none()
    if row is None:
        raise HTTPException(404, "Handoff not found.")
    expect_version(row, version)
    if row.state != "pending":
        raise HTTPException(409, "This handoff is no longer pending.")
    return row


@router.post(HR_PATH + "/handoffs/{handoff_id}/cancel", response_model=Decision)
def cancel(record_id: Positive, handoff_id: Positive, payload: Version, db: Db, actor: HR):
    hr_record(db, actor, record_id, Permission.HR_HANDOFF_MANAGE)
    row = pending(db, record_id, handoff_id, payload.version)
    decide_state(db, row, actor.id, "cancelled")
    event(db, actor.id, record_id, "cancelled", row.id)
    db.commit()
    return {"state": "cancelled"}


@router.get(ADMIN_PATH, response_model=QueuePage)
def queue(db: Db, actor: Reviewer, cursor: Cursor = 0, limit: PageSize = 20, completed: bool = False):
    ready(db)
    rows = mappings(db, ADMIN_FIELDS + """
        WHERE (CASE WHEN :completed THEN h.state<>'pending' ELSE h.state='pending' END)
          AND h.id>:cursor ORDER BY h.id LIMIT :limit
    """, cursor=cursor, limit=limit + 1, completed=completed).all()
    return page(rows, limit)


def normalized_name(name):
    return unicodedata.normalize("NFC", " ".join(name.split())).casefold()


def candidates(db, email):
    return mappings(db, """
        SELECT id,full_name,role,is_active, hashed_password<>:pending AS activated, EXISTS(
            SELECT 1 FROM hr_personnel WHERE employee_id=employees.id
        ) AS linked
        FROM employees WHERE lower(email)=:email ORDER BY id LIMIT 2
    """, email=email, pending=PENDING_PASSWORD).all()


def eligible(matches, name):
    return bool(matches) and match_issue(matches, name) is None


def match_issue(matches, name):
    if len(matches) > 1:
        return "ambiguous"
    if not matches:
        return None
    account = matches[0]
    if normalized_name(account.full_name) != normalized_name(name):
        return "identity_mismatch"
    if account.linked:
        return "already_linked"
    if not (account.role.lower() == "employee" and account.is_active and account.activated):
        return "ineligible_account"
    return None


@router.post(ADMIN_PATH + "/account-discovery", response_model=AccountDiscoveryResult)
def discover_account(payload: AccountDiscovery, db: Db, actor: Reviewer):
    ready(db)
    matches = candidates(db, email_key(payload.work_email))
    if not matches:
        return {"state": "no_match"}
    if len(matches) != 1:
        return {"state": "ambiguous"}
    row = matches[0]
    state = "linked" if row.linked else (
        "available" if row.role.lower() == "employee" and row.is_active and row.activated else "ineligible"
    )
    return {"state": state}


@router.get(ADMIN_PATH + "/{handoff_id}", response_model=ReviewDetails)
def admin_detail(handoff_id: Positive, db: Db, actor: Reviewer):
    ready(db)
    row = mappings(db, ADMIN_FIELDS + " WHERE h.id=:id AND h.state='pending'", id=handoff_id).one_or_none()
    if row is None:
        raise HTTPException(404, "Pending handoff not found.")
    matches = candidates(db, row.work_email) if row.verification_current else []
    issue = match_issue(matches, row.prospect_name) if row.verification_current else "stale_verification"
    match = "conflict" if issue else "eligible" if matches else "none"
    return {**row, "match": match, "match_issue": issue,
            "candidate_id": matches[0].id if match == "eligible" else None}


def admin_pending(db, actor, handoff_id, version, *, approval=False):
    ready(db)
    current = db.get(Employee, actor.id, populate_existing=True, with_for_update={"read": True})
    if not current or not current.is_active:
        raise HTTPException(403, INACTIVE_ACCOUNT)
    enforce_permission(current, Permission.HR_HANDOFF_DECIDE, detail="Permission denied")
    if approval:
        enforce_permission(current, Permission.ACCOUNT_PROVISION, detail="Account provisioning permission required.")
    personnel_id = db.scalar(text("SELECT personnel_id FROM hr_account_handoffs WHERE id=:id"), {"id": handoff_id})
    if personnel_id is None:
        raise HTTPException(404, "Handoff not found.")
    person = mappings(db, "SELECT * FROM hr_personnel WHERE id=:id FOR UPDATE", id=personnel_id).one()
    handoff = pending(db, person.id, handoff_id, version)
    verification = latest_verification(db, person.id)
    if approval and (person.employee_id is not None or not verification or verification.id != handoff.verification_id
                     or verification.personnel_version != person.version):
        raise HTTPException(409, "Identity verification is stale or the record is already linked.")
    return person, handoff, verification


@router.post(ADMIN_PATH + "/{handoff_id}/review", response_model=Decision)
def review(handoff_id: Positive, payload: Review, db: Db, actor: Decider):
    person, handoff, _ = admin_pending(db, actor, handoff_id, payload.version)
    state = "returned" if payload.action == "return" else "rejected"
    decide_state(db, handoff, actor.id, state, payload.reason)
    event(db, actor.id, person.id, state, handoff.id)
    db.commit()
    return {"state": state}


def finish(db, actor, person, handoff, employee, operation):
    db.execute(text("""
        UPDATE hr_personnel SET employee_id=:employee,prospect_name=NULL,version=version+1 WHERE id=:personnel
    """), dict(employee=employee, personnel=person.id))
    decide_state(db, handoff, actor, "linked")
    event(db, actor, person.id, operation, handoff.id)


@router.post(ADMIN_PATH + "/{handoff_id}/link", response_model=Decision)
def link(handoff_id: Positive, payload: Link, db: Db, actor: Decider):
    person, handoff, verification = admin_pending(db, actor, handoff_id, payload.version, approval=True)
    # Serialize competing HR links on the eligible employee row. Re-read after
    # acquiring the lock so a link committed during the wait cannot be missed.
    target = db.scalar(text("""
        SELECT id FROM employees WHERE id=:id AND lower(role)='employee' FOR UPDATE
    """), {"id": payload.employee_id})
    matches = candidates(db, verification.work_email)
    if not target or not eligible(matches, person.prospect_name) or matches[0].id != target:
        raise HTTPException(409, "Account identity or eligibility conflicts. Return the handoff for correction.")
    finish(db, actor.id, person, handoff, target, "linked")
    db.commit()
    return {"state": "linked"}


@router.post(ADMIN_PATH + "/{handoff_id}/provision", status_code=201, response_model=Provisioned)
def provision_employee(handoff_id: Positive, payload: Version, db: Db, actor: Decider):
    person, handoff, verification = admin_pending(db, actor, handoff_id, payload.version, approval=True)
    require_activation_schema(db)
    account = AccountInput(full_name=person.prospect_name, email=verification.work_email, role="employee")
    result = provision(db, account)
    if result is None:
        raise HTTPException(409, "An account already uses the verified work email. Review the identity match.")
    finish(db, actor.id, person, handoff, result["id"], "provisioned")
    db.commit()
    return {"state": "linked", "activation_token": result["activation_token"]}
