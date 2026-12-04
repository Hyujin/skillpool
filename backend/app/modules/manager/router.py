"""Owner-scoped project planning for manager accounts."""

from datetime import date
from decimal import Decimal
from typing import Literal, Self

from fastapi import APIRouter, Depends, HTTPException, Path, Query, status
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.authorization import Permission
from app.modules.auth.router import get_db, require_permission
from app.shared.models import Employee, ManagerProjectBrief, Project, Skill
from app.modules.projects.invitation_chat import SentInvitation, list_sent_invitations
from app.modules.manager.invitation_overview import InboxFilter, ReadCursor, manager_inbox, mark_read, staffing_progress
from app.modules.manager.assignment_lifecycle import Modification, TerminalRequest, finalize, project_assignments, propose_change
from app.modules.manager import project_offboarding
from app.modules.manager.workforce_calendar import Granularity, workforce_calendar
from app.modules.manager.workforce_analytics import workforce_analytics
from app.modules.manager.staffing_calendar import StaffingCalendar, staffing_calendar
from app.modules.manager.assignments import ProposedDates, ProposalReference, candidates, confirm, preview, propose
from app.modules.manager.invitations import (
    DirectoryEmployee, InvitationCreate, InvitationCreated, create_invitation, search_employees,
)
from app.modules.manager.service import persist
from app.modules.manager.recommendations import recommend
from app.modules.manager.recommendation_schemas import RecommendationRequest, RecommendationResponse
from app.modules.manager.analyst_schemas import AnalysisRequest, AnalysisResponse
from app.modules.manager.analyst import analysis_owner, get_analysis_session_factory, analyze
from app.modules.manager.conversation import ApplyRequest, ApplyResponse, TurnRequest, TurnResponse, apply_refinement, turn
from app.modules.auth.router import bearer_scheme
from fastapi.security import HTTPAuthorizationCredentials

router = APIRouter(prefix="/manager", tags=["Manager"])

require_manager_projects = require_permission(Permission.PROJECT_MANAGE, detail="Manager access required")
require_manager_candidates = require_permission(Permission.CANDIDATE_EVALUATE, detail="Manager access required")
require_manager_invitations = require_permission(Permission.INVITATION_MANAGE, detail="Manager access required")
require_manager_assignments = require_permission(Permission.ASSIGNMENT_MANAGE, detail="Manager access required")
require_manager_workforce = require_permission(Permission.WORKFORCE_READ, detail="Manager access required")


class InputModel(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")


class SkillRequirement(InputModel):
    skill_id: int = Field(gt=0, le=2147483647)
    priority: Literal["mandatory", "secondary"] = "mandatory"
    proficiency: Literal["Beginner", "Intermediate", "Advanced", "Expert"] = "Intermediate"


class RoleSkillRequirement(SkillRequirement):
    minimum_years: float | None = Field(default=None, ge=0, le=60)


class PlanningBudget(InputModel):
    amount: Decimal = Field(ge=0, max_digits=12, decimal_places=2)
    unit: Literal["monthly", "total"] = "total"
    currency: Literal["PHP"] = "PHP"


class PlanningGrades(InputModel):
    minimum: int | None = Field(default=None, strict=True, ge=8, le=15)
    maximum: int | None = Field(default=None, strict=True, ge=8, le=15)
    preferred: int | None = Field(default=None, strict=True, ge=8, le=15)

    @model_validator(mode="after")
    def validate_range(self) -> Self:
        lower, upper = self.minimum or 8, self.maximum or 15
        if lower > upper:
            raise ValueError("Minimum salary grade must be at or below the maximum")
        if self.preferred is not None and not lower <= self.preferred <= upper:
            raise ValueError("Preferred salary grade must be within the selected range")
        return self


class StaffingRequirement(InputModel):
    role: str = Field(min_length=1, max_length=150)
    seniority: Literal["Junior", "Mid-level", "Senior", "Lead", "Any"] = "Any"
    headcount: int = Field(ge=1, le=1000)
    skills: list[RoleSkillRequirement] | None = Field(default=None, max_length=100, exclude_if=lambda skills: skills is None)
    salary_grades: PlanningGrades | None = Field(default=None, exclude_if=lambda value: value is None)
    budget: PlanningBudget | None = Field(default=None, exclude_if=lambda value: value is None)

    @model_validator(mode="after")
    def validate_skills(self) -> Self:
        if self.skills is not None and len({skill.skill_id for skill in self.skills}) != len(self.skills):
            raise ValueError("Each skill may appear only once per staffing role")
        return self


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
    budget: PlanningBudget | None = Field(default=None, exclude_if=lambda value: value is None)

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
    requested.update(item.skill_id for role in payload.staffing for item in (role.skills or []))
    if requested:
        found = set(db.scalars(select(Skill.id).where(Skill.id.in_(requested))).all())
        if requested != found:
            raise HTTPException(422, "One or more skills do not exist in the catalog")


def brief_details(payload: ManagerProjectInput) -> dict:
    return payload.model_dump(mode="json", exclude={
        "name", "client_name", "description", "start_date", "end_date", "version"
    })


@router.get("/projects", response_model=list[ManagerProjectResponse])
def list_projects(db: Session = Depends(get_db), manager: Employee = Depends(require_manager_projects)):
    rows = db.execute(
        select(Project, ManagerProjectBrief)
        .join(ManagerProjectBrief, ManagerProjectBrief.project_id == Project.id)
        .where(Project.created_by == manager.id, Project.source == "manager")
        .order_by(Project.created_at.desc(), Project.id.desc())
    ).all()
    return [serialize(project, brief) for project, brief in rows]


@router.post("/projects", response_model=ManagerProjectResponse, status_code=status.HTTP_201_CREATED)
def create_project(payload: ManagerProjectInput, db: Session = Depends(get_db),
                   manager: Employee = Depends(require_manager_projects)):
    return persist(db, manager, payload)


@router.put("/projects/{project_id}", response_model=ManagerProjectResponse)
def update_project(payload: ManagerProjectUpdate,
                   project_id: int = Path(ge=1, le=2147483647),
                   db: Session = Depends(get_db), manager: Employee = Depends(require_manager_projects)):
    return persist(db, manager, payload, project_id)


@router.post("/projects/{project_id}/recommendations", response_model=RecommendationResponse)
def project_recommendations(payload: RecommendationRequest,
                            project_id: int = Path(ge=1, le=2147483647),
                            db: Session = Depends(get_db), manager: Employee = Depends(require_manager_candidates)):
    return recommend(db, manager.id, project_id, payload)


@router.post("/projects/{project_id}/recommendations/analysis",response_model=AnalysisResponse)
def project_analysis(payload: AnalysisRequest,project_id: int = Path(ge=1,le=2147483647),
                     owner_id: int = Depends(analysis_owner),
                     credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
                     factory=Depends(get_analysis_session_factory)):
    return analyze(factory,owner_id,credentials,project_id,payload)


@router.post("/projects/{project_id}/analyst/turns", response_model=TurnResponse)
def project_analyst_turn(payload: TurnRequest, project_id: int = Path(ge=1, le=2147483647),
                         owner_id: int = Depends(analysis_owner),
                         credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
                         factory=Depends(get_analysis_session_factory)):
    return turn(factory, owner_id, credentials, project_id, payload)


@router.post("/projects/{project_id}/recommendations/refinements", response_model=ApplyResponse)
def project_refinement(payload: ApplyRequest, project_id: int = Path(ge=1, le=2147483647),
                       owner_id: int = Depends(analysis_owner),
                       credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
                       factory=Depends(get_analysis_session_factory)):
    return apply_refinement(factory, owner_id, credentials, project_id, payload)


@router.get("/employees", response_model=list[DirectoryEmployee])
def employee_directory(q: str = Query(min_length=2, max_length=100),
                       db: Session = Depends(get_db), manager: Employee = Depends(require_manager_candidates)):
    query = q.strip()
    if len(query) < 2:
        raise HTTPException(422, "Enter at least two characters to search.")
    return search_employees(db, query)


@router.get("/projects/{project_id}/invitations", response_model=list[SentInvitation])
def sent_project_invitations(project_id: int = Path(ge=1, le=2147483647),
                             db: Session = Depends(get_db), manager: Employee = Depends(require_manager_invitations)):
    return list_sent_invitations(db, manager.id, project_id)


@router.get("/projects/{project_id}/offboarding")
def project_handover(project_id: int = Path(ge=1, le=2147483647), cursor: int = Query(default=0, ge=0),
                     db: Session = Depends(get_db), manager: Employee = Depends(require_manager_assignments)):
    return project_offboarding.list_tasks(db, project_id, manager.id, cursor)


@router.patch("/projects/{project_id}/offboarding/{task_id}")
def update_project_handover(payload: project_offboarding.HandoverUpdate,
                            project_id: int = Path(ge=1, le=2147483647), task_id: int = Path(ge=1),
                            db: Session = Depends(get_db), manager: Employee = Depends(require_manager_assignments)):
    return project_offboarding.record_progress(db, project_id, manager.id, task_id, payload)


@router.post("/projects/{project_id}/invitations", response_model=InvitationCreated,
             status_code=status.HTTP_201_CREATED)
def invite_employee(payload: InvitationCreate, project_id: int = Path(ge=1, le=2147483647),
                    db: Session = Depends(get_db), manager: Employee = Depends(require_manager_invitations)):
    return create_invitation(db, manager.id, project_id, payload)


@router.get("/invitations")
def invitation_inbox(state: InboxFilter = "all", q: str = Query(default="", max_length=100),
                     page: int = Query(default=1, ge=1, le=100000),
                     db: Session = Depends(get_db), manager: Employee = Depends(require_manager_invitations)):
    return manager_inbox(db, manager.id, state, q.strip(), page)


@router.post("/invitations/{invitation_id}/read", status_code=status.HTTP_204_NO_CONTENT)
def read_invitation_replies(payload: ReadCursor, invitation_id: int = Path(ge=1, le=9223372036854775807),
                            db: Session = Depends(get_db), manager: Employee = Depends(require_manager_invitations)):
    mark_read(db, manager.id, invitation_id, payload.message_id)


@router.get("/projects/{project_id}/staffing-progress")
def project_staffing_progress(project_id: int = Path(ge=1, le=2147483647),
                              db: Session = Depends(get_db), manager: Employee = Depends(require_manager_assignments)):
    return staffing_progress(db, manager.id, project_id)


@router.get("/projects/{project_id}/assignment-candidates")
def assignment_candidates(project_id: int = Path(ge=1, le=2147483647),
                          db: Session = Depends(get_db), manager: Employee = Depends(require_manager_assignments)):
    return [dict(row) for row in candidates(db, project_id, manager.id)]


@router.post("/invitations/{invitation_id}/assignment-preview")
def assignment_preview(dates: ProposedDates | None = None, invitation_id: int = Path(ge=1),
                       db: Session = Depends(get_db), manager: Employee = Depends(require_manager_assignments)):
    return preview(db, invitation_id, manager.id, dates)


@router.put("/invitations/{invitation_id}/assignment-proposal", status_code=204)
def propose_assignment_dates(dates: ProposedDates, invitation_id: int = Path(ge=1),
                             db: Session = Depends(get_db), manager: Employee = Depends(require_manager_assignments)):
    propose(db, invitation_id, manager.id, dates)


@router.post("/invitations/{invitation_id}/assignment")
def confirm_assignment(reference: ProposalReference, invitation_id: int = Path(ge=1),
                       db: Session = Depends(get_db), manager: Employee = Depends(require_manager_assignments)):
    return confirm(db, invitation_id, manager.id, reference)


@router.get("/projects/{project_id}/assignments")
def get_project_assignments(project_id: int = Path(ge=1, le=2147483647),
                            db: Session = Depends(get_db), manager: Employee = Depends(require_manager_assignments)):
    return [dict(row) for row in project_assignments(db, project_id, manager.id)]


@router.post("/assignments/{assignment_id}/changes")
def request_assignment_change(payload: Modification, assignment_id: int = Path(ge=1, le=2147483647),
                              db: Session = Depends(get_db), manager: Employee = Depends(require_manager_assignments)):
    return propose_change(db, assignment_id, manager.id, payload)


@router.post("/assignments/{assignment_id}/finalize", status_code=204)
def finalize_assignment(payload: TerminalRequest, assignment_id: int = Path(ge=1, le=2147483647),
                        db: Session = Depends(get_db), manager: Employee = Depends(require_manager_assignments)):
    finalize(db, assignment_id, manager.id, payload)


@router.get("/projects/{project_id}/staffing-calendar", response_model=StaffingCalendar)
def project_staffing_calendar(start: date, end: date, project_id: int = Path(ge=1, le=2147483647),
                              db: Session = Depends(get_db), manager: Employee = Depends(require_manager_workforce)):
    return staffing_calendar(db, project_id, manager.id, start, end)


@router.get("/workforce-calendar")
def manager_workforce_calendar(
    start: date, end: date, granularity: Granularity = "week",
    cursor: int = Query(default=0, ge=0, le=2147483647),
    q: str = Query(default="", max_length=100),
    employee_id: int | None = Query(default=None, ge=1, le=2147483647),
    role: str = Query(default="", max_length=100),
    db: Session = Depends(get_db), manager: Employee = Depends(require_manager_workforce),
):
    return workforce_calendar(db, manager.id, start, end, granularity, cursor, q, role, employee_id)


@router.get("/workforce-analytics")
def manager_workforce_analytics(start: date, end: date, db: Session = Depends(get_db),
                                manager: Employee = Depends(require_manager_workforce),
                                project_id: int | None = Query(default=None, ge=1, le=2147483647)):
    return workforce_analytics(db, manager.id, start, end, project_id)
