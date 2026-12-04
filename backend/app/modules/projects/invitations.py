"""Employee access to their own project invitations."""

from datetime import date, datetime
from uuid import UUID
from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict
from sqlalchemy import text
from sqlalchemy.exc import ProgrammingError
from sqlalchemy.orm import Session
from app.modules.employment_authority import EmploymentAuthority

InvitationStatus = Literal["PENDING", "ACCEPTED", "DECLINED", "EXPIRED", "CANCELED"]


class InvitationResponseInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal["ACCEPTED", "DECLINED"]


class InboxInvitation(BaseModel):
    id: int
    project_name: str
    manager_name: str
    role_name: str | None
    allocation_percent: int | None
    message: str | None
    status: InvitationStatus
    invited_at: datetime
    responded_at: datetime | None
    proposal_id: UUID | None
    proposed_start_date: date | None
    proposed_end_date: date | None
    dates_accepted_at: datetime | None


class InvitationResponseResult(BaseModel):
    id: int
    status: Literal["ACCEPTED", "DECLINED"]
    responded_at: datetime


def list_invitations(db: Session, employee_id: int) -> list[InboxInvitation]:
    try:
        rows = db.execute(text("""
            SELECT i.id, p.name AS project_name, manager.full_name AS manager_name,
                   i.role_name, i.allocation_percent, i.message,
                   CASE WHEN i.status = 'PENDING' AND i.expires_at <= CURRENT_TIMESTAMP
                        THEN 'EXPIRED' ELSE i.status END AS status,
                   i.invited_at, i.responded_at, proposal.proposal_id,
                   proposal.start_date AS proposed_start_date, proposal.end_date AS proposed_end_date,
                   proposal.accepted_at AS dates_accepted_at
            FROM project_invitations i
            JOIN projects p ON p.id = i.project_id
            JOIN employees manager ON manager.id = i.invited_by
            LEFT JOIN invitation_assignment_proposals proposal
              ON proposal.invitation_id = i.id AND proposal.project_version = p.version
            WHERE i.employee_id = :employee
            ORDER BY (i.status = 'PENDING' AND (i.expires_at IS NULL OR i.expires_at > CURRENT_TIMESTAMP)) DESC,
                     i.invited_at DESC, i.id DESC
            LIMIT 100
        """), {"employee": employee_id}).mappings().all()
    except ProgrammingError as exc:
        if getattr(exc.orig, "sqlstate", None) not in {"42P01", "42703"}:
            raise
        db.rollback()
        raise HTTPException(503, "The invitation inbox is unavailable until the database upgrade is applied.") from exc
    return [InboxInvitation(**row) for row in rows]


def respond_to_invitation(
    db: Session, employee_id: int, invitation_id: int, payload: InvitationResponseInput,
) -> InvitationResponseResult:
    params = {"employee": employee_id, "id": invitation_id, "status": payload.status}
    if payload.status == "ACCEPTED":
        db.execute(text("SELECT id FROM employees WHERE id=:employee FOR UPDATE"), params)
        authority = EmploymentAuthority(db, employee_id)
        if authority.reconciled:
            pending = db.scalar(text("""
                SELECT 1 FROM project_invitations WHERE id=:id AND employee_id=:employee AND status='PENDING'
            """), params)
            day = db.scalar(text("SELECT (statement_timestamp() AT TIME ZONE 'Asia/Manila')::date"))
            if pending and not authority.covers(day, day):
                raise HTTPException(409, "Active employment is required to accept this invitation.")
    row = db.execute(text("""
        UPDATE project_invitations
        SET status = :status, responded_at = clock_timestamp()
        WHERE id = :id AND employee_id = :employee AND status = 'PENDING'
          AND (expires_at IS NULL OR expires_at > clock_timestamp())
        RETURNING id, status, responded_at
    """), params).mappings().one_or_none()
    if row is None:
        row = db.execute(text("""
            SELECT id, status, responded_at FROM project_invitations
            WHERE id = :id AND employee_id = :employee
        """), params).mappings().one_or_none()
        if row is None:
            raise HTTPException(404, "Invitation not found.")
        if row["status"] != payload.status or row["responded_at"] is None:
            raise HTTPException(409, "This invitation is no longer pending. Refresh your inbox.")
    result = InvitationResponseResult(**row)
    db.commit()
    return result
