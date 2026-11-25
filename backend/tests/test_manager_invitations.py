"""Phase 1 directory and project invitation behavior on PostgreSQL."""

from pathlib import Path

import pytest
from sqlalchemy import func, select, text

from app.core.security import create_access_token
from app.shared.models import Employee, EmployeeProject

MIGRATION = Path(__file__).resolve().parents[1] / "migrations" / "005_manager_invitations.sql"


@pytest.fixture
def invitation_context(client, db_session):
    connection = db_session.connection()
    # Apply prerequisite DDL and the new migration inside the existing
    # rollback-only test transaction, including a legacy installation shape.
    for path in (MIGRATION.with_name("002_manager_requirement_projections.sql"),
                 MIGRATION.with_name("004_workforce_schema.sql"),
                 MIGRATION.parent.parent / "dev_seed" / "verification_schema.sql", MIGRATION, MIGRATION,
                 MIGRATION.with_name("008_assignment_confirmation.sql"),
                 MIGRATION.with_name("009_assignment_lifecycle.sql")):
        migration = "\n".join(line for line in path.read_text(encoding="utf-8").splitlines()
                              if line not in {"BEGIN;", "COMMIT;"})
        connection.exec_driver_sql(migration, execution_options={"no_parameters": True})
    employees = [
        Employee(full_name=name, email=f"invite-{i}@example.invalid", role=role,
                 hashed_password="unused", is_active=active)
        for i, (name, role, active) in enumerate([
            ("Invitation Owner", "manager", True), ("Other Manager", "manager", True),
            ("Fictional Duplicate", "employee", True), ("Fictional Duplicate", "employee", True),
            ("Fictional Duplicate", "employee", False), ("Fictional Duplicate", "employee", True),
        ])
    ]
    db_session.add_all(employees)
    db_session.flush()
    ids = [employee.id for employee in employees]
    db_session.execute(text("INSERT INTO employee_employment (employee_id, employment_status) VALUES (:id, 'SEPARATED')"),
                       {"id": ids[5]})
    headers = [{"Authorization": f"Bearer {create_access_token(employee_id)}"} for employee_id in ids]
    response = client.post("/manager/projects", headers=headers[0], json={
        "name": "Invitation test project", "start_date": "2027-01-01", "end_date": "2027-02-01",
        "status": "Planning", "staffing": [{"role": "Engineer", "headcount": 1},
                                            {"role": "Reviewer", "headcount": 1}],
    })
    assert response.status_code == 201, response.text
    project = response.json()
    return ids, headers, project["id"], {
        "employee_id": ids[2], "project_version": project["version"], "staffing_index": 0,
        "role": "Engineer", "allocation": 50, "message": "  Help with delivery.  ",
    }


def test_directory_visibility_and_duplicate_names(client, invitation_context):
    ids, headers, _, _ = invitation_context
    url = "/manager/employees"
    assert client.get(url, params={"q": "Duplicate"}).status_code == 401
    assert client.get(url, headers=headers[2], params={"q": "Duplicate"}).status_code == 403
    for query in ("duplicate", "FICTIONAL DUPLICATE"):
        response = client.get(url, headers=headers[0], params={"q": query})
        assert response.status_code == 200
        assert response.json() == [{"employee_id": employee, "display_name": "Fictional Duplicate",
                                    "job_title": None, "seniority": None} for employee in ids[2:4]]
    assert client.get(url, headers=headers[0], params={"q": "%_"}).json() == []


def test_invitation_validates_owner_employee_version_and_role(client, invitation_context):
    ids, headers, project, payload = invitation_context
    url = f"/manager/projects/{project}/invitations"
    assert [item["id"] for item in client.get("/manager/projects", headers=headers[0]).json()] == [project]
    assert client.get("/manager/projects", headers=headers[1]).json() == []
    assert client.post(url, json=payload).status_code == 401
    assert client.post(url, headers=headers[2], json=payload).status_code == 403
    assert client.post(url, headers=headers[1], json=payload).status_code == 404
    assert client.post(url, headers=headers[0], json={**payload, "project_version": 2}).status_code == 409
    for patch in ({"employee_id": ids[4]}, {"employee_id": ids[5]}, {"employee_id": 2147483647},
                  {"role": "Reviewer"}, {"staffing_index": 9}, {"allocation": 0}, {"allocation": 101},
                  {"allocation": 2.5}, {"invited_by": ids[1]}):
        response = client.post(url, headers=headers[0], json={**payload, **patch})
        assert response.status_code == 422, (patch, response.text)


def test_invitation_persists_without_assigning_and_blocks_only_same_pending_role(client, db_session, invitation_context):
    ids, headers, project, payload = invitation_context
    url = f"/manager/projects/{project}/invitations"
    response = client.post(url, headers=headers[0], json=payload)
    assert response.status_code == 201, response.text
    created = response.json()
    row = db_session.execute(text("""
        SELECT employee_id, invited_by, project_id, role_name, allocation_percent, message, status, invited_at
        FROM project_invitations WHERE id=:id
    """), {"id": created["id"]}).one()
    assert tuple(row)[:-1] == (ids[2], ids[0], project, "Engineer", 50, "Help with delivery.", "PENDING")
    assert created["invited_at"] and row.invited_at.tzinfo is not None
    duplicate = client.post(url, headers=headers[0], json={**payload, "allocation": 25})
    assert duplicate.status_code == 409
    distinct = client.post(url, headers=headers[0], json={**payload, "staffing_index": 1, "role": "Reviewer", "message": " "})
    assert distinct.status_code == 201
    assert db_session.execute(text("SELECT message FROM project_invitations WHERE id=:id"),
                              {"id": distinct.json()["id"]}).one().message is None
    assert db_session.scalar(select(func.count()).select_from(EmployeeProject).where(EmployeeProject.project_id == project)) == 0


def test_directory_selects_only_public_job_details_and_caps_results(client, db_session, invitation_context):
    _, headers, _, _ = invitation_context
    people = [Employee(full_name=f"Bounded Fixture {i:02}", email=f"bounded-{i}@example.invalid",
                       role="employee", hashed_password="unused", is_active=True) for i in range(30)]
    db_session.add_all(people)
    db_session.flush()
    title = db_session.execute(text("INSERT INTO job_titles (title) VALUES ('Fixture Engineer') RETURNING id")).scalar_one()
    db_session.execute(text("INSERT INTO employee_employment (employee_id, job_title_id, seniority) VALUES (:id, :title, 'MID')"),
                       {"id": people[0].id, "title": title})
    response = client.get("/manager/employees", headers=headers[0], params={"q": "BoUnDeD"})
    assert response.status_code == 200
    data = response.json()
    assert len(data) == 25
    assert data[0] == {"employee_id": people[0].id, "display_name": "Bounded Fixture 00",
                       "job_title": "Fixture Engineer", "seniority": "MID"}
    assert client.get("/manager/employees", headers=headers[0], params={"q": "  "}).status_code == 422


def test_unmigrated_invitation_storage_returns_readable_failure(client, db_session, invitation_context):
    _, headers, project, payload = invitation_context
    db_session.execute(text("ALTER TABLE project_invitations RENAME COLUMN role_name TO legacy_test_role_name"))
    response = client.post(f"/manager/projects/{project}/invitations", json=payload,
                           headers={**headers[0], "Origin": "http://localhost:5173"})
    assert response.status_code == 503
    assert response.headers["access-control-allow-origin"] == "http://localhost:5173"
    assert response.json() == {"detail": "Invitations are unavailable until the database upgrade is applied."}
    assert db_session.execute(text("SELECT count(*) FROM project_invitations WHERE project_id=:id"),
                              {"id": project}).scalar_one() == 0


def test_employee_inbox_is_private_and_accepts_or_declines_without_assigning(client, db_session, invitation_context):
    ids, headers, project, payload = invitation_context
    create = f"/manager/projects/{project}/invitations"
    inbox = "/projects/me/invitations"
    first = client.post(create, headers=headers[0], json=payload).json()["id"]
    second = client.post(create, headers=headers[0], json={**payload, "staffing_index": 1, "role": "Reviewer"}).json()["id"]
    third = client.post(create, headers=headers[0], json={**payload, "employee_id": ids[3]}).json()["id"]
    assert client.get(inbox).status_code == 401
    assert client.get(inbox, headers=headers[0]).json() == []
    invitations = client.get(inbox, headers=headers[2]).json()
    assert {row["id"] for row in invitations} == {first, second}
    details = next(row for row in invitations if row["id"] == first)
    assert (details["project_name"], details["manager_name"], details["role_name"], details["allocation_percent"],
            details["message"], details["status"], details["responded_at"]) == (
        "Invitation test project", "Invitation Owner", "Engineer", 50, "Help with delivery.", "PENDING", None)
    assert client.patch(f"{inbox}/{third}", headers=headers[2], json={"status": "ACCEPTED"}).status_code == 404
    assert client.patch(f"{inbox}/{first}", headers=headers[2], json={"status": "PENDING"}).status_code == 422
    for invitation, target in ((first, "ACCEPTED"), (second, "DECLINED")):
        response = client.patch(f"{inbox}/{invitation}", headers=headers[2], json={"status": target})
        assert response.status_code == 200, response.text
        row = response.json()
        assert row["status"] == target and row["responded_at"]
        assert client.patch(f"{inbox}/{invitation}", headers=headers[2], json={"status": target}).json() == row
        opposite = "DECLINED" if target == "ACCEPTED" else "ACCEPTED"
        assert client.patch(f"{inbox}/{invitation}", headers=headers[2], json={"status": opposite}).status_code == 409
        stored = db_session.execute(text("SELECT status, responded_at FROM project_invitations WHERE id=:id"),
                                    {"id": invitation}).one()
        assert stored.status == target and stored.responded_at is not None
    assert db_session.scalar(select(func.count()).select_from(EmployeeProject).where(EmployeeProject.project_id == project)) == 0


def test_expired_invitation_cannot_be_accepted(client, db_session, invitation_context):
    _, headers, project, payload = invitation_context
    invitation = client.post(f"/manager/projects/{project}/invitations", headers=headers[0], json=payload).json()["id"]
    db_session.execute(text("UPDATE project_invitations SET expires_at=now() - interval '1 day' WHERE id=:id"),
                       {"id": invitation})
    inbox = "/projects/me/invitations"
    assert client.get(inbox, headers=headers[2]).json()[0]["status"] == "EXPIRED"
    assert client.patch(f"{inbox}/{invitation}", headers=headers[2], json={"status": "ACCEPTED"}).status_code == 409


def test_invitation_conversation_is_persistent_ordered_private_and_read_only_after_response(
    client, db_session, invitation_context,
):
    from uuid import uuid4

    ids, headers, project, invitation = invitation_context
    migration = MIGRATION.with_name("006_invitation_messages.sql")
    sql = "\n".join(line for line in migration.read_text(encoding="utf-8").splitlines()
                    if line not in {"BEGIN;", "COMMIT;"})
    db_session.connection().exec_driver_sql(sql)
    db_session.connection().exec_driver_sql(sql)

    sent = f"/manager/projects/{project}/invitations"
    created = client.post(sent, headers=headers[0], json=invitation)
    assert created.status_code == 201, created.text
    invitation_id = created.json()["id"]
    url = f"/projects/invitations/{invitation_id}/messages"
    first = {"body": "  Could we discuss the schedule?  ", "client_message_id": str(uuid4())}
    second = {"body": "Yes, we can start next month.", "client_message_id": str(uuid4())}
    assert client.get(url).status_code == 401
    for outsider in (headers[1], headers[3]):
        assert client.get(url, headers=outsider).status_code == 404
        assert client.post(url, headers=outsider, json=first).status_code == 404
    assert client.get(sent, headers=headers[1]).status_code == 404
    assert client.get(sent, headers=headers[2]).status_code == 403
    for body in ("  ", "x" * 2001, "x\x00y"):
        assert client.post(url, headers=headers[2], json={**first, "body": body}).status_code == 422

    employee_message = client.post(url, headers=headers[2], json=first)
    assert employee_message.status_code == 200, employee_message.text
    assert client.post(url, headers=headers[2], json=first).json() == employee_message.json()
    assert client.post(url, headers=headers[2], json={**first, "body": "Different"}).status_code == 409
    manager_message = client.post(url, headers=headers[0], json=second)
    assert manager_message.status_code == 200
    thread = client.get(url, headers=headers[2]).json()
    assert thread["status"] == "PENDING"
    assert [message["body"] for message in thread["messages"]] == [
        "Help with delivery.", first["body"].strip(), second["body"],
    ]
    assert [message["outgoing"] for message in thread["messages"]] == [False, True, False]
    assert thread["messages"][1]["created_at"] <= thread["messages"][2]["created_at"]
    assert client.get(sent, headers=headers[0]).json()[0]["latest_message"] == second["body"]

    response = client.patch(f"/projects/me/invitations/{invitation_id}", headers=headers[2], json={"status": "ACCEPTED"})
    assert response.status_code == 200
    for participant in (headers[0], headers[2]):
        final = client.get(url, headers=participant).json()
        assert final["status"] == "ACCEPTED" and len(final["messages"]) == 3
        assert client.post(url, headers=participant, json={**second, "client_message_id": str(uuid4())}).status_code == 409
    assert client.post(url, headers=headers[0], json=second).json() == manager_message.json()

    rows = db_session.execute(text("""
        SELECT invitation_id, sender_id, body FROM project_invitation_messages
        WHERE invitation_id = :id ORDER BY created_at, id
    """), {"id": invitation_id}).all()
    assert rows == [(invitation_id, ids[2], first["body"].strip()), (invitation_id, ids[0], second["body"])]
    assert db_session.scalar(select(func.count()).select_from(EmployeeProject).where(EmployeeProject.project_id == project)) == 0


def test_manager_inbox_aggregates_owned_projects_and_reads_only_rendered_employee_replies(
    client, db_session, invitation_context,
):
    from uuid import uuid4

    ids, headers, first_project, payload = invitation_context
    for name in ("006_invitation_messages.sql", "007_invitation_read_cursors.sql"):
        sql = "\n".join(line for line in MIGRATION.with_name(name).read_text(encoding="utf-8").splitlines()
                        if line not in {"BEGIN;", "COMMIT;"})
        db_session.connection().exec_driver_sql(sql)
    def project(owner, name):
        return client.post("/manager/projects", headers=headers[owner], json={
            "name": name, "start_date": "2027-01-01", "end_date": "2027-02-01",
            "staffing": [{"role": "Engineer", "headcount": 1}],
        }).json()["id"]
    second = project(0, "Another owned project")
    other = project(1, "Other manager's project")
    def invite(project_id, owner):
        return client.post(f"/manager/projects/{project_id}/invitations", headers=headers[owner], json=payload).json()["id"]
    initial, another, foreign = invite(first_project, 0), invite(second, 0), invite(other, 1)
    def message(invitation_id, author):
        return client.post(f"/projects/invitations/{invitation_id}/messages", headers=headers[author],
                           json={"body": "Fixture reply", "client_message_id": str(uuid4())}).json()["id"]
    first = message(initial, 2)
    newer = message(initial, 2)
    outgoing = message(another, 0)
    foreign_reply = message(foreign, 2)
    inbox = "/manager/invitations"
    assert client.get(inbox, headers=headers[2]).status_code == 403
    assert {row["id"] for row in client.get(inbox, headers=headers[0]).json()["items"]} == {initial, another}
    assert client.get(inbox, headers=headers[0], params={"state": "pending", "q": "another OWNED"}).json()["items"][0]["id"] == another
    assert client.get(inbox, headers=headers[0], params={"state": "unread"}).json()["unread_count"] == 1
    def mark(invitation_id, message_id, actor=0):
        return client.post(f"{inbox}/{invitation_id}/read", headers=headers[actor], json={"message_id": message_id})
    assert mark(initial, first, 2).status_code == 403
    assert mark(another, outgoing).status_code == 404
    assert mark(foreign, foreign_reply).status_code == 404
    assert mark(initial, first).status_code == 204
    assert client.get(inbox, headers=headers[0], params={"state": "unread"}).json()["unread_count"] == 1
    assert mark(initial, newer).status_code == 204
    assert mark(initial, first).status_code == 204
    assert client.get(inbox, headers=headers[0], params={"state": "unread"}).json() == {
        "items": [], "has_more": False, "unread_count": 0,
    }
    assert client.get(inbox, headers=headers[1]).json()["unread_count"] == 1
    assert client.get("/projects/me/invitations", headers=headers[2]).json()[0]["status"] == "PENDING"
    assert db_session.scalar(select(func.count()).select_from(EmployeeProject).where(EmployeeProject.project_id == first_project)) == 0


def test_staffing_progress_counts_latest_role_employee_pair_and_assignments_separately(
    client, db_session, invitation_context,
):
    ids, headers, project, _ = invitation_context
    path = f"/manager/projects/{project}/staffing-progress"
    assert client.get(path, headers=headers[1]).status_code == 404
    assert client.get(path, headers=headers[2]).status_code == 403
    empty = client.get(path, headers=headers[0]).json()
    assert (empty["needed"], empty["accepted"], empty["remaining"], empty["assignments"]) == (2, 0, 2, 0)
    for employee, role, status in [
        (ids[2], "Engineer", "ACCEPTED"), (ids[2], " engineer ", "ACCEPTED"),
        (ids[3], "Engineer", "ACCEPTED"), (ids[4], "Engineer", "DECLINED"),
        (ids[4], "Engineer", "PENDING"), (ids[2], "Reviewer", "PENDING"),
        (ids[3], "Reviewer", "PENDING"), (ids[4], "Reviewer", "DECLINED"),
        (ids[5], "Former role", "ACCEPTED"),
    ]:
        db_session.execute(text("""
            INSERT INTO project_invitations (project_id,employee_id,invited_by,role_name,allocation_percent,status)
            VALUES (:project,:employee,:manager,:role,50,:status)
        """), {"project": project, "employee": employee, "manager": ids[0], "role": role, "status": status})
    db_session.execute(text("""
        INSERT INTO employee_projects (project_id,employee_id,role,assignment_status)
        VALUES (:project,:employee,'Engineer','ACTIVE')
    """), {"project": project, "employee": ids[2]})
    result = client.get(path, headers=headers[0]).json()
    assert {k: v for k, v in result.items() if k != "roles"} == {
        "needed": 2, "accepted": 2, "pending": 3, "declined": 1, "remaining": 1, "assignments": 1,
    }
    assert [(row["role"], row["accepted"], row["pending"], row["remaining"]) for row in result["roles"]] == [
        ("Engineer", 2, 1, 0), ("Reviewer", 0, 2, 1),
    ]
    db_session.execute(text("UPDATE manager_project_briefs SET details='{}' WHERE project_id=:project"), {"project": project})
    assert client.get(path, headers=headers[0]).json() == {
        "needed": 0, "accepted": 0, "pending": 0, "declined": 0, "remaining": 0, "assignments": 1, "roles": [],
    }


def test_assignment_requires_consent_rechecks_capacity_and_preserves_terms(client, db_session, invitation_context):
    from datetime import date, timedelta
    from uuid import uuid4

    ids, headers, _, initial_payload = invitation_context
    start = date.today() + timedelta(days=21)
    start += timedelta(days=(-start.weekday()) % 7)
    end = start + timedelta(days=4)
    project_body = {
        "name": "Phase 2 target", "start_date": start.isoformat(), "end_date": end.isoformat(),
        "status": "Planning", "staffing": [{"role": "Engineer", "headcount": 1}],
    }
    project = client.post("/manager/projects", headers=headers[0], json=project_body).json()
    alternate = client.post("/manager/projects", headers=headers[1], json={**project_body, "name": "Overlap"}).json()
    employee = ids[2]
    db_session.execute(text("""INSERT INTO employee_employment (employee_id,hire_date,employment_status)
        VALUES (:id,:hire,'ACTIVE')"""), {"id": employee, "hire": start - timedelta(days=30)})
    db_session.execute(text("INSERT INTO employee_availability(employee_id,availability_status) VALUES (:id,'BENCH')"),
                       {"id": employee})
    invite = f'/manager/projects/{project["id"]}/invitations'
    invitation = client.post(invite, headers=headers[0], json=initial_payload).json()["id"]
    base = f"/manager/invitations/{invitation}/assignment"
    employee_path = f"/projects/me/invitations/{invitation}"
    dates = {"project_version": 1, "start_date": start.isoformat(), "end_date": end.isoformat()}
    assert client.post(base + "-preview", headers=headers[0]).status_code == 409
    assert client.post(base + "-preview", headers=headers[1]).status_code == 404
    assert client.patch(employee_path, headers=headers[2], json={"status": "ACCEPTED"}).status_code == 200
    assert client.post(base, headers=headers[0], json={"proposal_id": str(uuid4())}).status_code == 409
    assert client.put(base + "-proposal", headers=headers[0], json={**dates, "allocation": 40}).status_code == 422
    assert client.put(base + "-proposal", headers=headers[0], json={**dates, "project_version": 2}).status_code == 409
    assert client.put(base + "-proposal", headers=headers[0], json={**dates, "start_date": "2020-01-01"}).status_code == 422
    assert client.put(base + "-proposal", headers=headers[0], json=dates).status_code == 204
    preview = client.post(base + "-preview", headers=headers[0]).json()
    assert (preview["role_name"], preview["allocation_percent"], preview["minimum_percent"]) == ("Engineer", 50, 100)
    reference = {"proposal_id": preview["proposal"]["proposal_id"]}
    assert client.post(base, headers=headers[0], json=reference).status_code == 409
    assert client.post(employee_path + "/assignment-dates", headers=headers[3], json=reference).status_code == 404
    assert client.post(employee_path + "/assignment-dates", headers=headers[2], json=reference).status_code == 204

    leave = db_session.execute(text("INSERT INTO leave_types(code,name) VALUES ('P2','Fixture leave') RETURNING id")).scalar_one()
    db_session.execute(text("""INSERT INTO leave_requests (employee_id, leave_type_id,start_date,end_date,requested_days,status)
        VALUES (:employee,:leave,:start,:start,1,'APPROVED')"""), {"employee": employee, "leave": leave, "start": start})
    assert client.post(base, headers=headers[0], json=reference).status_code == 409
    db_session.execute(text("UPDATE leave_requests SET status='CANCELED' WHERE employee_id=:employee"), {"employee": employee})
    overlap = db_session.execute(text("""
        INSERT INTO employee_projects (employee_id,project_id,role,start_date,end_date,allocation_percent,assignment_status)
        VALUES (:employee,:project,'Existing',:start,:end,60,'ACTIVE') RETURNING id
    """), {"employee": employee, "project": alternate["id"], "start": start, "end": end}).scalar_one()
    assert client.post(base, headers=headers[0], json=reference).status_code == 409
    db_session.execute(text("UPDATE employee_projects SET assignment_status='UNKNOWN' WHERE id=:id"), {"id": overlap})
    assert client.post(base, headers=headers[0], json=reference).status_code == 409
    db_session.execute(text("UPDATE employee_projects SET assignment_status='COMPLETED' WHERE id=:id"), {"id": overlap})

    # Saved project edits invalidate prior date consent even when the dates are unchanged.
    assert client.put(f'/manager/projects/{project["id"]}', headers=headers[0],
                      json={**project_body, "version": 1, "name": "Phase 2 updated"}).status_code == 200
    assert client.post(base, headers=headers[0], json=reference).status_code == 409
    assert client.put(base + "-proposal", headers=headers[0], json={**dates, "project_version": 2}).status_code == 204
    updated = client.post(base + "-preview", headers=headers[0]).json()
    replacement = {"proposal_id": updated["proposal"]["proposal_id"]}
    assert replacement != reference
    assert client.post(employee_path + "/assignment-dates", headers=headers[2], json=reference).status_code == 409
    assert client.post(employee_path + "/assignment-dates", headers=headers[2], json=replacement).status_code == 204
    confirmed = client.post(base, headers=headers[0], json=replacement)
    assert confirmed.status_code == 200, confirmed.text
    assert client.post(base, headers=headers[0], json=replacement).json() == confirmed.json()
    candidates = client.get(f'/manager/projects/{project["id"]}/assignment-candidates', headers=headers[0]).json()
    assert candidates[0]["assignment_id"] == confirmed.json()["assignment_id"]
    progress = client.get(f'/manager/projects/{project["id"]}/staffing-progress', headers=headers[0]).json()
    assert progress["assignments"] == progress["accepted"] == 1
    record = next(row for row in client.get("/projects/me", headers=headers[2]).json() if row["project_id"] == project["id"])
    assert (record["assignment_status"], record["allocation_percent"], record["role"],
            record["assignment_start_date"], record["assignment_end_date"]) == ("ACTIVE", 50, "Engineer", start.isoformat(), end.isoformat())
    competitor = client.post(invite, headers=headers[0], json={**initial_payload, "project_version": 2}).json()["id"]
    assert client.patch(f"/projects/me/invitations/{competitor}", headers=headers[2], json={"status": "ACCEPTED"}).status_code == 200
    assert client.post(f"/manager/invitations/{competitor}/assignment", headers=headers[0], json=reference).status_code == 409


def test_assignment_preview_rejects_declined_and_superseded_invitations(client, invitation_context):
    _, headers, project, payload = invitation_context
    invite = f"/manager/projects/{project}/invitations"
    first = client.post(invite, headers=headers[0], json=payload).json()["id"]
    assert client.patch(f"/projects/me/invitations/{first}", headers=headers[2], json={"status": "DECLINED"}).status_code == 200
    assert client.post(f"/manager/invitations/{first}/assignment-preview", headers=headers[0]).status_code == 409
    second = client.post(invite, headers=headers[0], json=payload).json()["id"]
    assert client.patch(f"/projects/me/invitations/{second}", headers=headers[2], json={"status": "ACCEPTED"}).status_code == 200
    assert client.post(invite, headers=headers[0], json=payload).status_code == 201
    response = client.post(f"/manager/invitations/{second}/assignment-preview", headers=headers[0])
    assert response.status_code == 409
    assert "current" in response.json()["detail"]


def test_assignment_lifecycle_keeps_original_terms_until_consent_and_preserves_history(
    client, db_session, invitation_context,
):
    from datetime import timedelta

    from app.modules.manager.assignment_lifecycle import today_in_manila

    ids, headers, _, _ = invitation_context
    today = today_in_manila()
    start, end = today - timedelta(days=10), today + timedelta(days=30)
    brief = {"name": "Lifecycle fixture", "start_date": start.isoformat(), "end_date": end.isoformat(),
             "status": "Active", "staffing": [{"role": "Engineer", "headcount": 1}]}
    project = client.post("/manager/projects", headers=headers[0], json=brief).json()["id"]
    for employee in ids[2:4]:
        db_session.execute(text("""INSERT INTO employee_employment (employee_id,hire_date,employment_status)
            VALUES (:id,:hire,'ACTIVE')"""), {"id": employee, "hire": start - timedelta(days=30)})
        db_session.execute(text("INSERT INTO employee_availability(employee_id,availability_status) VALUES (:id,'BENCH')"),
                           {"id": employee})
    def activate(employee, begins, project_id=project, allocation=60):
        return db_session.execute(text("""
            INSERT INTO employee_projects (employee_id,project_id,role,start_date,end_date,allocation_percent,assignment_status)
            VALUES (:employee,:project,'Engineer',:start,:end,:allocation,'ACTIVE') RETURNING id
        """), {"employee": employee, "project": project_id, "start": begins, "end": end, "allocation": allocation}).scalar_one()
    first = activate(ids[2], start)
    future = activate(ids[3], today + timedelta(days=5))
    base = f"/manager/assignments/{first}"
    path = f"/manager/projects/{project}/assignments"
    changes = "/projects/me/assignment-changes"
    modify = {"project_version": 1, "assignment_version": 1, "start_date": start.isoformat(),
              "end_date": end.isoformat(), "allocation": 80}
    assert client.get(path, headers=headers[1]).status_code == 404
    assert client.post(base + "/changes", headers=headers[1], json=modify).status_code == 404
    assert client.post(base + "/changes", headers=headers[2], json=modify).status_code == 403
    assert client.post(base + "/changes", headers=headers[0], json={**modify, "allocation": 101}).status_code == 422
    request = client.post(base + "/changes", headers=headers[0], json=modify)
    assert request.status_code == 200, request.text
    change_id = request.json()["change_id"]
    assert client.post(base + "/changes", headers=headers[0], json=modify).json() == {"change_id": change_id}
    assert client.post(base + "/changes", headers=headers[0], json={**modify, "allocation": 70}).status_code == 409
    assert client.get(changes, headers=headers[3]).json() == []
    assert client.get(changes, headers=headers[2]).json()[0]["original_allocation"] == 60
    assert client.post(f"{changes}/{change_id}/response", headers=headers[3], json={"decision": "ACCEPTED"}).status_code == 404
    before = next(row for row in client.get("/projects/me", headers=headers[2]).json() if row["assignment_id"] == first)
    assert (before["allocation_percent"], before["pending_change_id"]) == (60, change_id)
    assert client.post(f"{changes}/{change_id}/response", headers=headers[2], json={"decision": "DECLINED"}).status_code == 204

    replacement = client.post(base + "/changes", headers=headers[0], json=modify).json()["change_id"]
    leave = db_session.execute(text("INSERT INTO leave_types(code,name) VALUES ('P3','Fixture leave') RETURNING id")).scalar_one()
    weekday = today + timedelta(days=(7 - today.weekday()) % 7)
    db_session.execute(text("""INSERT INTO leave_requests(employee_id,leave_type_id,start_date,end_date,requested_days,status)
        VALUES (:employee,:leave,:day,:day,1,'APPROVED')"""), {"employee": ids[2], "leave": leave, "day": weekday})
    assert client.post(f"{changes}/{replacement}/response", headers=headers[2], json={"decision": "ACCEPTED"}).status_code == 409
    db_session.execute(text("UPDATE leave_requests SET status='CANCELED' WHERE employee_id=:employee"), {"employee": ids[2]})
    other = client.post("/manager/projects", headers=headers[0], json={**brief, "name": "Other project"}).json()["id"]
    overlap = activate(ids[2], today, other, allocation=30)
    assert client.post(f"{changes}/{replacement}/response", headers=headers[2], json={"decision": "ACCEPTED"}).status_code == 409
    db_session.execute(text("UPDATE employee_projects SET assignment_status='COMPLETED' WHERE id=:id"), {"id": overlap})
    assert client.post(f"{changes}/{replacement}/response", headers=headers[2], json={"decision": "ACCEPTED"}).status_code == 204
    data = next(row for row in client.get(path, headers=headers[0]).json() if row["id"] == first)
    assert (data["allocation_percent"], data["lifecycle_version"], data["pending_change_id"]) == (80, 2, None)
    assert client.post(base + "/changes", headers=headers[0], json=modify).status_code == 409

    pending = client.post(base + "/changes", headers=headers[0], json={
        **modify, "assignment_version": 2, "allocation": 90,
    }).json()["change_id"]
    terminal = {"action": "COMPLETED", "assignment_version": 2}
    assert client.post(base + "/finalize", headers=headers[1], json=terminal).status_code == 404
    assert client.post(base + "/finalize", headers=headers[0], json=terminal).status_code == 204
    assert client.post(base + "/finalize", headers=headers[0], json=terminal).status_code == 409
    assert client.post(f"{changes}/{pending}/response", headers=headers[2], json={"decision": "ACCEPTED"}).status_code == 409
    assert client.post(f"/manager/assignments/{future}/finalize", headers=headers[0],
                       json={"action": "COMPLETED", "assignment_version": 1}).status_code == 422
    assert client.post(f"/manager/assignments/{future}/finalize", headers=headers[0],
                       json={"action": "CANCELLED", "assignment_version": 1, "reason": "Fixture cancellation"}).status_code == 204
    results = {row["id"]:row for row in client.get(path, headers=headers[0]).json()}
    assert results[first]["status"] == "COMPLETED" and results[first]["completed_at"]
    assert results[first]["effective_end_date"] == (today - timedelta(days=1)).isoformat()
    assert results[first]["end_date"] == end.isoformat() and results[first]["allocation_percent"] == 80
    assert (results[future]["status"],results[future]["effective_end_date"],results[future]["cancellation_reason"]) == (
        "CANCELLED",None,"Fixture cancellation")
    assert results[future]["cancelled_at"]
    assert client.get(f"/manager/projects/{project}/staffing-progress", headers=headers[0]).json()["assignments"] == 0
    saved = next(row for row in client.get("/projects/me", headers=headers[2]).json() if row["assignment_id"] == first)
    assert saved["assignment_status"] == "COMPLETED" and saved["completed_at"]
    assert db_session.execute(text("SELECT original_allocation,proposed_allocation,status FROM assignment_change_requests WHERE id=:id"),
                              {"id": replacement}).one() == (60,80,"ACCEPTED")
