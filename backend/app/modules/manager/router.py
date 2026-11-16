"""Owner-scoped project planning for manager accounts."""

from datetime import date
from typing import Literal, Self

from fastapi import APIRouter, Depends, HTTPException, Path, status
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.modules.auth.router import get_current_employee, get_db
from app.shared.models import Employee, ManagerProjectBrief, Project, Skill

router = APIRouter(prefix="/manager", tags=["Manager"])


def require_manager(employee: Employee = Depends(get_current_employee)) -> Employee:
    if employee.role.lower() not in {"manager", "admin"}:
        raise HTTPException(status_code=403, detail="Manager access required")
    return employee


class InputModel(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")


class SkillRequirement(InputModel):
    skill_id: int = Field(gt=0, le=2147483647)
    priority: Literal["mandatory", "secondary"] = "mandatory"
    proficiency: Literal["Beginner", "Intermediate", "Advanced", "Expert"] = "Intermediate"


class StaffingRequirement(InputModel):
    role: str = Field(min_length=1, max_length=150)
    seniority: Literal["Junior", "Mid-level", "Senior", "Lead", "Any"] = "Any"
    headcount: int = Field(ge=1, le=1000)


class CriticalPeriod(InputModel):
    name: str = Field(min_length=1, max_length=150)
    start_date: date
    end_date: date
    importance: Literal["important", "critical"] = "important"


class ManagerProjectInput(InputModel):
    name: str = Field(min_length=1, max_length=200)
    client_name: str | None = Field(default=None, max_length=150)
    description: str | None = Field(default=None, max_length=2000)
    start_date: date
    end_date: date
    status: Literal["Draft", "Planning", "Active", "Completed", "Cancelled"] = "Draft"
    work_arrangement: Literal["Remote", "Hybrid", "Onsite"] = "Remote"
    location: str | None = Field(default=None, max_length=200)
    skills: list[SkillRequirement] = Field(default_factory=list, max_length=100)
    staffing: list[StaffingRequirement] = Field(default_factory=list, max_length=50)
    critical_periods: list[CriticalPeriod] = Field(default_factory=list, max_length=50)

    @model_validator(mode="after")
    def validate_brief(self) -> Self:
        if self.end_date < self.start_date:
            raise ValueError("End date cannot be earlier than start date")
        if self.work_arrangement in {"Hybrid", "Onsite"} and not self.location:
            raise ValueError("Location is required for hybrid or onsite projects")
        if len({item.skill_id for item in self.skills}) != len(self.skills):
            raise ValueError("Each skill may appear only once")
        for period in self.critical_periods:
            if not self.start_date <= period.start_date <= period.end_date <= self.end_date:
                raise ValueError("Critical periods must fall within the project dates")
        return self


class ManagerProjectUpdate(ManagerProjectInput):
    version: int = Field(strict=True, gt=0, le=2147483647)


class ManagerProjectResponse(ManagerProjectInput):
    id: int
    created_by: int
    version: int


def serialize(project: Project, brief: ManagerProjectBrief) -> dict:
    return {
        **brief.details,
        "id": project.id,
        "created_by": project.created_by,
        "version": project.version,
        "name": project.name,
        "client_name": project.client_name,
        "description": project.description,
        "start_date": project.start_date,
        "end_date": project.end_date,
    }


def validate_skills(payload: ManagerProjectInput, db: Session) -> None:
    requested = {item.skill_id for item in payload.skills}
    if requested:
        found = set(db.scalars(select(Skill.id).where(Skill.id.in_(requested))).all())
        if requested != found:
            raise HTTPException(422, "One or more skills do not exist in the catalog")


def brief_details(payload: ManagerProjectInput) -> dict:
    return payload.model_dump(mode="json", exclude={
        "name", "client_name", "description", "start_date", "end_date", "version"
    })


def apply_brief(project: Project, brief: ManagerProjectBrief, payload: ManagerProjectInput):
    for field in ("name", "client_name", "description", "start_date", "end_date"):
        setattr(project, field, getattr(payload, field))
    brief.details = brief_details(payload)


@router.get("/projects", response_model=list[ManagerProjectResponse])
def list_projects(db: Session = Depends(get_db), manager: Employee = Depends(require_manager)):
    rows = db.execute(
        select(Project, ManagerProjectBrief)
        .join(ManagerProjectBrief, ManagerProjectBrief.project_id == Project.id)
        .where(Project.created_by == manager.id, Project.source == "manager")
        .order_by(Project.created_at.desc(), Project.id.desc())
    ).all()
    return [serialize(project, brief) for project, brief in rows]


@router.post("/projects", response_model=ManagerProjectResponse, status_code=status.HTTP_201_CREATED)
def create_project(payload: ManagerProjectInput, db: Session = Depends(get_db),
                   manager: Employee = Depends(require_manager)):
    validate_skills(payload, db)
    project = Project(source="manager", created_by=manager.id)
    brief = ManagerProjectBrief()
    apply_brief(project, brief, payload)
    try:
        db.add(project)
        db.flush()
        brief.project_id = project.id
        db.add(brief)
        db.commit()
    except Exception:
        db.rollback()
        raise
    return serialize(project, brief)


@router.put("/projects/{project_id}", response_model=ManagerProjectResponse)
def update_project(payload: ManagerProjectUpdate,
                   project_id: int = Path(ge=1, le=2147483647),
                   db: Session = Depends(get_db), manager: Employee = Depends(require_manager)):
    owned_project = (
        select(Project.id)
        .join(ManagerProjectBrief, ManagerProjectBrief.project_id == Project.id)
        .where(Project.id == project_id, Project.created_by == manager.id,
               Project.source == "manager")
    )
    if db.scalar(owned_project) is None:
        raise HTTPException(404, "Manager project not found")
    validate_skills(payload, db)
    try:
        # The database checks the expected revision and increments it in one
        # statement. This remains atomic across independent API workers.
        project = db.scalars(
            update(Project)
            .where(Project.id == project_id, Project.created_by == manager.id,
                   Project.source == "manager", Project.version == payload.version)
            .values(
                name=payload.name, client_name=payload.client_name,
                description=payload.description, start_date=payload.start_date,
                end_date=payload.end_date, version=Project.version + 1,
            )
            .returning(Project)
            .execution_options(synchronize_session="fetch", populate_existing=True)
        ).one_or_none()
        if project is None:
            db.rollback()
            # Do not reveal revisions of missing or inaccessible projects.
            if db.scalar(owned_project) is None:
                raise HTTPException(404, "Manager project not found")
            raise HTTPException(409, detail={
                "code": "project_version_conflict",
                "message": "This project changed since you opened it. Reload the latest version before saving.",
            })
        brief = db.scalars(
            update(ManagerProjectBrief)
            .where(ManagerProjectBrief.project_id == project_id)
            .values(details=brief_details(payload))
            .returning(ManagerProjectBrief)
            .execution_options(synchronize_session="fetch", populate_existing=True)
        ).one_or_none()
        if brief is None:
            raise HTTPException(404, "Manager project not found")
        # Capture a consistent response before releasing the project row lock.
        result = serialize(project, brief)
        db.commit()
    except Exception:
        db.rollback()
        raise
    return result
