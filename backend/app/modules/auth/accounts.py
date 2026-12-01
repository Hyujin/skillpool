"""Shared account provisioning and one-time credential establishment."""

from datetime import date
from hashlib import sha256
from secrets import token_urlsafe
from typing import Annotated, Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, EmailStr, Field, StrictBool, StringConstraints, field_validator
from sqlalchemy import func, select, text
from sqlalchemy.dialects.postgresql import insert

from app.shared.models import Employee

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=150,
                                         pattern=r"^[^\x00-\x1f\x7f]+$")]
Password = Annotated[str, Field(min_length=12, max_length=128)]
Role = Literal["employee", "manager", "admin", "hr"]
SYNTHETIC_DOMAIN = "synthetic.skillpool.example.com"
PENDING_PASSWORD = "!activation_required"


class AccountInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    full_name: Name
    email: EmailStr
    role: Role = "employee"
    is_active: StrictBool = True

    @field_validator("email")
    @classmethod
    def validate_email_length(cls, value):
        if len(email_key(value)) > 255:
            raise ValueError("Email must be at most 255 characters.")
        return value


class CreateAccount(AccountInput):
    confirm_administrator: StrictBool = False


class ActivateAccount(BaseModel):
    model_config = ConfigDict(extra="forbid")
    token: Annotated[str, Field(pattern=r"^sp_[A-Za-z0-9_-]{43}$")]
    password: Password


def email_key(email):
    return str(email).lower()


def existing_account(db, email):
    return db.scalar(select(Employee).where(func.lower(Employee.email) == email).limit(1))


def insert_account(db, account, hashed_password, *, active):
    email = email_key(account.email)
    if existing_account(db, email):
        return None
    return db.execute(insert(Employee).values(
        email=email, full_name=account.full_name, role=account.role, is_active=active,
        hashed_password=hashed_password,
    ).on_conflict_do_nothing(index_elements=[Employee.email]).returning(Employee)).scalar_one_or_none()


def require_activation_schema(db):
    if not db.scalar(text("SELECT to_regclass('public.account_activations') IS NOT NULL")):
        raise HTTPException(503, "Account activation requires database migration 013.")


def digest_token(token):
    return sha256(token.encode("ascii")).hexdigest()


def issue_activation(db, employee_id, *, active):
    token = "sp_" + token_urlsafe(32)
    db.execute(text("""
        INSERT INTO account_activations(employee_id,token_digest,expires_at,activate_account)
        VALUES (:id,:digest,clock_timestamp()+interval '48 hours',:active)
        ON CONFLICT(employee_id) DO UPDATE SET token_digest=excluded.token_digest,
            expires_at=excluded.expires_at,activate_account=excluded.activate_account
    """), {"id": employee_id, "digest": digest_token(token), "active": active})
    return token


def provision(db, account):
    employee = insert_account(db, account, PENDING_PASSWORD, active=False)
    if employee is None:
        return None
    token = issue_activation(db, employee.id, active=account.is_active)
    return {"id": employee.id, "email": employee.email, "activation_token": token}


def activate(db, payload, hash_password):
    require_activation_schema(db)
    token = digest_token(payload.token)
    employee_id = db.scalar(text("""
        SELECT employee_id FROM account_activations WHERE token_digest=:token AND expires_at>clock_timestamp()
    """), {"token": token})
    employee = db.scalar(select(Employee).where(Employee.id == employee_id).with_for_update()) if employee_id else None
    if employee is None or employee.hashed_password != PENDING_PASSWORD:
        raise HTTPException(400, "Activation code is invalid or expired.")
    grant = db.execute(text("""
        DELETE FROM account_activations WHERE employee_id=:id AND token_digest=:token
          AND expires_at>clock_timestamp() RETURNING activate_account
    """), {"id": employee.id, "token": token}).first()
    if grant is None:
        raise HTTPException(400, "Activation code is invalid or expired.")
    employee.hashed_password = hash_password(payload.password)
    employee.is_active = grant.activate_account
    db.commit()


def add_synthetic_facts(db, employee_id, facts):
    title_id = db.scalar(text("SELECT id FROM job_titles WHERE title=:title"), {"title": facts["job_title"]})
    db.execute(text("""
        INSERT INTO employee_employment(employee_id,hire_date,job_title_id,seniority,employment_type,work_arrangement)
        VALUES (:id,:hire,:title,:seniority,'REGULAR',:arrangement)
    """), {"id": employee_id, "hire": date.fromisoformat(facts["hire_date"]), "title": title_id,
           "seniority": facts["seniority"], "arrangement": facts["work_arrangement"]})
    db.execute(text("""
        INSERT INTO employee_availability(employee_id,availability_status,capacity_percent) VALUES (:id,'BENCH',100)
    """), {"id": employee_id})
    if facts["skill_id"] is not None:
        db.execute(text("""
            INSERT INTO employee_skills(employee_id,skill_id,proficiency,years_experience)
            VALUES (:id,:skill,:proficiency,:experience)
        """), {"id": employee_id, "skill": facts["skill_id"], "proficiency": facts["proficiency"],
               "experience": facts["experience"]})
