"""Owner-scoped invitation inbox, read cursors, and staffing progress."""

from collections import Counter
from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.modules.projects.invitation_chat import execute_chat

InboxFilter = Literal["all", "pending", "accepted", "declined", "unread"]
PAGE_SIZE = 25


class ReadCursor(BaseModel):
    model_config = ConfigDict(extra="forbid")
    message_id: int = Field(strict=True, gt=0, le=9223372036854775807)


def manager_inbox(db: Session, manager_id: int, state: InboxFilter, query: str, page: int):
    escaped = query.replace("!", "!!").replace("%", "!%").replace("_", "!_")
    rows = execute_chat(db, """
        WITH inbox AS (
          SELECT i.id, e.full_name AS employee_name, p.name AS project_name,
                 i.role_name, i.allocation_percent,
                 CASE WHEN i.status = 'PENDING' AND i.expires_at <= CURRENT_TIMESTAMP
                      THEN 'EXPIRED' ELSE i.status END AS status,
                 left(coalesce(latest.body, i.message), 160) AS latest_message,
                 greatest(i.invited_at, latest.created_at, i.responded_at) AS last_activity,
                 EXISTS (
                   SELECT 1 FROM project_invitation_messages m
                   WHERE m.invitation_id = i.id AND m.sender_id = i.employee_id
                     AND m.sender_id <> :manager AND m.id > coalesce(cursor.last_read_message_id, 0)
                 ) AS unread
          FROM project_invitations i
          JOIN projects p ON p.id = i.project_id AND p.created_by = :manager AND p.source = 'manager'
          JOIN employees e ON e.id = i.employee_id
          LEFT JOIN invitation_read_cursors cursor ON cursor.invitation_id = i.id AND cursor.reader_id = :manager
          LEFT JOIN LATERAL (
            SELECT body, created_at FROM project_invitation_messages WHERE invitation_id = i.id
            ORDER BY created_at DESC, id DESC LIMIT 1
          ) latest ON true
          WHERE i.invited_by = :manager
        ), filtered AS (
          SELECT * FROM inbox
          WHERE (:state = 'all' OR (:state = 'unread' AND unread) OR status = upper(:state))
            AND (employee_name ILIKE :pattern ESCAPE '!' OR project_name ILIKE :pattern ESCAPE '!')
          ORDER BY last_activity DESC, id DESC LIMIT :limit OFFSET :offset
        )
        SELECT (SELECT count(*) FROM inbox WHERE unread) AS unread_count,
               coalesce((SELECT jsonb_agg(to_jsonb(filtered) ORDER BY last_activity DESC, id DESC)
                         FROM filtered), '[]'::jsonb) AS items
    """, {"manager": manager_id, "state": state, "pattern": f"%{escaped}%",
           "limit": PAGE_SIZE + 1, "offset": (page - 1) * PAGE_SIZE}).one()
    return {"items": rows["items"][:PAGE_SIZE], "has_more": len(rows["items"]) > PAGE_SIZE,
            "unread_count": rows.unread_count}


def mark_read(db: Session, manager_id: int, invitation_id: int, message_id: int):
    row = execute_chat(db, """
        INSERT INTO invitation_read_cursors (invitation_id, reader_id, last_read_message_id)
        SELECT i.id, :manager, m.id
        FROM project_invitations i
        JOIN projects p ON p.id = i.project_id AND p.created_by = :manager AND p.source = 'manager'
        JOIN project_invitation_messages m ON m.invitation_id = i.id AND m.id = :message
            AND m.sender_id = i.employee_id AND m.sender_id <> :manager
        WHERE i.id = :invitation AND i.invited_by = :manager
        ON CONFLICT (invitation_id, reader_id) DO UPDATE
        SET last_read_message_id = greatest(invitation_read_cursors.last_read_message_id, excluded.last_read_message_id)
        RETURNING invitation_id
    """, {"manager": manager_id, "invitation": invitation_id, "message": message_id}).first()
    if row is None:
        raise HTTPException(404, "Invitation reply not found.")
    db.commit()


def staffing_progress(db: Session, manager_id: int, project_id: int):
    params = {"manager": manager_id, "project": project_id}
    saved = execute_chat(db, """
        SELECT b.details FROM projects p JOIN manager_project_briefs b ON b.project_id = p.id
        WHERE p.id = :project AND p.created_by = :manager AND p.source = 'manager'
    """, params).first()
    if saved is None:
        raise HTTPException(404, "Manager project not found.")
    counts = execute_chat(db, """
        SELECT role_key, status, count(*) AS total FROM (
          SELECT DISTINCT ON (lower(btrim(i.role_name)), i.employee_id)
                 lower(btrim(i.role_name)) AS role_key,
                 CASE WHEN i.status = 'PENDING' AND i.expires_at <= CURRENT_TIMESTAMP
                      THEN 'EXPIRED' ELSE i.status END AS status
          FROM project_invitations i
          WHERE i.project_id = :project AND i.invited_by = :manager AND i.role_name IS NOT NULL
          ORDER BY lower(btrim(i.role_name)), i.employee_id, i.invited_at DESC, i.id DESC
        ) latest GROUP BY role_key, status
    """, params).all()
    by_role = {(row.role_key, row.status): row.total for row in counts}
    assignments = execute_chat(db, """
        SELECT count(DISTINCT employee_id) AS total FROM employee_projects
        WHERE project_id = :project AND assignment_status = 'ACTIVE'
    """, params).one().total
    details = saved.details if isinstance(saved.details, dict) else {}
    entries = details.get("staffing", [])
    roles = {}
    totals = Counter()
    for index, entry in enumerate(entries if isinstance(entries, list) else []):
        if not isinstance(entry, dict):
            continue
        name, headcount = entry.get("role"), entry.get("headcount")
        if not isinstance(name, str) or not name.strip() or type(headcount) is not int or headcount < 1:
            continue
        name = name.strip()
        key = name.lower()
        if key not in roles:
            roles[key] = {"role": name, "staffing_index": index, "needed": 0,
                          **{status.lower(): by_role.get((key, status), 0)
                             for status in ("ACCEPTED", "PENDING", "DECLINED")}}
        roles[key]["needed"] += headcount
    for item in roles.values():
        item["remaining"] = max(0, item["needed"] - item["accepted"])
        totals.update({key: item[key] for key in ("needed", "accepted", "pending", "declined", "remaining")})
    return {**{key: totals[key] for key in ("needed", "accepted", "pending", "declined", "remaining")},
            "assignments": assignments, "roles": list(roles.values())}
