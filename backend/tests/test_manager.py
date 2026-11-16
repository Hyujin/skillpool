"""Manager boundaries and persisted project briefs."""

import pytest
from sqlalchemy import func, select

from app.core.security import create_access_token
from app.modules.auth.router import password_hash
from app.shared.models import Employee, EmployeeProject, ManagerProjectBrief, Project, Skill


@pytest.fixture
def accounts(db_session):
    employees = []
    for name, role in (("owner", "manager"), ("other", "manager"), ("staff", "employee")):
        employee = Employee(email=f"{name}.manager@example.com", full_name=name,
                            hashed_password=password_hash.hash("TestPassword123!"), role=role)
        db_session.add(employee)
        employees.append(employee)
    db_session.flush()
    return [({"Authorization": f"Bearer {create_access_token(e.id)}"}, e) for e in employees]


@pytest.fixture
def brief(db_session):
    skill = Skill(name="Manager test skill", category="Testing")
    db_session.add(skill)
    db_session.flush()
    return {
        "name": "Delivery portal", "client_name": "Example client",
        "description": "Build a portal", "start_date": "2026-12-01", "end_date": "2027-03-01",
        "status": "Planning", "work_arrangement": "Hybrid", "location": "Manila",
        "skills": [{"skill_id": skill.id, "priority": "mandatory", "proficiency": "Advanced"}],
        "staffing": [{"role": "Engineer", "seniority": "Senior", "headcount": 2}],
        "critical_periods": [{"name": "Launch", "start_date": "2027-02-20",
                              "end_date": "2027-03-01", "importance": "critical"}],
    }


def test_manager_project_round_trip(client, accounts, brief, db_session):
    headers, owner = accounts[0]
    response = client.post("/manager/projects", headers=headers, json=brief)
    assert response.status_code == 201, response.text
    project = response.json()
    assert project["created_by"] == owner.id
    assert project["skills"] == brief["skills"]
    assert client.get("/manager/projects", headers=headers).json() == [project]
    # Creating a manager brief does not assign the manager as project staff.
    assert db_session.query(EmployeeProject).filter_by(project_id=project["id"]).count() == 0
    assert project["version"] == 1
    updated = {**brief, "version": project["version"], "status": "Active", "staffing": [], "skills": [], "critical_periods": []}
    response = client.put(f'/manager/projects/{project["id"]}', headers=headers, json=updated)
    assert response.status_code == 200, response.text
    stored = client.get("/manager/projects", headers=headers).json()[0]
    assert stored["status"] == "Active"
    assert stored["version"] == 2
    assert stored["skills"] == stored["staffing"] == stored["critical_periods"] == []


def test_manager_ownership(client, accounts, brief):
    owner, _ = accounts[0]
    other, _ = accounts[1]
    project = client.post("/manager/projects", headers=owner, json=brief).json()
    assert client.get("/manager/projects", headers=other).json() == []
    assert client.put(f'/manager/projects/{project["id"]}', headers=other, json={**brief, "version": 1}).status_code == 404
    assert client.get("/projects/me", headers=owner).json() == []
    assert client.patch(f'/projects/me/{project["id"]}', headers=owner, json={"name": "Changed"}).status_code == 404


@pytest.mark.parametrize("method,path", [("get", "/manager/projects"), ("post", "/manager/projects"), ("put", "/manager/projects/1")])
def test_manager_access_required(client, accounts, brief, method, path):
    kwargs = {} if method == "get" else {"json": {**brief, **({"version": 1} if method == "put" else {})}}
    assert getattr(client, method)(path, **kwargs).status_code == 401
    assert getattr(client, method)(path, headers=accounts[2][0], **kwargs).status_code == 403


@pytest.mark.parametrize("patch", [
    {"name": "   "}, {"end_date": "2026-01-01"}, {"location": " "},
    {"status": "Invalid"}, {"staffing": [{"role": "Engineer", "headcount": 0}]},
    {"skills": [{"skill_id": 2147483647}]},
    {"critical_periods": [{"name": "Launch", "start_date": "2027-04-01", "end_date": "2027-04-02"}]},
    {"created_by": 999}, {"source": "employee"},
])
def test_invalid_manager_briefs(client, accounts, brief, patch):
    response = client.post("/manager/projects", headers=accounts[0][0], json={**brief, **patch})
    assert response.status_code == 422, response.text
    assert client.get("/manager/projects", headers=accounts[0][0]).json() == []


def test_duplicate_skills_rejected(client, accounts, brief):
    brief["skills"] *= 2
    assert client.post("/manager/projects", headers=accounts[0][0], json=brief).status_code == 422


def test_manager_put_preflight(client):
    response = client.options("/manager/projects/1", headers={
        "Origin": "http://localhost:5173", "Access-Control-Request-Method": "PUT",
        "Access-Control-Request-Headers": "authorization,content-type",
    })
    assert response.status_code == 200


@pytest.mark.parametrize("role", ["manager", "MANAGER", "admin", "ADMIN"])
def test_supported_roles_keep_employee_access(client, accounts, role, db_session):
    headers, employee = accounts[0]
    employee.role = role
    db_session.flush()
    assert client.get("/manager/projects", headers=headers).status_code == 200
    assert client.get("/auth/me", headers=headers).json()["id"] == employee.id
    assert client.get("/skills/me", headers=headers).status_code == 200


@pytest.mark.parametrize("role", ["employee", "hr", "unknown"])
def test_other_roles_cannot_manage(client, accounts, role, db_session):
    headers, employee = accounts[0]
    employee.role = role
    db_session.flush()
    assert client.get("/manager/projects", headers=headers).status_code == 403


@pytest.mark.parametrize("method,path", [
    ("get", "/manager/projects"), ("post", "/manager/projects"), ("put", "/manager/projects/1"),
])
def test_inactive_manager_rejected(client, accounts, brief, db_session, method, path):
    headers, employee = accounts[0]
    employee.is_active = False
    db_session.flush()
    kwargs = {} if method == "get" else {"json": {**brief, **({"version": 1} if method == "put" else {})}}
    assert getattr(client, method)(path, headers=headers, **kwargs).status_code == 403


@pytest.mark.parametrize("authorization", ["Bearer invalid-token", "Basic invalid-token"])
def test_invalid_manager_token(client, authorization):
    assert client.get("/manager/projects", headers={"Authorization": authorization}).status_code == 401


@pytest.mark.parametrize("project_id", ["abc", "0", "-1", "2147483648"])
def test_invalid_manager_project_identifiers(client, accounts, brief, project_id):
    assert client.put(f"/manager/projects/{project_id}", headers=accounts[0][0], json={**brief, "version": 1}).status_code == 422


def test_nonexistent_manager_project(client, accounts, brief):
    assert client.put("/manager/projects/2147483647", headers=accounts[0][0], json={**brief, "version": 1}).status_code == 404


@pytest.mark.parametrize("patch", [
    {"name": ""}, {"name": "x" * 201}, {"client_name": "x" * 151},
    {"description": "x" * 2001}, {"location": "x" * 201},
    {"start_date": None}, {"end_date": None}, {"start_date": "not-a-date"},
    {"work_arrangement": "Anywhere"}, {"work_arrangement": "Onsite", "location": None},
    {"skills": [{"skill_id": 0}]}, {"skills": [{"skill_id": -1}]},
    {"skills": [{"skill_id": 1, "priority": "optional"}]},
    {"skills": [{"skill_id": 1, "proficiency": "Master"}]},
    {"staffing": [{"role": "   ", "headcount": 1}]},
    {"staffing": [{"role": "Engineer", "headcount": 1001}]},
    {"staffing": [{"role": "Engineer", "headcount": 1.5}]},
    {"staffing": [{"role": "Engineer", "seniority": "Principal", "headcount": 1}]},
    {"critical_periods": [{"name": "Launch", "start_date": "2027-02-25", "end_date": "2027-02-20"}]},
    {"critical_periods": [{"name": "Launch", "start_date": "2026-11-01", "end_date": "2026-12-01"}]},
    {"critical_periods": [{"name": "Launch", "start_date": "2027-02-20", "end_date": "2027-02-21", "importance": "normal"}]},
    {"skills": [{"skill_id": 1, "employee_id": 99}]},
])
def test_invalid_update_preserves_saved_brief(client, accounts, brief, patch):
    headers = accounts[0][0]
    created = client.post("/manager/projects", headers=headers, json=brief).json()
    response = client.put(f'/manager/projects/{created["id"]}', headers=headers, json={**brief, "version": 1, **patch})
    assert response.status_code == 422, response.text
    assert client.get("/manager/projects", headers=headers).json() == [created]


@pytest.mark.parametrize("status", ["Draft", "Planning", "Active", "Completed", "Cancelled"])
def test_project_statuses_persist(client, accounts, brief, status):
    headers = accounts[0][0]
    response = client.post("/manager/projects", headers=headers, json={**brief, "status": status})
    assert response.status_code == 201, response.text
    assert client.get("/manager/projects", headers=headers).json()[0]["status"] == status


def test_minimal_remote_draft_and_same_day_period(client, accounts, brief):
    payload = {"name": "  One-day project  ", "start_date": "2026-12-01", "end_date": "2026-12-01",
               "critical_periods": [{"name": "Kickoff", "start_date": "2026-12-01", "end_date": "2026-12-01"}]}
    response = client.post("/manager/projects", headers=accounts[0][0], json=payload)
    assert response.status_code == 201, response.text
    saved = response.json()
    assert saved["name"] == "One-day project"
    assert saved["status"] == "Draft"
    assert saved["work_arrangement"] == "Remote"
    assert saved["location"] is None
    assert saved["staffing"] == saved["skills"] == []


def test_listing_newest_first_excludes_employee_projects(client, accounts, brief):
    headers, _ = accounts[0]
    first = client.post("/manager/projects", headers=headers, json=brief).json()
    second = client.post("/manager/projects", headers=headers, json={**brief, "name": "Second"}).json()
    employee_response = client.post("/projects/me", headers=headers, json={
        "name": "Personal history", "start_date": "2026-01-01", "role": "Engineer",
    })
    assert employee_response.status_code == 201
    assert client.get("/manager/projects", headers=headers).json() == [second, first]
    assert client.put(f'/manager/projects/{employee_response.json()["project_id"]}',
                      headers=headers, json={**brief, "version": 1}).status_code == 404


def test_admin_cannot_update_another_managers_project(client, accounts, brief, db_session):
    created = client.post("/manager/projects", headers=accounts[0][0], json=brief).json()
    headers, admin = accounts[1]
    admin.role = "admin"
    db_session.flush()
    assert client.get("/manager/projects", headers=headers).json() == []
    assert client.put(f'/manager/projects/{created["id"]}', headers=headers, json={**brief, "version": 1}).status_code == 404


def test_failed_create_rolls_back_project_and_brief(client, accounts, brief, db_session, monkeypatch):
    db_session.commit()
    initial_projects = db_session.scalar(select(func.count()).select_from(Project))
    initial_briefs = db_session.scalar(select(func.count()).select_from(ManagerProjectBrief))

    def fail_commit():
        raise RuntimeError("Simulated commit failure")

    monkeypatch.setattr(db_session, "commit", fail_commit)
    with pytest.raises(RuntimeError, match="Simulated commit failure"):
        client.post("/manager/projects", headers=accounts[0][0], json=brief)
    assert db_session.scalar(select(func.count()).select_from(Project)) == initial_projects
    assert db_session.scalar(select(func.count()).select_from(ManagerProjectBrief)) == initial_briefs


def test_failed_update_preserves_original(client, accounts, brief, db_session, monkeypatch):
    headers = accounts[0][0]
    created = client.post("/manager/projects", headers=headers, json=brief).json()

    def fail_commit():
        raise RuntimeError("Simulated update failure")

    monkeypatch.setattr(db_session, "commit", fail_commit)
    with pytest.raises(RuntimeError, match="Simulated update failure"):
        client.put(f'/manager/projects/{created["id"]}', headers=headers,
                   json={**brief, "version": 1, "name": "Changed", "staffing": []})
    assert client.get("/manager/projects", headers=headers).json() == [created]


def test_stale_update_preserves_winning_project_and_brief(client, accounts, brief, db_session):
    headers = accounts[0][0]
    created = client.post("/manager/projects", headers=headers, json=brief).json()
    winner = {**brief, "version": 1, "name": "Winning name", "staffing": []}
    response = client.put(f'/manager/projects/{created["id"]}', headers=headers, json=winner)
    assert response.status_code == 200, response.text
    saved = response.json()
    assert saved["version"] == 2
    stale = client.put(f'/manager/projects/{created["id"]}', headers=headers,
                       json={**brief, "version": 1, "name": "Stale name"})
    assert stale.status_code == 409, stale.text
    assert stale.json()["detail"]["code"] == "project_version_conflict"
    assert client.put(f'/manager/projects/{created["id"]}', headers=headers,
                      json={**brief, "version": 999}).status_code == 409
    assert client.get("/manager/projects", headers=headers).json() == [saved]
    assert "version" not in db_session.get(ManagerProjectBrief, created["id"]).details


@pytest.mark.parametrize("version", [None, True, False, "1", 0, -1, 1.5, 2147483648])
def test_update_requires_strict_positive_version(client, accounts, brief, version):
    headers = accounts[0][0]
    created = client.post("/manager/projects", headers=headers, json=brief).json()
    response = client.put(f'/manager/projects/{created["id"]}', headers=headers,
                          json={**brief, "version": version})
    assert response.status_code == 422, response.text
    assert client.get("/manager/projects", headers=headers).json() == [created]


def test_update_requires_version_and_create_rejects_it(client, accounts, brief):
    headers = accounts[0][0]
    assert client.post("/manager/projects", headers=headers, json={**brief, "version": 1}).status_code == 422
    created = client.post("/manager/projects", headers=headers, json=brief).json()
    assert client.put(f'/manager/projects/{created["id"]}', headers=headers, json=brief).status_code == 422


def test_brief_only_and_noop_updates_increment_version(client, accounts, brief):
    headers = accounts[0][0]
    created = client.post("/manager/projects", headers=headers, json=brief).json()
    for expected_version in (1, 2):
        response = client.put(f'/manager/projects/{created["id"]}', headers=headers,
                              json={**brief, "version": expected_version, "status": "Active"})
        assert response.status_code == 200, response.text
        assert response.json()["version"] == expected_version + 1


def test_failure_between_project_and_brief_writes_rolls_back_version(client, accounts, brief, db_session, monkeypatch):
    headers = accounts[0][0]
    created = client.post("/manager/projects", headers=headers, json=brief).json()
    original_scalars = db_session.scalars

    def fail_brief_write(statement, *args, **kwargs):
        if getattr(statement, "is_update", False) and statement.table.name == "manager_project_briefs":
            # The first conditional UPDATE has already executed on PostgreSQL.
            raise RuntimeError("Simulated brief write failure")
        return original_scalars(statement, *args, **kwargs)

    monkeypatch.setattr(db_session, "scalars", fail_brief_write)
    with pytest.raises(RuntimeError, match="Simulated brief write failure"):
        client.put(f'/manager/projects/{created["id"]}', headers=headers,
                   json={**brief, "version": 1, "name": "Must roll back"})
    assert client.get("/manager/projects", headers=headers).json() == [created]
