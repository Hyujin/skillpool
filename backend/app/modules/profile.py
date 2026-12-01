"""Employee-owned personal details, separate from account and HR administration."""

import re
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.authorization import Permission
from app.modules.auth.router import INACTIVE_ACCOUNT, require_permission, get_db
from app.shared.models import Employee

router = APIRouter(prefix="/employees/me/profile", tags=["Employee profile"])

PROFILE_COLUMNS = {
    "phone_number": "mobile_number",
    "city": "city_municipality",
    "province": "province",
    "country": "country",
    "residential_address": "address_line1",
    "professional_summary": "professional_summary",
}


class ProfilePatch(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)

    full_name: Annotated[str, Field(min_length=1, max_length=150, pattern=r"^[^\x00-\x1f\x7f]+$")] | None = None
    phone_number: Annotated[str, Field(max_length=40)] | None = None
    city: Annotated[str, Field(max_length=120, pattern=r"^[^\x00-\x1f\x7f]*$")] | None = None
    province: Annotated[str, Field(max_length=120, pattern=r"^[^\x00-\x1f\x7f]*$")] | None = None
    country: Annotated[str, Field(max_length=80, pattern=r"^[^\x00-\x1f\x7f]*$")] | None = None
    residential_address: Annotated[str, Field(max_length=255, pattern=r"^[^\x00-\x08\x0b\x0c\x0e-\x1f\x7f]*$")] | None = None
    professional_summary: Annotated[str, Field(max_length=2000, pattern=r"^[^\x00-\x08\x0b\x0c\x0e-\x1f\x7f]*$")] | None = None

    @field_validator("full_name")
    @classmethod
    def required_name(cls, value):
        if value is None:
            raise ValueError("Full name is required.")
        return value

    @field_validator(*PROFILE_COLUMNS)
    @classmethod
    def normalize_optional(cls, value):
        return value or None

    @field_validator("phone_number")
    @classmethod
    def international_phone(cls, value):
        if value and (not re.fullmatch(r"\+?[\d ().-]+", value)
                      or not 7 <= sum(character.isdecimal() for character in value) <= 15):
            raise ValueError("Enter a phone number with 7 to 15 digits and optional international prefix.")
        return value


class PersonalProfile(BaseModel):
    full_name: str
    work_email: str
    phone_number: str | None
    city: str | None
    province: str | None
    country: str | None
    residential_address: str | None
    professional_summary: str | None


def require_profile_schema(db: Session):
    ready = db.scalar(text("""
        SELECT EXISTS (
            SELECT 1 FROM information_schema.columns
            WHERE table_schema='public' AND table_name='employee_profiles'
              AND column_name='professional_summary'
        )
    """))
    if not ready:
        raise HTTPException(503, "Personal details require database migration 015. Contact your administrator.")


def read_profile(db: Session, employee_id: int):
    columns = ", ".join(f"p.{column} AS {field}" for field, column in PROFILE_COLUMNS.items())
    return db.execute(text(f"""
        SELECT e.full_name, e.email AS work_email, {columns}
        FROM employees e LEFT JOIN employee_profiles p ON p.employee_id=e.id
        WHERE e.id=:employee_id
    """), {"employee_id": employee_id}).mappings().one()


@router.get("", response_model=PersonalProfile)
def get_profile(response: Response, db: Session = Depends(get_db),
                employee: Employee = Depends(require_permission(Permission.PROFILE_READ))):
    response.headers["Cache-Control"] = "no-store"
    require_profile_schema(db)
    return read_profile(db, employee.id)


@router.patch("", response_model=PersonalProfile)
def update_profile(payload: ProfilePatch, response: Response, db: Session = Depends(get_db),
                   employee: Employee = Depends(require_permission(Permission.PROFILE_WRITE))):
    response.headers["Cache-Control"] = "no-store"
    require_profile_schema(db)
    active = db.scalar(text("SELECT is_active FROM employees WHERE id=:id FOR UPDATE"), {"id": employee.id})
    if not active:
        raise HTTPException(403, INACTIVE_ACCOUNT)
    changes = payload.model_dump(exclude_unset=True)
    if "full_name" in changes:
        employee.full_name = changes.pop("full_name")
        db.flush()
    if changes:
        values = {PROFILE_COLUMNS[field]: value for field, value in changes.items()}
        columns = ", ".join(values)
        bindings = ", ".join(f":{column}" for column in values)
        setters = ", ".join(f"{column}=EXCLUDED.{column}" for column in values)
        # Omitted fields remain intact on an existing row. New rows start with no country.
        country_column = "" if "country" in values else ", country"
        country_value = "" if "country" in values else ", NULL"
        db.execute(text(f"""
            INSERT INTO employee_profiles (employee_id, {columns}{country_column})
            VALUES (:employee_id, {bindings}{country_value})
            ON CONFLICT (employee_id) DO UPDATE SET {setters}, updated_at=clock_timestamp()
        """), {"employee_id": employee.id, **values})
    saved = read_profile(db, employee.id)
    db.commit()
    return saved
