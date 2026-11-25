"""Assignment regressions using separate connections to a private test schema."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, time, timedelta, timezone
from json import dumps
from threading import Barrier
from time import perf_counter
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
                       CASE WHEN :prestart THEN CAST(:start AS date) - INTERVAL '1 day' ELSE NULL END)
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
    active = next(row for row in result["assignments"] if row["status"] == "ACTIVE" and row["allocation_percent"] == 40)
    assert (active["scheduled_start"], active["scheduled_end"]) == (start.isoformat(), end.isoformat())
    assert (active["visible_start"], active["visible_end"]) == (today.isoformat(), right.isoformat())
    assert any(row["assignment_id"] == active["assignment_id"] and row["visible_start"] == left.isoformat()
               and row["allocation_percent"] is None and row["evidence"] == "partial" for row in result["assignments"])
    completed = assignments["Calendar 3"]
    assert completed["visible_end"] == completed["effective_end"] == today.isoformat()
    cancelled = assignments["Calendar 4"]
    assert cancelled["status"] == "CANCELLED" and cancelled["visible_start"] == cancelled["visible_end"] == left.isoformat()
    assert completed["allocation_percent"] is None and completed["evidence"] == "partial"
    for name in ("Calendar 5", "Calendar 7"):
        row = assignments[name]
        assert row["visible_start"] is None and row["visible_end"] is None and row["interval_note"]
    assert assignments["Calendar 6"]["evidence"] == "partial" and assignments["Calendar 6"]["allocation_percent"] is None
    assert "Calendar 8" not in assignments
    assert not ({"email", "employee_id", "cancellation_reason", "leave"} & active.keys())
    later = request(client, "GET", f"{path}?start={right}&end={right}").json()["assignments"]
    assert not {"Calendar 3", "Calendar 4"} & {item["employee_name"] for item in later}


@pytest.fixture
def workforce_fixture(assignment_api):
    client, engine, today = assignment_api
    start = today + timedelta(days=7 - today.weekday())
    end = start + timedelta(days=6)
    with engine.begin() as db:
        db.exec_driver_sql("""
            CREATE TABLE job_titles(id integer PRIMARY KEY, title text);
            INSERT INTO job_titles VALUES (1,'Software Engineer');
            ALTER TABLE employee_employment ADD COLUMN job_title_id integer;
            UPDATE employee_employment SET job_title_id=1 WHERE employee_id=2;
            INSERT INTO employees(id,email,full_name,hashed_password,role,is_active,created_at)
            VALUES (3,'other-manager@example.com','Other Manager','unused','manager',true,now()),
                   (4,'private@example.com','Unauthorized Person','unused','employee',true,now()),
                   (5,'outside-window@example.com','Outside Window','unused','employee',true,now()),
                   (6,'missing@example.com','Incomplete Records','unused','employee',true,now());
            UPDATE projects SET created_by=3, name='Confidential Foreign Project' WHERE id=2;
            ALTER TABLE employee_employment ADD COLUMN reporting_manager_id integer;
            INSERT INTO employee_employment(employee_id,employment_status,reporting_manager_id)
            VALUES (4,'ACTIVE',1);
        """)
        db.execute(text("""
            INSERT INTO employee_projects(employee_id,project_id,role,start_date,end_date,allocation_percent,assignment_status)
            VALUES (2,1,'Owned Role',:start,:end,30,'ACTIVE'),
                   (2,2,'Confidential Role',:later,:end,20,'ACTIVE'),
                   (2,3,'Archived',:start,:end,90,'COMPLETED'),
                   (4,2,'Private',:start,:end,40,'ACTIVE'),
                   (4,3,'Cancelled',:start,:end,90,'CANCELLED'),
                   (5,1,'Out of window',:outside,:outside,40,'ACTIVE'),
                   (6,1,'Owned Role',:start,:end,NULL,'ACTIVE')
        """), {"start": start, "end": end, "later": start + timedelta(days=2), "outside": end + timedelta(days=7)})
        db.execute(text("""
            INSERT INTO leave_requests(employee_id,start_date,end_date,status)
            VALUES (2,:approved,:approved,'APPROVED'), (2,:pending,:pending,'PENDING_HR')
        """), {"approved": start + timedelta(days=1), "pending": start + timedelta(days=2)})
    return client, engine, start, end


def test_workforce_calendar_enforces_roster_before_search_cursor_and_drilldown(workforce_fixture):
    client, engine, start, end = workforce_fixture
    base = f"/manager/workforce-calendar?start={start}&end={end}"
    assert client.get(base).status_code == 401
    request(client, "GET", base, employee=True, expected=403)
    for query in ("q=Unauthorized", "q=Outside", "cursor=30", "role=Private"):
        assert request(client, "GET", base + "&" + query).json()["employees"] == []
    for employee in (4,5):
        request(client, "GET", base + f"&employee_id={employee}", expected=404)
    future = end + timedelta(days=7)
    request(client, "GET", f"/manager/workforce-calendar?start={future}&end={future}&employee_id=4", expected=404)
    assert request(client, "GET", base + "&role=software").json()["employees"][0]["employee_id"] == 2
    request(client, "GET", f"/manager/workforce-calendar?start={end}&end={start}", expected=422)
    request(client, "GET", f"/manager/workforce-calendar?start={start}&end={start + timedelta(days=92)}", expected=422)

    with engine.begin() as db:
        db.exec_driver_sql("""
            INSERT INTO employees(id,email,full_name,hashed_password,role,is_active,created_at)
            SELECT i, 'roster'||i||'@example.com', 'Roster '||i, 'unused', 'employee', true, now()
            FROM generate_series(10,32) AS i
        """)
        db.execute(text("""
            INSERT INTO employee_projects(employee_id,project_id,role,start_date,end_date,allocation_percent,assignment_status)
            SELECT i,1,'Owned',:start,:end,20,'ACTIVE' FROM generate_series(10,31) AS i
        """), {"start": start, "end": end})
    first = request(client, "GET", base).json()
    second = request(client, "GET", base + f"&cursor={first['next_cursor']}").json()
    assert len(first["employees"]) == 20 and len(second["employees"]) == 4
    assert {row["employee_id"] for row in first["employees"] + second["employees"]} == {2,6,*range(10,32)}
    assert second["next_cursor"] is None

    foreign = client.get(base, headers={"Authorization": f"Bearer {create_access_token(3)}"})
    assert foreign.status_code == 200
    assert [row["employee_id"] for row in foreign.json()["employees"]] == [2,4]


def test_workforce_calendar_marks_historical_allocation_unavailable(workforce_fixture):
    client, engine, start, _ = workforce_fixture
    past = start - timedelta(days=14)
    with engine.begin() as db:
        db.execute(text("UPDATE employee_projects SET start_date=:past WHERE employee_id=2 AND project_id=1"),
                   {"past": past})
    data = request(client, "GET", f"/manager/workforce-calendar?start={past}&end={past}&employee_id=2").json()
    bucket = data["employees"][0]["buckets"][0]
    assert bucket["working_days"] == bucket["unknown_days"] == 1
    assert bucket["average_committed"] is None and bucket["average_remaining"] is None


@pytest.mark.parametrize("granularity", ["day", "week", "month"])
def test_workforce_capacity_rollups_and_foreign_project_redaction(workforce_fixture, granularity):
    client, _, start, end = workforce_fixture
    path = f"/manager/workforce-calendar?start={start}&end={end}&granularity={granularity}"
    data = request(client, "GET", path).json()
    assert data["timezone"] == "Asia/Manila" and data["as_of"]
    known, unknown = data["employees"]
    assert sum(bucket["working_days"] for bucket in known["buckets"]) == 5
    assert all(bucket["average_remaining"] is None for bucket in unknown["buckets"])
    assert sum(bucket["unknown_days"] for bucket in unknown["buckets"]) == 5
    assert sum(bucket["approved_days"] for bucket in known["buckets"]) == 1
    assert sum(bucket["pending_days"] for bucket in known["buckets"]) == 1
    assert sum(bucket["working_days"] for bucket in data["page_buckets"]) == 10
    weekdays = [bucket for bucket in known["buckets"] if bucket["working_days"]]
    assert min(bucket["minimum_remaining"] for bucket in weekdays) == 0
    assert sum(bucket["average_remaining"] * bucket["working_days"] for bucket in weekdays) / 5 == pytest.approx(44, abs=.01)
    if granularity == "day":
        assert [bucket["average_remaining"] for bucket in known["buckets"]] == [70,0,50,50,50,None,None]
        assert [bucket["average_committed"] for bucket in known["buckets"]] == [30,30,50,50,50,None,None]
    detail = request(client, "GET", path + "&employee_id=2").json()
    item = detail["employees"][0]
    assert item["assignments"] == [{"project_name": "Fixture project 1", "role": "Owned Role",
                                   "start": start.isoformat(), "end": end.isoformat(), "allocation": 30}]
    assert "Confidential" not in dumps(detail)
    assert sum(bucket["average_other_committed"] * bucket["working_days"]
               for bucket in item["buckets"] if bucket["working_days"]) == pytest.approx(60, abs=.04)

    weekend = start + timedelta(days=5)
    weekend_data = request(client, "GET", f"/manager/workforce-calendar?start={weekend}&end={end}").json()
    assert weekend_data["page_buckets"][0]["working_days"] == 0
    assert all(weekend_data["page_buckets"][0][field] is None for field in
               ("average_remaining", "minimum_remaining", "average_committed", "average_other_committed"))


@pytest.mark.parametrize("is_active,status", [(False, "ACTIVE"), (True, "ON_LEAVE")])
def test_workforce_keeps_ineligible_roster_workload_without_verified_availability(workforce_fixture, is_active, status):
    client, engine, start, end = workforce_fixture
    with engine.begin() as db:
        db.execute(text("UPDATE employees SET is_active=:active WHERE id=2"), {"active": is_active})
        db.execute(text("UPDATE employee_employment SET employment_status=:status WHERE employee_id=2"),
                   {"status": status})
    for granularity in ("day", "week", "month"):
        path = f"/manager/workforce-calendar?start={start}&end={end}&granularity={granularity}"
        data = request(client, "GET", path).json()
        employee = data["employees"][0]
        detail = request(client, "GET", path + "&employee_id=2").json()["employees"][0]
        assert employee["employee_id"] == 2
        assert detail["assignments"][0]["allocation"] == 30
        assert detail["buckets"] == employee["buckets"]
        working = [bucket for bucket in employee["buckets"] if bucket["working_days"]]
        assert all(bucket["average_committed"] > 0 for bucket in working)
        assert all(bucket["average_remaining"] is None and bucket["minimum_remaining"] is None
                   and bucket["unknown_days"] == bucket["working_days"] for bucket in working)
        assert all(bucket["average_remaining"] is None for bucket in data["page_buckets"])


def test_workforce_page_average_weights_each_applicable_employee_working_day(workforce_fixture):
    client, engine, start, end = workforce_fixture
    hire = start + timedelta(days=2)
    with engine.begin() as db:
        db.execute(text("INSERT INTO employee_employment(employee_id,employment_status,hire_date) VALUES(6,'ACTIVE',:hire)"),
                   {"hire": hire})
        db.execute(text("INSERT INTO employee_availability VALUES(6,'BENCH',NULL)"))
        db.execute(text("UPDATE employee_projects SET allocation_percent=60 WHERE employee_id=6"))
    data = request(client, "GET", f"/manager/workforce-calendar?start={start}&end={end}&granularity=week").json()
    assert [(row["buckets"][0]["working_days"], row["buckets"][0]["average_remaining"])
            for row in data["employees"]] == [(5, 44), (3, 40)]
    page = data["page_buckets"][0]
    assert (page["working_days"], page["unknown_days"], page["average_remaining"], page["minimum_remaining"]) == (8, 0, 42.5, 0)


def test_workforce_bucket_crossing_earliest_availability_marks_partial_evidence(workforce_fixture):
    client, engine, start, end = workforce_fixture
    earliest = start + timedelta(days=2)
    with engine.begin() as db:
        db.execute(text("UPDATE employee_availability SET earliest_available_date=:earliest WHERE employee_id=2"),
                   {"earliest": earliest})
    path = f"/manager/workforce-calendar?end={end}&employee_id=2"
    week = request(client, "GET", path + f"&start={start}").json()["page_buckets"][0]
    assert (week["working_days"], week["unknown_days"], week["average_remaining"], week["minimum_remaining"]) == (5, 2, None, None)
    days = request(client, "GET", path + f"&start={start}&granularity=day").json()["page_buckets"]
    assert [day["average_remaining"] for day in days] == [None, None, 50, 50, 50, None, None]
    verified = request(client, "GET", path + f"&start={earliest}").json()["page_buckets"][0]
    assert (verified["working_days"], verified["unknown_days"], verified["average_remaining"], verified["minimum_remaining"]) == (3, 0, 50, 50)


@pytest.mark.parametrize("action", ["COMPLETED", "CANCELLED"])
def test_calendar_reconstructs_accepted_terms_and_keeps_foreign_history_private(workforce_fixture, action):
    client, engine, future, _ = workforce_fixture
    today = today_in_manila()
    monday = today - timedelta(days=today.weekday() + 7)
    wednesday, friday = monday + timedelta(days=2), monday + timedelta(days=4)
    # 16:05 UTC on Tuesday is 00:05 Wednesday in Manila.
    change_at = datetime.combine(wednesday - timedelta(days=1), time(16, 5), timezone.utc)
    release_at = change_at + timedelta(days=1)
    with engine.begin() as db:
        db.execute(text("""
            INSERT INTO project_invitations(project_id,employee_id,invited_by,role_name,allocation_percent,status)
            VALUES (1,2,1,'Owned Role',30,'ACCEPTED'),(2,2,3,'Confidential Role',20,'ACCEPTED')
        """))
        db.execute(text("""
            UPDATE employee_projects x SET source_invitation_id=i.id,assigned_at=:assigned,start_date=:monday,
                end_date=:future,allocation_percent=CASE WHEN x.project_id=1 THEN 45 ELSE 20 END,
                lifecycle_version=2,assignment_status=CASE WHEN x.project_id=1 THEN 'ACTIVE' ELSE :action END,
                effective_end_date=CASE WHEN x.project_id=2 THEN :wednesday ELSE NULL END,
                completed_at=CASE WHEN x.project_id=2 AND :action='COMPLETED' THEN :release ELSE NULL END,
                cancelled_at=CASE WHEN x.project_id=2 AND :action='CANCELLED' THEN :release ELSE NULL END
            FROM project_invitations i WHERE i.project_id=x.project_id AND i.employee_id=x.employee_id
        """), dict(assigned=datetime.combine(monday, time(0), timezone.utc), monday=monday, future=future,
                    action=action, wednesday=wednesday, release=release_at))
        db.execute(text("""
            INSERT INTO assignment_change_requests(assignment_id,requested_by,assignment_version,project_version,
                original_start_date,original_end_date,original_allocation,proposed_start_date,proposed_end_date,
                proposed_allocation,status,resolved_at)
            SELECT id,1,1,1,:monday,:future,30,:monday,:future,45,'ACCEPTED',:changed
            FROM employee_projects WHERE project_id=1 AND employee_id=2
        """), dict(monday=monday, future=future, changed=change_at))
    window = f"start={monday}&end={friday}"
    project = request(client, "GET", f"/manager/projects/1/staffing-calendar?{window}").json()["assignments"]
    assert [(row["visible_start"], row["allocation_percent"], row["evidence"]) for row in project] == [
        (monday.isoformat(), 30, "verified"), (wednesday.isoformat(), 45, "verified")]
    foreign = client.get(f"/manager/projects/2/staffing-calendar?{window}",
                         headers={"Authorization": f"Bearer {create_access_token(3)}"})
    assert foreign.status_code == 200
    terminal = next(row for row in foreign.json()["assignments"] if row["employee_name"] == "Fixture Employee")
    assert (terminal["status"], terminal["visible_end"], terminal["allocation_percent"]) == (action, wednesday.isoformat(), 20)
    request(client, "GET", f"/manager/projects/2/staffing-calendar?{window}", expected=404)
    path = f"/manager/workforce-calendar?{window}&employee_id=2"
    for granularity in ("day", "week", "month"):
        detail = request(client, "GET", path + f"&granularity={granularity}").json()
        employee = detail["employees"][0]
        assert "Confidential" not in dumps(detail)
        assert [entry["allocation"] for entry in employee["assignments"]] == [30, 45]
        buckets = employee["buckets"]
        assert all(bucket["average_remaining"] is None for bucket in buckets)
        assert sum(bucket["working_days"] * bucket["average_committed"] for bucket in buckets if bucket["working_days"]) == pytest.approx(255, abs=.05)
        if granularity == "day":
            assert [bucket["average_other_committed"] for bucket in buckets] == [20, 20, 20, 0, 0]
    unauthorized = client.get(path, headers={"Authorization": f"Bearer {create_access_token(3)}"})
    assert unauthorized.status_code == 404  # The employee's foreign assignment is terminal.


def test_workforce_calendar_batches_a_large_window_and_roster(workforce_fixture):
    client, engine, start, _ = workforce_fixture
    end = start + timedelta(days=91)
    with engine.begin() as db:
        db.exec_driver_sql("""
            INSERT INTO employees(id,email,full_name,hashed_password,role,is_active,created_at)
            SELECT i,'page'||i||'@example.com','Employee '||i,'unused','employee',true,now()
            FROM generate_series(10,159) AS i;
        """)
        db.execute(text("""
            INSERT INTO employee_projects(employee_id,project_id,role,start_date,end_date,allocation_percent,assignment_status)
            SELECT i,project,'Engineer',:start,:end,20,CASE WHEN project=3 THEN 'COMPLETED' ELSE 'ACTIVE' END
            FROM generate_series(10,159) AS i CROSS JOIN generate_series(1,3) AS project
        """), {"start": start, "end": end})
    sql_times = []

    def started(conn, cursor, statement, parameters, context, executemany):
        if "WITH roster AS" in statement:
            context.calendar_started = perf_counter()

    def finished(conn, cursor, statement, parameters, context, executemany):
        if hasattr(context, "calendar_started"):
            sql_times.append((perf_counter() - context.calendar_started) * 1000)

    event.listen(engine, "before_cursor_execute", started)
    event.listen(engine, "after_cursor_execute", finished)
    try:
        path = f"/manager/workforce-calendar?start={start}&end={end}&granularity=day"
        started_at = perf_counter()
        first = request(client, "GET", path).json()
        second = request(client, "GET", path + f"&cursor={first['next_cursor']}").json()
        elapsed = (perf_counter() - started_at) * 1000
    finally:
        event.remove(engine, "before_cursor_execute", started)
        event.remove(engine, "after_cursor_execute", finished)
    assert len(sql_times) == 2
    assert [row["employee_id"] for row in first["employees"] + second["employees"]] == [2, 5, 6, *range(10, 47)]
    assert len(first["page_buckets"]) == len(second["page_buckets"]) == 92
    print(f"Workforce benchmark: 156 employees, 457 assignments; two 20-row pages, "
          f"SQL {sql_times[0]:.1f}/{sql_times[1]:.1f} ms, {elapsed:.1f} ms total API time")


def test_workforce_analytics_aggregates_only_the_authorized_roster_and_owned_demand(workforce_fixture):
    client, engine, start, end = workforce_fixture
    with engine.begin() as db:
        db.exec_driver_sql("""
          CREATE TABLE skills(id integer PRIMARY KEY, name text);
          CREATE TABLE employee_skills(employee_id integer, skill_id integer);
          CREATE TABLE certifications(employee_id integer, issue_date date, expiration_date date, credential_id text);
          INSERT INTO skills VALUES(1,'Python'),(2,'Private Skill'),(3,'SQL');
          INSERT INTO employee_skills VALUES(2,1),(2,1),(2,3),(4,2),(6,1);
          INSERT INTO certifications VALUES
            (2,current_date-30,current_date+30,'private credential'),
            (2,current_date-30,current_date+30,'second credential'),
            (4,current_date-30,current_date+30,'foreign credential'),
            (6,current_date-30,NULL,'unknown credential');
          UPDATE manager_project_briefs SET details='{"status":"Active","staffing":[
            {"headcount":2,"skills":[{"skill_id":1,"priority":"mandatory"},{"skill_id":3,"priority":"secondary"}]},
            {"headcount":1,"skills":[{"skill_id":1,"priority":"mandatory"}]}
          ]}' WHERE project_id=1;
          UPDATE manager_project_briefs SET details='{"status":"Active","staffing":[
            {"headcount":10,"skills":[{"skill_id":2,"priority":"mandatory"}]}
          ]}' WHERE project_id=2;
        """)
    base = "/manager/workforce-analytics"
    url = f"{base}?start={start}&end={end}"
    assert client.get(url).status_code == 401
    request(client, "GET", url, employee=True, expected=403)
    data = request(client, "GET", url).json()
    assert data["roster_count"] == 2 and data["timezone"] == "Asia/Manila"
    assert data["skills"] == [{"skill": "Python", "employees": 2}, {"skill": "SQL", "employees": 1}]
    assert data["certification"] == {"within_recorded_dates": 1, "uncertain": 1, "no_records": 0}
    assert data["incomplete_plans"] == 1
    assert data["demand"] == [{"skill": "Python", "planned_positions": 3, "available_holders": 0, "unverified_holders": 1}]
    assert all(value not in dumps(data) for value in ("Fixture Employee", "Private Skill", "credential", "Confidential", "employee_id"))
    calendar = request(client, "GET", f"/manager/workforce-calendar?start={start}&end={end}").json()
    assert data["capacity"] == [
        {key: value for key, value in bucket.items() if key != "average_other_committed"}
        for bucket in calendar["page_buckets"]]
    narrower = request(client, "GET", f"{base}?start={start + timedelta(days=2)}&end={end}").json()
    assert narrower["demand"][0]["available_holders"] == 1
    weekend = request(client, "GET", f"{base}?start={end}&end={end}").json()
    assert weekend["capacity"][0]["working_days"] == 0
    assert weekend["capacity"][0]["average_remaining"] is None
    assert weekend["demand"][0]["available_holders"] is None
    past = start - timedelta(days=20)
    historical = request(client, "GET", f"{base}?start={past}&end={past}").json()
    assert historical["roster_count"] == 0 and not historical["demand_available"]
    assert historical["certification"]["within_recorded_dates"] == 0 and historical["demand"] == []
    request(client, "GET", f"{base}?start={start}&end={start + timedelta(days=92)}", expected=422)
    with engine.begin() as db:
        db.exec_driver_sql("""
          INSERT INTO employees(id,email,full_name,hashed_password,role,is_active,created_at)
          SELECT i,'analytics'||i||'@example.com','Analytics fixture '||i,'unused','employee',true,now()
          FROM generate_series(10,33) AS i;
          INSERT INTO employee_skills SELECT i,1 FROM generate_series(10,33) AS i;
        """)
        db.execute(text("""
          INSERT INTO employee_projects(employee_id,project_id,role,start_date,end_date,allocation_percent,assignment_status)
          SELECT i,1,'Engineer',:start,:end,25,'ACTIVE' FROM generate_series(10,33) AS i
        """), {"start": start, "end": end})
    full_roster = request(client, "GET", url).json()
    assert full_roster["roster_count"] == 26
    assert full_roster["skills"][0] == {"skill": "Python", "employees": 26}
    assert full_roster["certification"] == {"within_recorded_dates": 1, "uncertain": 1, "no_records": 24}
    with engine.begin() as db:
        db.exec_driver_sql("""
          UPDATE employee_projects SET assignment_status='ACTIVE', allocation_percent=10
          WHERE project_id=3 AND employee_id=2;
          UPDATE manager_project_briefs SET details='{"status":"Active","staffing":[
            {"headcount":2,"skills":[{"skill_id":3,"priority":"mandatory"}]}]}' WHERE project_id=3;
          INSERT INTO projects(id,name,created_by,source,version,start_date,end_date,created_at,status)
          SELECT 4,'Empty plan',created_by,source,version,start_date,end_date,now(),status FROM projects WHERE id=3;
          INSERT INTO manager_project_briefs SELECT 4,details FROM manager_project_briefs WHERE project_id=3;
        """)
    scoped = request(client, "GET", url + "&project_id=3&employee_id=4&q=Private&cursor=999").json()
    assert scoped["roster_count"] == 1
    assert scoped["skills"] == [{"skill": "Python", "employees": 1}, {"skill": "SQL", "employees": 1}]
    assert scoped["summary"] == {"working_days": 5, "average_committed": 52, "average_remaining": 36}
    assert scoped["demand"] == [{"skill": "SQL", "planned_positions": 2, "available_holders": 0, "unverified_holders": 0}]
    assert "Confidential" not in dumps(scoped)
    assert request(client, "GET", url).json()["roster_count"] == 26
    empty = request(client, "GET", url + "&project_id=4").json()
    assert empty["roster_count"] == 0 and empty["summary"]["average_committed"] is None
    assert empty["demand"][0]["planned_positions"] == 2 and empty["demand"][0]["available_holders"] is None
    for project_id in (2, 999):
        request(client, "GET", url + f"&project_id={project_id}", expected=404)
    for project_id in ("bogus", 0, 2147483648):
        request(client, "GET", url + f"&project_id={project_id}", expected=422)
    with engine.begin() as db:
        db.exec_driver_sql("""
          UPDATE employee_projects SET allocation_percent=49 WHERE project_id=3 AND employee_id=2;
          UPDATE manager_project_briefs SET details='{"status":"Active","staffing":[
            {"headcount":2,"skills":[{"skill_id":3,"priority":"mandatory"},{"skill_id":1,"priority":"mandatory"}]}]}'
          WHERE project_id=3;
        """)
    low_capacity = request(client, "GET", f"{base}?start={start + timedelta(days=2)}&end={end}&project_id=3").json()
    assert low_capacity["summary"]["average_remaining"] == 1
    assert [(row["skill"], row["available_holders"]) for row in low_capacity["demand"]] == [("Python", 1), ("SQL", 1)]
    assert low_capacity["roster_count"] == 1
    with engine.begin() as db:
        db.execute(text("UPDATE employee_projects SET start_date=:past WHERE employee_id=2"), {"past": past})
    historical_scope = request(client, "GET", f"{base}?start={past}&end={past + timedelta(days=4)}&project_id=3").json()
    assert historical_scope["roster_count"] == 1
    assert historical_scope["summary"]["average_committed"] is None
    assert historical_scope["summary"]["average_remaining"] is None
    assert "Confidential" not in dumps(historical_scope)
