"""Manager directory and creation of advisory project invitations."""

import logging
from datetime import datetime
from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import column, literal_column, select, table, text
from sqlalchemy.exc import ProgrammingError
from sqlalchemy.orm import Session

from app.shared.models import Employee, ManagerProjectBrief, Project
from app.modules.employment_authority import current_job_title_sql, directory_eligibility

logger = logging.getLogger(__name__)


class DirectoryEmployee(BaseModel):
    employee_id: int
    display_name: str
    job_title: str | None
    seniority: str | None


class InvitationCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    employee_id: int = Field(strict=True, ge=1, le=2147483647)
    project_version: int = Field(strict=True, ge=1, le=2147483647)
    staffing_index: int = Field(strict=True, ge=0, lt=50)
    role: str = Field(min_length=1, max_length=150)
    allocation: int = Field(strict=True, ge=1, le=100)
    message: str | None = Field(default=None, max_length=1000)


class InvitationCreated(BaseModel):
    id: int
    status: Literal["PENDING"]
    invited_at: datetime


# Match the recommendation directory's employee visibility, including legacy
# active accounts that do not yet have an employment row.
def visible_employees(db):
    return select(Employee.id.label("employee_id"), Employee.full_name.label("display_name")).where(
        Employee.is_active.is_(True),
        text(directory_eligibility(db, """NOT EXISTS (SELECT 1 FROM employee_employment AS employment
            WHERE employment.employee_id = employees.id AND employment.employment_status <> 'ACTIVE')""", "employees.id")),
    )


def search_employees(db: Session, query: str) -> list[DirectoryEmployee]:
    employment = table("employee_employment", column("employee_id"), column("job_title_id"), column("seniority"))
    titles = table("job_titles", column("id"), column("title"))
    title = literal_column(current_job_title_sql(db, "employees.id", "job_titles.title"))
    statement = (visible_employees(db).add_columns(title.label("job_title"), employment.c.seniority)
                 .outerjoin(employment, employment.c.employee_id == Employee.id)
                 .outerjoin(titles, titles.c.id == employment.c.job_title_id)
                 .where(Employee.full_name.icontains(query, autoescape=True))
                 .order_by(Employee.full_name, Employee.id).limit(25))
    rows = db.execute(statement).mappings()
    return [DirectoryEmployee(**row) for row in rows]


def create_invitation(db: Session, manager_id: int, project_id: int, payload: InvitationCreate) -> InvitationCreated:
    # Serialize with project edits before loading its saved role list.
    project = db.execute(select(Project.id, Project.version).where(
        Project.id == project_id, Project.created_by == manager_id, Project.source == "manager",
    ).with_for_update()).one_or_none()
    brief = db.get(ManagerProjectBrief, project_id) if project else None
    if brief is None:
        raise HTTPException(404, "Manager project not found")
    if project.version != payload.project_version:
        raise HTTPException(409, "The project changed. Reload the project before inviting.")
    details = brief.details if isinstance(brief.details, dict) else {}
    if details.get("status") in ("Completed", "Cancelled"):
        raise HTTPException(422, "Choose an open project.")
    roles = details.get("staffing")
    if (not isinstance(roles, list) or payload.staffing_index >= len(roles)
            or not isinstance(roles[payload.staffing_index], dict)
            or roles[payload.staffing_index].get("role") != payload.role):
        raise HTTPException(422, "Choose a staffing role from the saved project.")
    db.execute(select(Employee.id).where(Employee.id == payload.employee_id).with_for_update())
    if db.execute(visible_employees(db).where(Employee.id == payload.employee_id)).first() is None:
        raise HTTPException(422, "This employee is unavailable in the directory.")

    try:
        row = db.execute(text("""
            INSERT INTO project_invitations
                (project_id, employee_id, invited_by, role_name, allocation_percent, message, status)
            VALUES (:project, :employee, :manager, :role, :allocation, :message, 'PENDING')
            ON CONFLICT (project_id, employee_id, lower(btrim(role_name))) WHERE status = 'PENDING'
            DO NOTHING
            RETURNING id, status, invited_at
        """), {"project": project_id, "employee": payload.employee_id, "manager": manager_id,
               "role": payload.role, "allocation": payload.allocation, "message": payload.message or None}).mappings().one_or_none()
    except ProgrammingError as exc:
        sqlstate = getattr(exc.orig, "sqlstate", None)
        # An older installation can lack the invitation table, fields, or conflict index.
        if sqlstate not in {"42P01", "42703", "42P10"}:
            raise
        db.rollback()
        logger.error("Invitation storage schema unavailable (SQLSTATE %s)", sqlstate)
        raise HTTPException(503, "Invitations are unavailable until the database upgrade is applied.") from exc
    if row is None:
        raise HTTPException(409, "This employee already has a pending invitation for this project role.")
    result = InvitationCreated(**row)
    db.commit()
    return result
