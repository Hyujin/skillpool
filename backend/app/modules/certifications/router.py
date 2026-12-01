
"""
Module: certifications.py
Project: SkillPool
Description: Authenticated employee certifications API.
Revision History:
    2026-11-11 | Initial creation | Add certifications CRUD endpoints | Eugene Cortes
"""

from fastapi import APIRouter, Depends, HTTPException, status, Path
from sqlalchemy import select
from sqlalchemy.orm import Session
from pydantic import ValidationError

from app.core.authorization import Permission
from app.modules.auth.router import get_db, require_permission
from app.shared.models import Certification, Employee
from app.shared.schemas import (
    CertificationCreate,
    CertificationUpdate,
    CertificationResponse,
)


# [START] CERT-001: Configure certifications router
router = APIRouter(
    prefix="/certifications",
    tags=["Certifications"],
)
# [END] CERT-001


# [START] CERT-002: Retrieve authenticated employee certifications
@router.get("/me", response_model=list[CertificationResponse])
def get_my_certifications(
    db: Session = Depends(get_db),
    current_employee: Employee = Depends(require_permission(Permission.QUALIFICATIONS_MANAGE)),
):
    """Retrieve certifications belonging to the authenticated employee."""
    return db.scalars(
        select(Certification)
        .where(Certification.employee_id == current_employee.id)
        .order_by(Certification.issue_date.desc(), Certification.id.desc())
    ).all()
# [END] CERT-002


# [START] CERT-003: Add employee certification
@router.post(
    "/me",
    response_model=CertificationResponse,
    status_code=status.HTTP_201_CREATED,
)
def add_my_certification(
    data: CertificationCreate,
    db: Session = Depends(get_db),
    current_employee: Employee = Depends(require_permission(Permission.QUALIFICATIONS_MANAGE)),
):
    """Add a certification to the authenticated employee's profile."""

    certification = Certification(
        employee_id=current_employee.id,
        **data.model_dump(),
    )

    db.add(certification)
    db.commit()
    db.refresh(certification)

    return certification
# [END] CERT-003


# [START] CERT-004: Update employee certification
@router.patch(
    "/me/{certification_id}",
    response_model=CertificationResponse,
)
def update_my_certification(
    data: CertificationUpdate,
    certification_id: int = Path(ge=1, le=2147483647),
    db: Session = Depends(get_db),
    current_employee: Employee = Depends(require_permission(Permission.QUALIFICATIONS_MANAGE)),
):
    """Update a certification owned by the authenticated employee."""

    updates = data.model_dump(exclude_unset=True)

    if not updates:
        raise HTTPException(
            status_code=422,
            detail="Provide at least one field to update",
        )

    certification = db.scalar(
        select(Certification).where(
            Certification.id == certification_id,
            Certification.employee_id == current_employee.id,
        )
    )

    if certification is None:
        raise HTTPException(
            status_code=404,
            detail="Employee certification not found",
        )

    # Validate the complete resulting record, including unchanged dates.
    updated_values = {
        "title": certification.title,
        "issuing_organization": certification.issuing_organization,
        "issue_date": certification.issue_date,
        "expiration_date": certification.expiration_date,
        "credential_id": certification.credential_id,
        "credential_url": certification.credential_url,
    }
    updated_values.update(updates)

    try:
        validated = CertificationCreate.model_validate(updated_values)

    except ValidationError as exc:
        raise HTTPException(
            status_code=422,
            detail=[
                {
                    "type": error["type"],
                    "loc": ["body", *error["loc"]],
                    "msg": error["msg"],
                }
                for error in exc.errors()
            ],
        ) from exc

    for field in updates:
        setattr(certification, field, getattr(validated, field))

    db.commit()
    db.refresh(certification)

    return certification
# [END] CERT-004


# [START] CERT-005: Delete employee certification
@router.delete(
    "/me/{certification_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def delete_my_certification(
    certification_id: int = Path(ge=1, le=2147483647),
    db: Session = Depends(get_db),
    current_employee: Employee = Depends(require_permission(Permission.QUALIFICATIONS_MANAGE)),
):
    """Delete a certification owned by the authenticated employee."""

    certification = db.scalar(
        select(Certification).where(
            Certification.id == certification_id,
            Certification.employee_id == current_employee.id,
        )
    )

    if certification is None:
        raise HTTPException(
            status_code=404,
            detail="Employee certification not found",
        )

    db.delete(certification)
    db.commit()

    return None
# [END] CERT-005
