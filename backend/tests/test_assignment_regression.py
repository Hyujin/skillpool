"""Assignment regressions using separate connections to a private test schema."""

from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from json import dumps
from threading import Barrier
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import Session

from app.core.security import create_access_token
from app.main import app
from app.modules.auth.router import get_db
from app.modules.manager.assignment_lifecycle import today_in_manila

# Only the tables needed by the real invitation and assignment endpoints.
# Fixture DDL is scoped to a unique schema, with no application migrations.
SCHEMA = """
CREATE TABLE employees (LIKE public.employees INCLUDING CONSTRAINTS);
CREATE TABLE projects (LIKE public.projects INCLUDING CONSTRAINTS);
ALTER TABLE employees ADD PRIMARY KEY (id);
ALTER TABLE projects ADD PRIMARY KEY (id);
ALTER TABLE projects ADD COLUMN IF NOT EXISTS manager_id int, ADD COLUMN IF NOT EXISTS office_location_id int,
 ADD COLUMN IF NOT EXISTS work_arrangement varchar(20), ADD COLUMN IF NOT EXISTS status varchar(30);
CREATE TABLE manager_project_briefs(project_id int PRIMARY KEY REFERENCES projects, details json NOT NULL);
CREATE TABLE employee_employment(employee_id int PRIMARY KEY REFERENCES employees,
 employment_status varchar(30), hire_date date, separation_date date);
CREATE TABLE employee_availability(employee_id int PRIMARY KEY REFERENCES employees,
 availability_status varchar(30), earliest_available_date date);
CREATE TABLE leave_requests(employee_id int REFERENCES employees, start_date date, end_date date, status varchar(30));
CREATE TABLE project_invitations(id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 project_id int REFERENCES projects, employee_id int REFERENCES employees, invited_by int REFERENCES employees,
 role_name varchar(150), allocation_percent smallint CHECK (allocation_percent BETWEEN 1 AND 100),
 message varchar(1000), status varchar(20) DEFAULT 'PENDING', invited_at timestamptz DEFAULT now(),
 responded_at timestamptz, expires_at timestamptz);
CREATE UNIQUE INDEX ON project_invitations(project_id,employee_id,lower(btrim(role_name))) WHERE status='PENDING';
CREATE TABLE invitation_assignment_proposals(invitation_id bigint PRIMARY KEY REFERENCES project_invitations,
 proposal_id uuid UNIQUE, project_version int, start_date date, end_date date, accepted_at timestamptz);
CREATE TABLE employee_projects(id int GENERATED ALWAYS AS IDENTITY PRIMARY KEY, employee_id int REFERENCES employees,
 project_id int REFERENCES projects, role varchar(150), responsibilities varchar(2000), assigned_at timestamptz DEFAULT now(),
 start_date date, end_date date, allocation_percent numeric(5,2), assignment_status varchar(25) DEFAULT 'UNKNOWN',
 source_invitation_id bigint UNIQUE REFERENCES project_invitations, lifecycle_version int DEFAULT 1,
 completed_at timestamptz, cancelled_at timestamptz, effective_end_date date, cancellation_reason varchar(1000),
 UNIQUE(employee_id,project_id));
CREATE TABLE assignment_change_requests(id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 assignment_id int REFERENCES employee_projects, requested_by int REFERENCES employees, assignment_version int,
 project_version int, original_start_date date, original_end_date date, original_allocation numeric(5,2),
 proposed_start_date date, proposed_end_date date, proposed_allocation smallint CHECK (proposed_allocation BETWEEN 1 AND 100),
 status varchar(20) DEFAULT 'PENDING', created_at timestamptz DEFAULT now(), resolved_at timestamptz);
CREATE UNIQUE INDEX ON assignment_change_requests(assignment_id) WHERE status='PENDING';
"""


@pytest.fixture
def assignment_api(test_database):
    assert test_database.url.database == "teyvatcore_test"
    schema = "assignment_test_" + uuid4().hex
    scoped = create_engine(test_database.url, connect_args={
        "options": f"-c search_path={schema},pg_catalog -c statement_timeout=15000",
    })
    with test_database.begin() as setup:
        assert setup.scalar(text("SELECT current_database()")) == "teyvatcore_test"
        setup.exec_driver_sql(f'CREATE SCHEMA "{schema}"')
    try:
        today = today_in_manila()
        start, end = today - timedelta(days=7), today + timedelta(days=40)
        with scoped.begin() as setup:
            setup.exec_driver_sql(SCHEMA)
            setup.exec_driver_sql("""
                INSERT INTO employees(id,email,full_name,hashed_password,role,is_active,created_at) VALUES
                  (1,'manager@example.com','Fixture Manager','unused','manager',true,now()),
                  (2,'employee@example.com','Fixture Employee','unused','employee',true,now());
            """)
            for project in range(1, 4):
                setup.execute(text("""
                    INSERT INTO projects(id,name,created_by,source,version,start_date,end_date,created_at,status)
                    VALUES(:id,:name,1,'manager',1,:start,:end,now(),'ACTIVE')
                """), {"id": project, "name": f"Fixture project {project}", "start": start, "end": end})
                setup.execute(text("INSERT INTO manager_project_briefs VALUES(:id,cast(:brief AS json))"), {
                    "id": project, "brief": dumps({"status": "Active", "staffing": [{"role": "Engineer", "headcount": 1}]}),
                })
            setup.execute(text("INSERT INTO employee_employment VALUES(2,'ACTIVE',:hire,NULL)"),
                          {"hire": start - timedelta(days=30)})
            setup.exec_driver_sql("INSERT INTO employee_availability VALUES(2,'BENCH',NULL)")

        def session():
            with Session(scoped) as db:
                yield db

        overrides = app.dependency_overrides.copy()
        app.dependency_overrides[get_db] = session
        try:
            with TestClient(app) as client:
                yield client, scoped, today
        finally:
            app.dependency_overrides.clear()
            app.dependency_overrides.update(overrides)
    finally:
        scoped.dispose()
        # Only this test's generated schema is eligible for cleanup.
        with test_database.begin() as cleanup:
            cleanup.exec_driver_sql(f'DROP SCHEMA "{schema}" CASCADE')


def request(client, method, path, *, employee=False, body=None, expected=200):
    response = client.request(method, path, headers={
        "Authorization": f"Bearer {create_access_token(2 if employee else 1)}",
    }, json=body)
    if expected is not None:
        assert response.status_code == expected, response.text
    return response


def prepare(client, project, allocation, start, end):
    invitation = request(client, "POST", f"/manager/projects/{project}/invitations", body={
        "employee_id": 2, "project_version": 1, "staffing_index": 0, "role": "Engineer", "allocation": allocation,
    }, expected=201).json()["id"]
    employee_path = f"/projects/me/invitations/{invitation}"
    base = f"/manager/invitations/{invitation}/assignment"
    dates = {"project_version": 1, "start_date": start.isoformat(), "end_date": end.isoformat()}
    request(client, "PATCH", employee_path, employee=True, body={"status": "ACCEPTED"})
    request(client, "PUT", base + "-proposal", body=dates, expected=204)
    result = request(client, "POST", base + "-preview", body=dates).json()
    ref = {"proposal_id": result["proposal"]["proposal_id"]}
    request(client, "POST", employee_path + "/assignment-dates", employee=True, body=ref, expected=204)
    return invitation, base, dates, ref


@pytest.mark.parametrize("operation", ["confirm", "accept_change"])
def test_competing_assignment_requests_cannot_overbook(assignment_api, operation):
    client, engine, today = assignment_api
    start, end = today + timedelta(days=7), today + timedelta(days=40)
    requests = []
    for project in (1, 2):
        _, base, dates, ref = prepare(client, project, 60 if operation == "confirm" else 30, start, end)
        if operation == "confirm":
            requests.append((base, ref))
        else:
            assignment = request(client, "POST", base, body=ref).json()["assignment_id"]
            change = request(client, "POST", f"/manager/assignments/{assignment}/changes", body={
                **dates, "assignment_version": 1, "allocation": 60,
            }).json()["change_id"]
            requests.append((f"/projects/me/assignment-changes/{change}/response", {"decision": "ACCEPTED"}))

    barrier = Barrier(2)
    connections = []

    def align_employee_locks(connection, cursor, statement, parameters, context, executemany):
        if "SELECT id FROM employees" in statement and "FOR UPDATE" in statement:
            connections.append(cursor.connection.info.backend_pid)
            barrier.wait(timeout=8)

    def submit(arguments):
        path, body = arguments
        return request(client, "POST", path, employee=operation == "accept_change", body=body, expected=None)

    event.listen(engine, "before_cursor_execute", align_employee_locks)
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            responses = list(pool.map(submit, requests))
    finally:
        event.remove(engine, "before_cursor_execute", align_employee_locks)

    assert len(connections) == len(set(connections)) == 2
    expected_success = 200 if operation == "confirm" else 204
    assert sorted(response.status_code for response in responses) == [expected_success, 409]
    assert "capacity" in next(response.json()["detail"] for response in responses if response.status_code == 409).lower()
    with engine.connect() as verify:
        allocations = verify.execute(text("""
            SELECT allocation_percent FROM employee_projects WHERE assignment_status='ACTIVE' ORDER BY allocation_percent
        """)).scalars().all()
        assert allocations == ([60] if operation == "confirm" else [30, 60])
        if operation == "accept_change":
            assert verify.execute(text("SELECT status FROM assignment_change_requests ORDER BY status")).scalars().all() == [
                "ACCEPTED", "PENDING",
            ]


@pytest.mark.parametrize("action", ["COMPLETED", "CANCELLED"])
def test_terminal_assignment_releases_future_capacity_and_preserves_provenance(assignment_api, action):
    client, engine, today = assignment_api
    future, end = today + timedelta(days=7), today + timedelta(days=40)
    start = today - timedelta(days=7) if action == "COMPLETED" else future
    invitation, base, _, ref = prepare(client, 1, 40, start, end)
    assignment = request(client, "POST", base, body=ref).json()["assignment_id"]
    _, probe, dates, _ = prepare(client, 2, 50, future, end)
    assert request(client, "POST", probe + "-preview", body=dates).json()["minimum_percent"] == 60

    terminal = {"action": action, "assignment_version": 1, "reason": "Fixture cancellation" if action == "CANCELLED" else None}
    request(client, "POST", f"/manager/assignments/{assignment}/finalize", body=terminal, expected=204)
    assert request(client, "POST", probe + "-preview", body=dates).json()["minimum_percent"] == 100
    assert request(client, "POST", base, body=ref).json() == {"assignment_id": assignment}
    project = next(row for row in request(client, "GET", "/projects/me", employee=True).json()
                   if row["assignment_id"] == assignment)
    assert project["assignment_status"] == action
    assert project["assignment_start_date"] == start.isoformat()
    assert project["assignment_end_date"] == end.isoformat()
    assert project["allocation_percent"] == 40
    with engine.connect() as verify:
        assert verify.execute(text("SELECT assignment_status,source_invitation_id FROM employee_projects")).one() == (
            action, invitation,
        )

def test_owned_staffing_calendar_validates_scope_and_date_window(assignment_api):
    client, engine, today = assignment_api
    with engine.begin() as db:
        db.exec_driver_sql("""
            INSERT INTO employees(id,email,full_name,hashed_password,role,is_active,created_at)
            VALUES (3,'other-manager@example.com','Other Manager','unused','manager',true,now())
        """)
    path = "/manager/projects/1/staffing-calendar"
    window = f"?start={today}&end={today}"
    result = request(client, "GET", path + window).json()
    assert result["assignments"] == []
    assert result["project_id"] == 1 and result["timezone"] == "Asia/Manila"
    assert result["project_start"] == (today - timedelta(days=7)).isoformat()
    assert result["project_end"] == (today + timedelta(days=40)).isoformat()
    assert result["as_of"] and result["start"] == result["end"] == today.isoformat()
    request(client, "GET", path + window, employee=True, expected=403)
    foreign = client.get(path + window, headers={"Authorization": f"Bearer {create_access_token(3)}"})
    assert foreign.status_code == 404
    assert client.get(path + window).status_code == 401
    for query in (f"?start={today + timedelta(days=1)}&end={today}",
                  f"?start={today}&end={today + timedelta(days=92)}", f"?start=invalid&end={today}"):
        request(client, "GET", path + query, expected=422)
    request(client, "GET", f"{path}?start={today}&end={today + timedelta(days=91)}")
    with engine.begin() as db:
        db.exec_driver_sql("UPDATE projects SET end_date=NULL WHERE id=1")
    assert request(client, "GET", path + window).json()["project_end"] is None


def test_staffing_calendar_clips_verified_intervals_and_keeps_legacy_evidence_visible(assignment_api):
    client, engine, today = assignment_api
    start, end = today - timedelta(days=3), today + timedelta(days=6)
    with engine.begin() as db:
        for employee in range(3, 9):
            db.execute(text("""
                INSERT INTO employees(id,email,full_name,hashed_password,role,is_active,created_at)
                VALUES(:id,:email,:name,'unused','employee',true,now())
            """), {"id": employee, "email": f"calendar{employee}@example.com", "name": f"Calendar {employee}"})
        for employee, status, effective, allocation in [
            (2, "ACTIVE", None, 40), (3, "COMPLETED", today, 60), (4, "CANCELED", today - timedelta(days=1), 20),
            (5, "COMPLETED", None, 35), (6, "ACTIVE", None, None), (7, "CANCELLED", None, 15),
        ]:
            db.execute(text("""
                INSERT INTO employee_projects(employee_id,project_id,role,start_date,end_date,allocation_percent,
                                              assignment_status,effective_end_date,cancelled_at)
                VALUES(:employee,1,'Engineer',:start,:end,:allocation,:status,:effective,
                       CASE WHEN :prestart THEN now() ELSE NULL END)
            """), {"employee": employee, "start": start, "end": end, "allocation": allocation,
                    "status": status, "effective": effective, "prestart": employee == 7})
        db.execute(text("""
            INSERT INTO employee_projects(employee_id,project_id,role,start_date,end_date,allocation_percent,assignment_status)
            VALUES(8,2,'Other project role',:start,:end,50,'ACTIVE')
        """), {"start": start, "end": end})
        db.exec_driver_sql("""
            INSERT INTO project_invitations(project_id,employee_id,invited_by,role_name,allocation_percent)
            VALUES(1,8,1,'Pending role',60);
            INSERT INTO assignment_change_requests(assignment_id,requested_by,proposed_allocation)
            SELECT id,1,95 FROM employee_projects WHERE project_id=1 AND employee_id=2;
        """)
    path = "/manager/projects/1/staffing-calendar"
    left, right = today - timedelta(days=1), today + timedelta(days=1)
    result = request(client, "GET", f"{path}?start={left}&end={right}").json()
    assignments = {row["employee_name"]: row for row in result["assignments"]}
    active = next(row for row in assignments.values() if row["status"] == "ACTIVE" and row["allocation_percent"] == 40)
    assert (active["scheduled_start"], active["scheduled_end"]) == (start.isoformat(), end.isoformat())
    assert (active["visible_start"], active["visible_end"]) == (left.isoformat(), right.isoformat())
    completed = assignments["Calendar 3"]
    assert completed["visible_end"] == completed["effective_end"] == today.isoformat()
    cancelled = assignments["Calendar 4"]
    assert cancelled["status"] == "CANCELLED" and cancelled["visible_start"] == cancelled["visible_end"] == left.isoformat()
    for name in ("Calendar 5", "Calendar 6", "Calendar 7"):
        row = assignments[name]
        assert row["visible_start"] is None and row["visible_end"] is None and row["interval_note"]
    assert "Calendar 8" not in assignments
    assert not ({"email", "employee_id", "cancellation_reason", "leave"} & active.keys())
    later = request(client, "GET", f"{path}?start={right}&end={right}").json()["assignments"]
    assert not {"Calendar 3", "Calendar 4"} & {item["employee_name"] for item in later}
