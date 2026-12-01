
"""
Module: skills.py
Project: SkillPool
Description: Skills catalog and authenticated employee skills API.
Revision History:
    2026-11-10 | Initial creation | Add skills retrieval endpoints | Eugene Cortes
    2026-11-10 | Enhancement | Add employee skill deletion endpoint | Eugene Cortes
"""

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session
from fastapi import Path

from app.core.authorization import Permission
from app.modules.auth.router import get_db, require_permission
from app.shared.models import Employee, EmployeeSkill, Skill

from fastapi import HTTPException, status
from app.shared.schemas import EmployeeSkillCreate, EmployeeSkillResponse, EmployeeSkillUpdate

# [START] SKILL-001: Configure skills router
router = APIRouter(prefix="/skills", tags=["Skills"])
# [END] SKILL-001


# [START] SKILL-002: Retrieve standardized skills catalog
@router.get("")
def get_skills(
    db: Session = Depends(get_db),
    current_employee: Employee = Depends(require_permission(Permission.QUALIFICATIONS_MANAGE)),
):
    """Retrieve all standardized technical skills."""
    skills = db.scalars(
        select(Skill).order_by(Skill.name)
    ).all()

    return [
        {
            "id": skill.id,
            "name": skill.name,
            "category": skill.category,
        }
        for skill in skills
    ]
# [END] SKILL-002


# [START] SKILL-003: Retrieve authenticated employee skills
@router.get("/me")
def get_my_skills(
    db: Session = Depends(get_db),
    current_employee: Employee = Depends(require_permission(Permission.QUALIFICATIONS_MANAGE)),
):
    """Retrieve skills belonging to the authenticated employee."""
    results = db.execute(
        select(EmployeeSkill, Skill)
        .join(Skill, EmployeeSkill.skill_id == Skill.id)
        .where(EmployeeSkill.employee_id == current_employee.id)
        .order_by(Skill.name)
    ).all()

    return [
        {
            "id": employee_skill.id,
            "skill_id": skill.id,
            "name": skill.name,
            "category": skill.category,
            "proficiency": employee_skill.proficiency,
            "years_experience": employee_skill.years_experience,
        }
        for employee_skill, skill in results
    ]
# [END] SKILL-003

# [START] SKILL-004: Add skill to authenticated employee
@router.post(
    "/me",
    response_model=EmployeeSkillResponse,
    status_code=status.HTTP_201_CREATED,
)
def add_my_skill(
    data: EmployeeSkillCreate,
    db: Session = Depends(get_db),
    current_employee: Employee = Depends(require_permission(Permission.QUALIFICATIONS_MANAGE)),
):
    """Add a catalog skill to the authenticated employee's profile."""

    # Verify that the requested skill exists in the catalog.
    skill = db.get(Skill, data.skill_id)

    if skill is None:
        raise HTTPException(
            status_code=404,
            detail="Skill not found in catalog",
        )

    # Prevent duplicate skill assignments.
    existing_skill = db.scalar(
        select(EmployeeSkill).where(
            EmployeeSkill.employee_id == current_employee.id,
            EmployeeSkill.skill_id == data.skill_id,
        )
    )

    if existing_skill is not None:
        raise HTTPException(
            status_code=409,
            detail="Skill already added to employee profile",
        )

    # Create the employee-skill association.
    employee_skill = EmployeeSkill(
        employee_id=current_employee.id,
        skill_id=data.skill_id,
        proficiency=data.proficiency,
        years_experience=data.years_experience,
    )

    db.add(employee_skill)
    db.commit()
    db.refresh(employee_skill)

    return {
        "id": employee_skill.id,
        "skill_id": skill.id,
        "name": skill.name,
        "category": skill.category,
        "proficiency": employee_skill.proficiency,
        "years_experience": employee_skill.years_experience,
    }

# [END] SKILL-004

# [START] SKILL-005: Update authenticated employee skill
@router.patch(
    "/me/{employee_skill_id}",
    response_model=EmployeeSkillResponse,
)
def update_my_skill(
    data: EmployeeSkillUpdate,
    employee_skill_id: int = Path(ge=1, le=2147483647),
    db: Session = Depends(get_db),
    current_employee: Employee = Depends(require_permission(Permission.QUALIFICATIONS_MANAGE)),
):
    """Update a skill belonging to the authenticated employee."""

    # Reject requests without any fields to update.
    updates = data.model_dump(exclude_unset=True)

    if not updates or any(value is None for value in updates.values()):
        raise HTTPException(
            status_code=422,
            detail="Provide a valid proficiency or years_experience",
        )

    # Find the skill belonging to the logged-in employee.
    employee_skill = db.scalar(
        select(EmployeeSkill).where(
            EmployeeSkill.id == employee_skill_id,
            EmployeeSkill.employee_id == current_employee.id,
        )
    )

    if employee_skill is None:
        raise HTTPException(
            status_code=404,
            detail="Employee skill not found",
        )

    # Apply only the submitted fields.
    for field, value in updates.items():
        setattr(employee_skill, field, value)

    db.commit()
    db.refresh(employee_skill)

    skill = db.get(Skill, employee_skill.skill_id)

    return {
        "id": employee_skill.id,
        "skill_id": skill.id,
        "name": skill.name,
        "category": skill.category,
        "proficiency": employee_skill.proficiency,
        "years_experience": employee_skill.years_experience,
    }

# [END] SKILL-005


# [START] SKILL-006: Delete authenticated employee skill
@router.delete(
    "/me/{employee_skill_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def delete_my_skill(
    employee_skill_id: int = Path(ge=1, le=2147483647),
    db: Session = Depends(get_db),
    current_employee: Employee = Depends(require_permission(Permission.QUALIFICATIONS_MANAGE)),
):
    """Remove a skill belonging to the authenticated employee."""

    # Find the employee's skill and verify ownership.
    employee_skill = db.scalar(
        select(EmployeeSkill).where(
            EmployeeSkill.id == employee_skill_id,
            EmployeeSkill.employee_id == current_employee.id,
        )
    )

    if employee_skill is None:
        raise HTTPException(
            status_code=404,
            detail="Employee skill not found",
        )

    # Remove the association, not the catalog skill.
    db.delete(employee_skill)
    db.commit()

    return None


# [END] SKILL-006

