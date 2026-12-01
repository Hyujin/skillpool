"""Participant-scoped project invitation conversations."""

from datetime import datetime, timezone
from uuid import UUID

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import text
from sqlalchemy.exc import ProgrammingError
from sqlalchemy.orm import Session

from app.core.authorization import Permission, has_permission
from app.modules.projects.invitations import InvitationStatus
from app.shared.models import Employee


class MessageInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    client_message_id: UUID
    body: str = Field(min_length=1, max_length=2000)

    @field_validator("body")
    @classmethod
    def validate_body(cls, body: str) -> str:
        if any(ord(char) < 32 and char not in "\n\t\r" or ord(char) == 127 for char in body):
            raise ValueError("Message contains unsupported control characters")
        return body


class InvitationMessage(BaseModel):
    id: int
    sender_name: str
    outgoing: bool
    body: str
    created_at: datetime


class InvitationThread(BaseModel):
    status: InvitationStatus
    messages: list[InvitationMessage]


class SentInvitation(BaseModel):
    id: int
    employee_name: str
    role_name: str | None
    allocation_percent: int | None
    status: InvitationStatus
    invited_at: datetime
    latest_message: str | None


def execute_chat(db: Session, sql: str, params: dict):
    try:
        return db.execute(text(sql), params).mappings()
    except ProgrammingError as exc:
        if getattr(exc.orig, "sqlstate", None) != "42P01":
            raise
        db.rollback()
        raise HTTPException(503, "Invitation conversations require the database upgrade.") from exc


def thread_invitation(db: Session, actor: Employee, invitation_id: int, *, lock: bool = False):
    sql = """
        SELECT i.status, i.expires_at, i.message, i.invited_at, i.invited_by, manager.full_name AS manager_name
        FROM project_invitations i
        JOIN projects p ON p.id = i.project_id
        JOIN employees manager ON manager.id = i.invited_by
        WHERE i.id = :id AND (
            i.employee_id = :actor OR
            (:can_manage AND i.invited_by = :actor AND p.created_by = :actor AND p.source = 'manager')
        )
    """
    row = execute_chat(db, sql + (" FOR UPDATE OF i" if lock else ""), {
        "id": invitation_id, "actor": actor.id,
        "can_manage": has_permission(actor.role, Permission.INVITATION_MANAGE, active=actor.is_active),
    }).one_or_none()
    if row is None:
        raise HTTPException(404, "Invitation not found.")
    return row


def effective_status(invitation) -> InvitationStatus:
    if (invitation.status == "PENDING" and invitation.expires_at is not None
            and invitation.expires_at <= datetime.now(timezone.utc)):
        return "EXPIRED"
    return invitation.status


def read_thread(db: Session, actor: Employee, invitation_id: int) -> InvitationThread:
    invitation = thread_invitation(db, actor, invitation_id)
    rows = execute_chat(db, """
        SELECT m.id, e.full_name AS sender_name, m.sender_id = :actor AS outgoing, m.body, m.created_at
        FROM project_invitation_messages m JOIN employees e ON e.id = m.sender_id
        WHERE m.invitation_id = :id ORDER BY m.created_at, m.id
    """, {"id": invitation_id, "actor": actor.id}).all()
    opening = []
    if invitation.message:
        opening.append(InvitationMessage(
            id=0, sender_name=invitation.manager_name, outgoing=invitation.invited_by == actor.id,
            body=invitation.message, created_at=invitation.invited_at,
        ))
    return InvitationThread(status=effective_status(invitation),
                            messages=opening + [InvitationMessage(**row) for row in rows])


def send_message(db: Session, actor: Employee, invitation_id: int, payload: MessageInput) -> InvitationMessage:
    # The same invitation row is updated by Accept/Decline. Locking it makes a
    # new message and the final response mutually ordered.
    invitation = thread_invitation(db, actor, invitation_id, lock=True)
    params = {"id": invitation_id, "actor": actor.id, "client": payload.client_message_id, "body": payload.body}
    row = execute_chat(db, """
        SELECT id, body, created_at FROM project_invitation_messages
        WHERE invitation_id = :id AND sender_id = :actor AND client_message_id = :client
    """, params).one_or_none()
    if row is not None:
        if row.body != payload.body:
            raise HTTPException(409, "This message draft has already been sent.")
    else:
        if effective_status(invitation) != "PENDING":
            raise HTTPException(409, "This conversation is read-only.")
        row = execute_chat(db, """
            INSERT INTO project_invitation_messages (invitation_id, sender_id, client_message_id, body)
            VALUES (:id, :actor, :client, :body) RETURNING id, body, created_at
        """, params).one()
    result = InvitationMessage(**row, sender_name=actor.full_name, outgoing=True)
    db.commit()
    return result


def list_sent_invitations(db: Session, manager_id: int, project_id: int) -> list[SentInvitation]:
    params = {"manager": manager_id, "project": project_id}
    if execute_chat(db, """
        SELECT id FROM projects WHERE id = :project AND created_by = :manager AND source = 'manager'
    """, params).first() is None:
        raise HTTPException(404, "Manager project not found.")
    rows = execute_chat(db, """
        SELECT i.id, e.full_name AS employee_name, i.role_name, i.allocation_percent, i.invited_at,
               CASE WHEN i.status = 'PENDING' AND i.expires_at <= CURRENT_TIMESTAMP
                    THEN 'EXPIRED' ELSE i.status END AS status,
               left(coalesce(latest.body, i.message), 160) AS latest_message
        FROM project_invitations i JOIN employees e ON e.id = i.employee_id
        LEFT JOIN LATERAL (
            SELECT body FROM project_invitation_messages m
            WHERE m.invitation_id = i.id ORDER BY created_at DESC, id DESC LIMIT 1
        ) latest ON true
        WHERE i.project_id = :project AND i.invited_by = :manager
        ORDER BY i.invited_at DESC, i.id DESC
    """, params).all()
    return [SentInvitation(**row) for row in rows]
