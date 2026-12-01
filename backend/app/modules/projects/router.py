
"""
Module: projects.py
Project: SkillPool
Description: Authenticated employee project experience API.
Revision History:
    2026-11-11 | Initial creation | Add project experience retrieval
"""

from fastapi import APIRouter, Depends, HTTPException, status, Response, Path
from sqlalchemy.orm import Session, undefer
from sqlalchemy import select, text


from app.core.authorization import Permission
from app.modules.auth.router import require_permission, get_db
from app.modules.projects.invitation_chat import (
    InvitationMessage, InvitationThread, MessageInput, read_thread, send_message,
)
from app.modules.manager.assignment_lifecycle import ChangeResponse, employee_changes, respond_to_change
from app.modules.manager.assignments import ProposalReference, accept_dates
from app.modules.projects.invitations import (
    InboxInvitation, InvitationResponseInput, InvitationResponseResult,
    list_invitations, respond_to_invitation,
)
from app.shared.models import Employee, EmployeeProject, Project
from app.shared.schemas import EmployeeProjectCreate, ProjectUpdate


# [START] PROJ-001: Configure projects router
router = APIRouter(
    prefix="/projects",
    tags=["Projects"],
)
# [END] PROJ-001



# [START] PROJ-002: Retrieve authenticated employee project experience
@router.get("/me")
def get_my_projects(
    db: Session = Depends(get_db),
    current_employee: Employee = Depends(require_permission(Permission.EXPERIENCE_SELF)),
):
    """Retrieve complete project details assigned to the employee."""

    results = db.execute(
        select(Project, EmployeeProject).options(
            undefer(EmployeeProject.start_date), undefer(EmployeeProject.end_date),
            undefer(EmployeeProject.allocation_percent), undefer(EmployeeProject.assignment_status),
        )
        .join(
            EmployeeProject,
            EmployeeProject.project_id == Project.id,
        )
        .where(
            EmployeeProject.employee_id == current_employee.id
        )
        .order_by(EmployeeProject.assigned_at.desc())
    ).all()

    lifecycle = {
        row.id: dict(row)
        for row in db.execute(text("""
            SELECT x.id,x.completed_at,x.cancelled_at,x.effective_end_date,x.cancellation_reason,
                   change.id AS pending_change_id,change.proposed_start_date,change.proposed_end_date,
                   change.proposed_allocation
            FROM employee_projects x
            JOIN projects p ON p.id=x.project_id AND p.source='manager'
            LEFT JOIN assignment_change_requests change ON change.assignment_id=x.id AND change.status='PENDING'
            WHERE x.employee_id=:employee
        """), {"employee": current_employee.id}).mappings()
    }

    return [
        {
            "id": project.id,
            "project_id": project.id,
            "name": project.name,
            "client_name": project.client_name,
            "description": project.description,
            "source": project.source,
            "created_by": project.created_by,
            "start_date": project.start_date,
            "end_date": project.end_date,
            "created_at": project.created_at,
            "role": assignment.role,
            "responsibilities": assignment.responsibilities,
            "assigned_at": assignment.assigned_at,
            "assignment_id": assignment.id,
            "assignment_start_date": assignment.start_date,
            "assignment_end_date": assignment.end_date,
            "allocation_percent": assignment.allocation_percent,
            "assignment_status": "CANCELLED" if assignment.assignment_status == "CANCELED" else assignment.assignment_status,
            **{key: value for key, value in lifecycle.get(assignment.id, {}).items() if key != "id"},
        }
        for project, assignment in results
    ]
# [END] PROJ-002


# [START] PROJ-003: Create employee project experience
@router.post("/me", status_code=status.HTTP_201_CREATED)
def create_my_project(
    payload: EmployeeProjectCreate,
    db: Session = Depends(get_db),
    current_employee: Employee = Depends(require_permission(Permission.EXPERIENCE_SELF)),
):
    """Create a project and assign it to the authenticated employee."""

    project = Project(
        name=payload.name,
        client_name=payload.client_name,
        description=payload.description,
        source="employee",
        created_by=current_employee.id,
        start_date=payload.start_date,
        end_date=payload.end_date,
    )

    try:
        db.execute(select(Employee.id).where(Employee.id == current_employee.id).with_for_update()).scalar_one()
        db.add(project)
        db.flush()

        assignment = EmployeeProject(
            employee_id=current_employee.id,
            project_id=project.id,
            role=payload.role,
            responsibilities=payload.responsibilities,
        )

        db.add(assignment)
        db.commit()

        db.refresh(project)
        db.refresh(assignment)

    except Exception:
        db.rollback()
        raise

    return {
        "id": assignment.id,
        "project_id": project.id,
        "name": project.name,
        "client_name": project.client_name,
        "description": project.description,
        "source": project.source,
        "start_date": project.start_date,
        "end_date": project.end_date,
        "role": assignment.role,
        "responsibilities": assignment.responsibilities,
        "assigned_at": assignment.assigned_at,
    }
# [END] PROJ-003

@router.get("/me/invitations", response_model=list[InboxInvitation])
def my_project_invitations(db: Session = Depends(get_db),
                           employee: Employee = Depends(require_permission(Permission.INVITATION_RESPOND))):
    return list_invitations(db, employee.id)


@router.patch("/me/invitations/{invitation_id}", response_model=InvitationResponseResult)
def respond_to_my_invitation(payload: InvitationResponseInput, invitation_id: int = Path(ge=1, le=9223372036854775807),
                             db: Session = Depends(get_db), employee: Employee = Depends(require_permission(Permission.INVITATION_RESPOND))):
    return respond_to_invitation(db, employee.id, invitation_id, payload)


@router.post("/me/invitations/{invitation_id}/assignment-dates", status_code=204)
def accept_my_assignment_dates(reference: ProposalReference, invitation_id: int = Path(ge=1),
                               db: Session = Depends(get_db), employee: Employee = Depends(require_permission(Permission.INVITATION_RESPOND))):
    accept_dates(db, invitation_id, employee.id, reference)


@router.get("/me/assignment-changes")
def my_assignment_changes(db: Session = Depends(get_db), employee: Employee = Depends(require_permission(Permission.INVITATION_RESPOND))):
    return [dict(row) for row in employee_changes(db, employee.id)]


@router.post("/me/assignment-changes/{change_id}/response", status_code=204)
def respond_to_my_assignment_change(payload: ChangeResponse, change_id: int = Path(ge=1, le=9223372036854775807),
                                    db: Session = Depends(get_db), employee: Employee = Depends(require_permission(Permission.INVITATION_RESPOND))):
    respond_to_change(db, change_id, employee.id, payload)


@router.get("/invitations/{invitation_id}/messages", response_model=InvitationThread)
def invitation_messages(invitation_id: int = Path(ge=1, le=9223372036854775807),
                        db: Session = Depends(get_db), employee: Employee = Depends(require_permission(Permission.INVITATION_PARTICIPATE))):
    return read_thread(db, employee, invitation_id)


@router.post("/invitations/{invitation_id}/messages", response_model=InvitationMessage)
def create_invitation_message(payload: MessageInput, invitation_id: int = Path(ge=1, le=9223372036854775807),
                               db: Session = Depends(get_db), employee: Employee = Depends(require_permission(Permission.INVITATION_PARTICIPATE))):
    return send_message(db, employee, invitation_id, payload)


# [START] PROJ-004: Update employee-created project experience
@router.patch("/me/{project_id}")
def update_my_project(
payload: ProjectUpdate,
    project_id: int = Path(ge=1, le=2147483647),
    db: Session = Depends(get_db),
    current_employee: Employee = Depends(require_permission(Permission.EXPERIENCE_SELF)),
):
    """Update a project created by the authenticated employee."""

    project = db.scalar(
        select(Project).where(
            Project.id == project_id,
            Project.created_by == current_employee.id,
            Project.source == "employee",
        )
    )

    if project is None:
        raise HTTPException(
            status_code=404,
            detail="Employee-created project not found",
        )

    assignment = db.scalar(
        select(EmployeeProject).where(
            EmployeeProject.project_id == project.id,
            EmployeeProject.employee_id == current_employee.id,
        )
    )

    if assignment is None:
        raise HTTPException(
            status_code=404,
            detail="Employee project assignment not found",
        )

    updates = payload.model_dump(exclude_unset=True)

    if not updates:
        raise HTTPException(
            status_code=422,
            detail="Provide at least one field to update",
        )

    # Validate the resulting dates before changing database records.
    start_date = updates.get("start_date", project.start_date)
    end_date = updates.get("end_date", project.end_date)

    if start_date is None:
        raise HTTPException(
            status_code=422,
            detail="Start date cannot be null",
        )

    if end_date is not None and end_date < start_date:
        raise HTTPException(
            status_code=422,
            detail="End date cannot be earlier than start date",
        )

    # Required fields cannot be cleared.
    for field in ("name", "role"):
        if field in updates:
            value = updates[field]

            if value is None or not value.strip():
                raise HTTPException(
                    status_code=422,
                    detail=f"{field} cannot be empty",
                )

    project_fields = {
        "name",
        "client_name",
        "description",
        "start_date",
        "end_date",
    }

    assignment_fields = {
        "role",
        "responsibilities",
    }

    for field, value in updates.items():
        if field in project_fields:
            setattr(project, field, value)
        elif field in assignment_fields:
            setattr(assignment, field, value)

    try:
        db.commit()
        db.refresh(project)
        db.refresh(assignment)
    except Exception:
        db.rollback()
        raise

    return {
        "id": project.id,
        "project_id": project.id,
        "name": project.name,
        "client_name": project.client_name,
        "description": project.description,
        "source": project.source,
        "created_by": project.created_by,
        "start_date": project.start_date,
        "end_date": project.end_date,
        "created_at": project.created_at,
        "role": assignment.role,
        "responsibilities": assignment.responsibilities,
        "assigned_at": assignment.assigned_at,
        "assignment_id": assignment.id,
    }
# [END] PROJ-004

# [START] PROJ-005: Delete employee-created project
@router.delete(
    "/me/{project_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def delete_my_project(
    project_id: int = Path(ge=1, le=2147483647),
    db: Session = Depends(get_db),
    current_employee: Employee = Depends(require_permission(Permission.EXPERIENCE_SELF)),
):
    """Delete a project created by the authenticated employee."""

    project = db.scalar(
        select(Project).where(
            Project.id == project_id,
            Project.created_by == current_employee.id,
            Project.source == "employee",
        )
    )

    if project is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Employee-created project not found.",
        )

    assignment = db.scalar(
        select(EmployeeProject).where(
            EmployeeProject.project_id == project.id,
            EmployeeProject.employee_id == current_employee.id,
        )
    )

    if assignment is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Project assignment not found.",
        )

    try:
        db.delete(assignment)
        db.flush()

        db.delete(project)
        db.commit()

    except Exception:
        db.rollback()
        raise

    return Response(status_code=status.HTTP_204_NO_CONTENT)
# [END] PROJ-005
