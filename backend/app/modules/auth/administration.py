"""Administrator-only provisioning, bulk import, and synthetic fixture exports."""

from typing import Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, Response
from fastapi.responses import PlainTextResponse
from sqlalchemy import func, or_, select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.modules.auth.accounts import (
    CreateAccount, PENDING_PASSWORD, SYNTHETIC_DOMAIN, add_synthetic_facts, email_key,
    issue_activation, provision, require_activation_schema,
)
from app.modules.auth.imports import (
    CONFIRMATION_LENGTH, HEADERS, MAX_BYTES, csv_document, development_enabled, enforce_approval,
    ensure_synthetic_titles, inspect_rows,
    issue_confirmation, synthetic_document, synthetic_facts, verify_confirmation,
)
from app.core.authorization import Permission
from app.modules.auth.router import get_db, require_permission
from app.shared.models import Employee, Skill

router = APIRouter(prefix="/administration/accounts", tags=["Account administration"])

require_account_directory = require_permission(Permission.ACCOUNT_DIRECTORY, detail="Administrator access required")
require_account_provisioning = require_permission(Permission.ACCOUNT_PROVISION, detail="Administrator access required")


@router.get("")
def list_accounts(response: Response, q: str = Query("", max_length=150),
                  after: int = Query(0, ge=0, le=2147483647),
                  limit: int = Query(25, ge=1, le=100),
                  page: int | None = Query(None, ge=1, le=2147483647),
                  db: Session = Depends(get_db), _: Employee = Depends(require_account_directory)):
    response.headers["Cache-Control"] = "no-store"
    query = select(Employee.id, Employee.full_name, Employee.email, Employee.role, Employee.is_active,
                   (Employee.hashed_password == PENDING_PASSWORD).label("pending_activation"))
    match = or_(
        Employee.full_name.icontains(q, autoescape=True), Employee.email.icontains(q, autoescape=True),
    )
    query = query.where(match).order_by(Employee.id)
    if page is not None:
        total = db.scalar(select(func.count()).select_from(Employee).where(match))
        page = min(page, max(1, (total + limit - 1) // limit))
        accounts = db.execute(query.offset((page - 1) * limit).limit(limit)).mappings().all()
        return {"accounts": [dict(row) for row in accounts], "page": page, "total": total,
                "synthetic_enabled": development_enabled()}
    accounts = db.execute(query.where(Employee.id > after).limit(limit + 1)).mappings().all()
    return {"accounts": [dict(row) for row in accounts[:limit]],
            "next_after": accounts[limit - 1]["id"] if len(accounts) > limit else None,
            "synthetic_enabled": development_enabled()}


@router.post("", status_code=201)
def create_account(payload: CreateAccount, response: Response,
                   db: Session = Depends(get_db), _: Employee = Depends(require_account_provisioning)):
    require_activation_schema(db)
    if payload.role == "admin" and not payload.confirm_administrator:
        raise HTTPException(422, "Explicitly confirm administrator provisioning.")
    if email_key(payload.email).endswith("@" + SYNTHETIC_DOMAIN):
        raise HTTPException(422, "Use the development synthetic import workflow for this domain.")
    result = provision(db, payload)
    if result is None:
        raise HTTPException(409, "An account with this email already exists.")
    db.commit()
    response.headers["Cache-Control"] = "no-store"
    return result


@router.post("/{employee_id:int}/activation")
def renew_activation(employee_id: int, response: Response,
                     db: Session = Depends(get_db), _: Employee = Depends(require_account_provisioning)):
    require_activation_schema(db)
    employee = db.scalar(select(Employee).where(Employee.id == employee_id).with_for_update())
    if not employee or employee.hashed_password != PENDING_PASSWORD:
        raise HTTPException(404, "Pending account not found.")
    pending = db.execute(text("SELECT activate_account FROM account_activations WHERE employee_id=:id"),
                         {"id": employee_id}).first()
    if pending is None:
        raise HTTPException(409, "The account has no activation record.")
    token = issue_activation(db, employee_id, active=pending.activate_account)
    db.commit()
    response.headers["Cache-Control"] = "no-store"
    return {"id": employee_id, "email": employee.email, "activation_token": token}


def download(content, filename):
    return PlainTextResponse(content, media_type="text/csv", headers={
        "Content-Disposition": f'attachment; filename="{filename}"', "Cache-Control": "no-store",
    })


@router.get("/import/template")
def import_template(_: Employee = Depends(require_account_provisioning)):
    return download(csv_document([HEADERS, ("Example Employee", "example@example.com", "employee", "true")]),
                    "skillpool-accounts-template.csv")


@router.get("/synthetic")
def synthetic_file(count: int = 100, _: Employee = Depends(require_account_provisioning)):
    if not development_enabled():
        raise HTTPException(403, "Synthetic generation is restricted to local development.")
    if count not in {100, 250, 500}:
        raise HTTPException(422, "Choose 100, 250, or 500 accounts.")
    return download(synthetic_document(count), "skillpool-synthetic-accounts.csv")


async def read_file(request):
    raw = bytearray()
    async for chunk in request.stream():
        if len(raw) + len(chunk) > MAX_BYTES:
            raise HTTPException(413, "Import files must be at most 2 MiB.")
        raw.extend(chunk)
    return bytes(raw)


def validation_summary(results):
    return {status: sum(row["status"] == status for row in results) for status in ("valid", "invalid", "conflict")}


@router.post("/import/preview")
async def preview_import(request: Request, response: Response, format: Literal["csv", "xlsx"],
                         db: Session = Depends(get_db), actor: Employee = Depends(require_account_provisioning)):
    raw = await read_file(request)

    def inspect():
        inspected = inspect_rows(db, format, raw)
        results = [result for result, _ in inspected]
        return {"rows": results, "counts": validation_summary(results),
                "confirmation": issue_confirmation(format, raw, actor.id, inspected)}

    response.headers["Cache-Control"] = "no-store"
    return await run_in_threadpool(inspect)


@router.post("/import/confirm")
async def confirm_import(request: Request, response: Response, format: Literal["csv", "xlsx"],
                         confirmation: str = Header(max_length=CONFIRMATION_LENGTH, alias="X-Import-Confirmation"),
                         db: Session = Depends(get_db), actor: Employee = Depends(require_account_provisioning)):
    raw = await read_file(request)

    def execute():
        positions, digest = verify_confirmation(format, raw, actor.id, confirmation)
        require_activation_schema(db)
        results = inspect_rows(db, format, raw)
        enforce_approval(results, positions, digest)
        valid = sorted(((row, account) for row, account in results if row["status"] == "valid"),
                       key=lambda item: item[0]["email"])
        if any(row["email"].endswith("@" + SYNTHETIC_DOMAIN) for row, _ in valid):
            ensure_synthetic_titles(db)
            skill_ids = db.scalars(select(Skill.id).order_by(Skill.id)).all()
            if not skill_ids:
                db.execute(text("""
                    INSERT INTO skills(name,category) VALUES
                      ('Python','Backend Development'),('TypeScript','Frontend Development'),
                      ('SQL','Databases'),('Test automation','Quality Engineering')
                    ON CONFLICT(name) DO NOTHING
                """))
                skill_ids = db.scalars(select(Skill.id).order_by(Skill.id)).all()
        else:
            skill_ids = []
        activations = []
        for row, account in valid:
            created = provision(db, account)
            if not created:
                row.update(status="conflict", message="An account with this email already exists.")
                continue
            if row["email"].endswith("@" + SYNTHETIC_DOMAIN):
                add_synthetic_facts(db, created["id"], synthetic_facts(row["email"], skill_ids))
            activations.append(created)
            row.update(status="created", message="")
        db.commit()
        report = [row for row, _ in results]
        return {"rows": report, "created": len(activations), "skipped": len(report) - len(activations),
                "counts": validation_summary(report), "activations": activations}

    response.headers["Cache-Control"] = "no-store"
    try:
        return await run_in_threadpool(execute)
    except SQLAlchemyError:
        db.rollback()
        raise HTTPException(503, "The import could not be saved. Preview the file again before retrying.") from None
