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


def test_role_skills_and_grades_accept_current_and_legacy_payloads(client, accounts, brief, db_session):
    headers = accounts[0][0]
    java = Skill(name="Java", category="Programming")
    db_session.add(java)
    db_session.flush()
    legacy_role = {"role": "Backend Engineer", "headcount": 5}
    role = {
        **legacy_role,
        "skills": [{"skill_id": java.id, "priority": "mandatory", "proficiency": "Intermediate", "minimum_years": 2}],
        "salary_grades": {"minimum": 8, "maximum": 9, "preferred": 9},
    }
    payload = {**brief, "staffing": [role]}
    created = client.post("/manager/projects", headers=headers, json=payload)
    assert created.status_code == 201, created.text
    assert created.json()["staffing"][0]["skills"] == role["skills"]
    assert created.json()["staffing"][0]["salary_grades"] == role["salary_grades"]
    path = f'/manager/projects/{created.json()["id"]}'

    invalid_role = {**role, "skills": [{**role["skills"][0], "unexpected": True}],
                    "salary_grades": {**role["salary_grades"], "minimum": 7}}
    invalid = client.put(path, headers=headers, json={**payload, "version": 1, "staffing": [invalid_role]})
    assert invalid.status_code == 422
    assert [(issue["type"], issue["loc"]) for issue in invalid.json()["detail"]] == [
        ("extra_forbidden", ["body", "staffing", 0, "skills", 0, "unexpected"]),
        ("greater_than_equal", ["body", "staffing", 0, "salary_grades", "minimum"]),
    ]

    updated = client.put(path, headers=headers, json={**payload, "version": 1, "staffing": [{
        **role, "headcount": 6, "salary_grades": {**role["salary_grades"], "preferred": 8},
    }]})
    assert updated.status_code == 200, updated.text
    assert updated.json()["version"] == 2
    assert updated.json()["staffing"][0]["salary_grades"]["preferred"] == 8
    legacy = client.put(path, headers=headers, json={**brief, "version": 2, "staffing": [legacy_role]})
    assert legacy.status_code == 200, legacy.text
    assert legacy.json()["version"] == 3
    assert legacy.json()["staffing"][0]["skills"] == role["skills"]
    assert legacy.json()["staffing"][0]["salary_grades"]["preferred"] == 8
    legacy_created = client.post("/manager/projects", headers=headers, json={**brief, "staffing": [legacy_role]})
    assert legacy_created.status_code == 201, legacy_created.text
    assert "salary_grades" not in legacy_created.json()["staffing"][0]


def test_planning_values_validate_round_trip_and_survive_legacy_edits(client, accounts, brief):
    headers = accounts[0][0]
    project_budget = {"amount": "125000.50", "currency": "PHP", "unit": "total"}
    role_budget = {"amount": "45000.00", "currency": "PHP", "unit": "monthly"}
    grades = {"minimum": 10, "maximum": 14, "preferred": 12}
    role = {**brief["staffing"][0], "budget": role_budget, "salary_grades": grades}
    payload = {**brief, "budget": project_budget, "staffing": [role]}

    for invalid in (
        {**payload, "budget": {**project_budget, "amount": "1.234"}},
        {**payload, "staffing": [{**role, "salary_grades": {**grades, "preferred": 15}}]},
    ):
        assert client.post("/manager/projects", headers=headers, json=invalid).status_code == 422
    created = client.post("/manager/projects", headers=headers, json=payload)
    assert created.status_code == 201, created.text
    project = created.json()
    assert project["budget"] == project_budget
    assert project["staffing"] == [role]
    path = f'/manager/projects/{project["id"]}'
    edited = client.put(path, headers=headers, json={**brief, "version": 1})
    assert edited.status_code == 200, edited.text
    assert edited.json()["budget"] == project_budget
    assert edited.json()["staffing"] == [role]
    cleared = client.put(path, headers=headers, json={
        **brief, "version": 2, "budget": None,
        "staffing": [{**brief["staffing"][0], "budget": None, "salary_grades": None}],
    })
    assert cleared.status_code == 200, cleared.text
    assert "budget" not in cleared.json()
    assert cleared.json()["staffing"] == brief["staffing"]


def test_role_skills_round_trip_and_legacy_update(client, accounts, brief):
    headers = accounts[0][0]
    role = brief["staffing"][0]
    skill = {**brief["skills"][0], "priority": "secondary", "minimum_years": 2.5}
    staffing = [{**role, "skills": [skill]}, {**role, "role": "QA", "skills": []}]
    for invalid in ([skill, skill], [{**skill, "skill_id": 2147483647}]):
        assert client.post("/manager/projects", headers=headers, json={
            **brief, "staffing": [{**role, "skills": invalid}],
        }).status_code == 422
    created = client.post("/manager/projects", headers=headers, json={**brief, "staffing": staffing})
    assert created.status_code == 201, created.text
    project = created.json()
    assert project["staffing"] == staffing
    assert client.get("/manager/projects", headers=headers).json()[0]["staffing"] == staffing

    path = f'/manager/projects/{project["id"]}'
    updated = client.put(path, headers=headers, json={**brief, "version": 1, "staffing": [
        {**role, "role": "QA", "headcount": 3}, {**role, "headcount": 4},
    ]})
    assert updated.status_code == 200, updated.text
    assert [item["skills"] for item in updated.json()["staffing"]] == [[], [skill]]
    cleared = client.put(path, headers=headers, json={**brief, "version": 2, "staffing": [
        {**role, "skills": []},
    ]})
    assert cleared.status_code == 200, cleared.text
    assert cleared.json()["staffing"][0]["skills"] == []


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
    assert client.get("/manager/projects", headers=headers).status_code == (200 if role.lower() == "manager" else 403)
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
    assert client.get("/manager/projects", headers=headers).status_code == 403
    assert client.put(f'/manager/projects/{created["id"]}', headers=headers, json={**brief, "version": 1}).status_code == 403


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


# Projection tests deliberately use the API and inspect independent normalized
# rows, including metadata which cannot round-trip through the public contract.
from app.shared.models import (
    OfficeLocation, ProjectCriticalPeriod, ProjectSkillRequirement, ProjectStaffingRequirement,
)


def projection_snapshot(db):
    models = (Project, ManagerProjectBrief, ProjectSkillRequirement,
              ProjectStaffingRequirement, ProjectCriticalPeriod, Employee, EmployeeProject)
    return {model.__tablename__: [dict(row) for row in db.execute(
        select(model.__table__).order_by(*model.__table__.primary_key.columns)).mappings()]
        for model in models}


def test_normalized_create_preserves_contract(client, accounts, brief, db_session):
    response = client.post('/manager/projects', headers=accounts[0][0], json=brief)
    assert response.status_code == 201
    saved = response.json()
    assert set(saved) == set(brief) | {'id', 'created_by', 'version'}
    project = db_session.get(Project, saved['id'])
    assert (project.manager_id, project.status, project.work_arrangement) == (accounts[0][1].id, 'INCOMING', 'HYBRID')
    assert project.office_location_id is None  # free text never guesses an office
    skill = db_session.scalar(select(ProjectSkillRequirement).where(ProjectSkillRequirement.project_id == project.id))
    staff = db_session.scalar(select(ProjectStaffingRequirement).where(ProjectStaffingRequirement.project_id == project.id))
    period = db_session.scalar(select(ProjectCriticalPeriod).where(ProjectCriticalPeriod.project_id == project.id))
    assert (skill.skill_id, skill.priority, skill.min_proficiency) == (brief['skills'][0]['skill_id'], 'MANDATORY', 'Advanced')
    assert (staff.role_name, staff.seniority, staff.headcount) == ('Engineer', 'SENIOR', 2)
    assert (period.label, period.importance) == ('Launch', 'CRITICAL')


@pytest.mark.parametrize('status,expected', [('Draft','INCOMING'), ('Planning','INCOMING'), ('Active','ACTIVE'), ('Completed','COMPLETED'), ('Cancelled','CANCELLED')])
def test_status_projection(client, accounts, brief, db_session, status, expected):
    saved = client.post('/manager/projects', headers=accounts[0][0], json={**brief, 'status':status}).json()
    assert db_session.get(Project, saved['id']).status == expected


@pytest.mark.parametrize('seniority,expected', [('Any',None),('Junior','JUNIOR'),('Mid-level','MID'),('Senior','SENIOR'),('Lead','LEAD')])
def test_seniority_projection(client, accounts, brief, db_session, seniority, expected):
    payload = {**brief, 'staffing':[{'role':'Engineer','headcount':1,'seniority':seniority}]}
    saved = client.post('/manager/projects', headers=accounts[0][0], json=payload).json()
    assert db_session.scalar(select(ProjectStaffingRequirement).where(ProjectStaffingRequirement.project_id == saved['id'])).seniority == expected


def test_update_preserves_ids_metadata_and_omitted_collections(client, accounts, brief, db_session):
    h = accounts[0][0]
    saved = client.post('/manager/projects', headers=h, json=brief).json()
    skill = db_session.scalar(select(ProjectSkillRequirement).where(ProjectSkillRequirement.project_id == saved['id']))
    staff = db_session.scalar(select(ProjectStaffingRequirement).where(ProjectStaffingRequirement.project_id == saved['id']))
    period = db_session.scalar(select(ProjectCriticalPeriod).where(ProjectCriticalPeriod.project_id == saved['id']))
    ids = (skill.id, staff.id, period.id)
    skill.min_years_experience = 7.5
    skill.priority = 'REQUIRED'  # accepted legacy mandatory synonym
    staff.notes = 'Keep private planning note'
    db_session.commit()
    payload = {k:v for k,v in brief.items() if k not in ('skills','staffing','critical_periods')}
    response = client.put(f"/manager/projects/{saved['id']}", headers=h, json={**payload,'version':1,'name':'Renamed'})
    assert response.status_code == 200, response.text
    assert response.json()['skills'] == brief['skills']
    assert response.json()['staffing'] == brief['staffing']
    assert response.json()['critical_periods'] == brief['critical_periods']
    assert (skill.id,staff.id,period.id) == ids
    db_session.refresh(skill); db_session.refresh(staff)
    assert skill.min_years_experience == 7.5 and skill.priority == 'MANDATORY'
    assert staff.notes == 'Keep private planning note'
    response = client.put(f"/manager/projects/{saved['id']}",headers=h,json={**brief,'version':2,
        'skills':[{**brief['skills'][0],'priority':'secondary','proficiency':'Expert'}],
        'staffing':[{'role':'Senior engineer','seniority':'Lead','headcount':3}],
        'critical_periods':[{**brief['critical_periods'][0],'name':'Release','importance':'important'}]})
    assert response.status_code == 200, response.text
    db_session.refresh(skill); db_session.refresh(staff); db_session.refresh(period)
    assert (skill.id,staff.id,period.id) == ids
    assert skill.priority == 'PREFERRED' and skill.min_proficiency == 'Expert' and skill.min_years_experience == 7.5
    assert staff.role_name == 'Senior engineer' and staff.notes == 'Keep private planning note'
    assert period.label == 'Release' and period.importance == 'IMPORTANT'


def test_clear_and_remove_requirements_leave_other_records_untouched(client, accounts, brief, db_session):
    h = accounts[0][0]
    other = client.post('/manager/projects',headers=accounts[1][0],json=brief).json()
    employee_project = client.post('/projects/me',headers=h,json={'name':'Independent experience','start_date':'2026-01-01','role':'Developer'}).json()
    saved = client.post('/manager/projects',headers=h,json={**brief,'staffing':brief['staffing']+[{'role':'Tester','headcount':1}]}).json()
    before = projection_snapshot(db_session)
    response = client.put(f"/manager/projects/{saved['id']}",headers=h,json={**brief,'version':1})
    assert response.status_code == 200
    assert db_session.scalars(select(ProjectStaffingRequirement).where(ProjectStaffingRequirement.project_id == saved['id'])).one().role_name == 'Engineer'
    response = client.put(f"/manager/projects/{saved['id']}",headers=h,json={**brief,'version':2,'skills':[],'staffing':[],'critical_periods':[]})
    assert response.status_code == 200
    for model in (ProjectSkillRequirement,ProjectStaffingRequirement,ProjectCriticalPeriod):
        assert db_session.scalar(select(func.count()).select_from(model).where(model.project_id == saved['id'])) == 0
    assert client.get('/manager/projects',headers=accounts[1][0]).json() == [other]
    after = projection_snapshot(db_session)
    assert before['employees'] == after['employees'] and before['employee_projects'] == after['employee_projects']
    assert next(x for x in before['projects'] if x['id']==employee_project['project_id']) == next(x for x in after['projects'] if x['id']==employee_project['project_id'])


@pytest.mark.parametrize('collection', ['staffing','critical_periods'])
def test_duplicate_input_rejected_atomically(client, accounts, brief, db_session, collection):
    h=accounts[0][0]
    saved=client.post('/manager/projects',headers=h,json=brief).json()
    before=projection_snapshot(db_session)
    response=client.put(f"/manager/projects/{saved['id']}",headers=h,json={**brief,'version':1,collection:brief[collection]*2})
    assert response.status_code==422
    assert projection_snapshot(db_session)==before


def test_duplicate_normalized_rows_and_ambiguous_renames_rejected(client, accounts, brief, db_session):
    h=accounts[0][0]
    saved=client.post('/manager/projects',headers=h,json=brief).json()
    db_session.add(ProjectStaffingRequirement(project_id=saved['id'],role_name='Engineer',headcount=8,notes='Do not destroy'))
    db_session.commit()
    before=projection_snapshot(db_session)
    response=client.put(f"/manager/projects/{saved['id']}",headers=h,json={**brief,'version':1})
    assert response.status_code==422
    assert projection_snapshot(db_session)==before


@pytest.mark.parametrize('stage', ['skills','staffing','critical_periods','commit'])
def test_projection_failure_rolls_back_all_records(client, accounts, brief, db_session, monkeypatch, stage):
    import app.modules.manager.service as service
    h=accounts[0][0]
    saved=client.post('/manager/projects',headers=h,json=brief).json()
    before=projection_snapshot(db_session)
    original=service.reconcile
    def fail_after_write(db,project_id,model,*args):
        result=original(db,project_id,model,*args)
        if model is service.COLLECTIONS.get(stage):
            raise RuntimeError('Injected projection failure')
        return result
    monkeypatch.setattr(service,'reconcile',fail_after_write)
    if stage=='commit':
        monkeypatch.setattr(db_session,'commit',lambda: (_ for _ in ()).throw(RuntimeError('Injected projection failure')))
    with pytest.raises(RuntimeError,match='Injected projection failure'):
        client.put(f"/manager/projects/{saved['id']}",headers=h,json={**brief,'version':1,'name':'Rollback',
            'skills':[],'staffing':[],'critical_periods':[]})
    assert projection_snapshot(db_session)==before


def test_stale_update_never_enters_projection_service(client, accounts, brief, db_session, monkeypatch):
    import app.modules.manager.service as service
    h=accounts[0][0]
    saved=client.post('/manager/projects',headers=h,json=brief).json()
    before=projection_snapshot(db_session)
    monkeypatch.setattr(service,'synchronize',lambda *a: pytest.fail('Stale request touched child records'))
    assert client.put(f"/manager/projects/{saved['id']}",headers=h,json={**brief,'version':999}).status_code==409
    assert projection_snapshot(db_session)==before


def test_office_association_only_preserved_when_compatible(client, accounts, brief, db_session):
    h=accounts[0][0]
    saved=client.post('/manager/projects',headers=h,json=brief).json()
    office=OfficeLocation(code='AUDIT',name='Manila office',city='Manila')
    db_session.add(office); db_session.flush()
    project=db_session.get(Project,saved['id']); project.office_location_id=office.id
    db_session.commit()
    assert client.put(f"/manager/projects/{saved['id']}",headers=h,json={**brief,'version':1}).status_code==200
    db_session.refresh(project); assert project.office_location_id==office.id
    assert client.put(f"/manager/projects/{saved['id']}",headers=h,json={**brief,'version':2,'location':'Cebu'}).status_code==200
    db_session.refresh(project); assert project.office_location_id is None


def test_preserved_milestones_revalidated_when_dates_change(client, accounts, brief, db_session):
    h=accounts[0][0]
    saved=client.post('/manager/projects',headers=h,json=brief).json()
    before=projection_snapshot(db_session)
    payload={k:v for k,v in brief.items() if k!='critical_periods'}
    r=client.put(f"/manager/projects/{saved['id']}",headers=h,json={**payload,'version':1,'end_date':'2027-01-01'})
    assert r.status_code==422
    assert projection_snapshot(db_session)==before


def test_150_character_role_and_label_contract(client, accounts, brief, db_session):
    payload={**brief,'staffing':[{'role':'R'*150,'headcount':1}],
             'critical_periods':[{**brief['critical_periods'][0],'name':'M'*150}]}
    r=client.post('/manager/projects',headers=accounts[0][0],json=payload)
    assert r.status_code==201, r.text
    assert r.json()['staffing']==[{'role':'R'*150,'headcount':1,'seniority':'Any'}]


def test_multiple_renames_rejected_and_reordering_preserves_ids(client, accounts, brief, db_session):
    h=accounts[0][0]
    payload={**brief,'staffing':[{'role':'Engineer','headcount':1},{'role':'Tester','headcount':2}]}
    saved=client.post('/manager/projects',headers=h,json=payload).json()
    rows=db_session.scalars(select(ProjectStaffingRequirement).where(ProjectStaffingRequirement.project_id==saved['id'])).all()
    ids={x.role_name:x.id for x in rows}
    response=client.put(f"/manager/projects/{saved['id']}",headers=h,json={**payload,'version':1,'staffing':list(reversed(payload['staffing']))})
    assert response.status_code==200
    assert {x.role_name:x.id for x in db_session.scalars(select(ProjectStaffingRequirement).where(ProjectStaffingRequirement.project_id==saved['id']))}==ids
    before=projection_snapshot(db_session)
    response=client.put(f"/manager/projects/{saved['id']}",headers=h,json={**payload,'version':2,'staffing':[{'role':'Architect','headcount':1},{'role':'QA','headcount':2}]})
    assert response.status_code==422
    assert projection_snapshot(db_session)==before


def test_skill_replacement_does_not_transfer_minimum_experience(client, accounts, brief, db_session):
    h=accounts[0][0]
    saved=client.post('/manager/projects',headers=h,json=brief).json()
    old=db_session.scalar(select(ProjectSkillRequirement).where(ProjectSkillRequirement.project_id==saved['id']))
    old.min_years_experience=8
    new=Skill(name='Replacement skill',category='Testing'); db_session.add(new); db_session.commit()
    r=client.put(f"/manager/projects/{saved['id']}",headers=h,json={**brief,'version':1,'skills':[{'skill_id':new.id}]})
    assert r.status_code==200, r.text
    row=db_session.scalar(select(ProjectSkillRequirement).where(ProjectSkillRequirement.project_id==saved['id']))
    assert row.id!=old.id and row.skill_id==new.id and row.min_years_experience is None


def test_missing_legacy_json_collection_does_not_delete_hidden_rows(client, accounts, brief, db_session):
    h=accounts[0][0]
    saved=client.post('/manager/projects',headers=h,json=brief).json()
    stored=db_session.get(ManagerProjectBrief,saved['id'])
    stored.details={k:v for k,v in stored.details.items() if k!='staffing'}; db_session.commit()
    before=projection_snapshot(db_session)
    payload={k:v for k,v in brief.items() if k!='staffing'}
    assert client.put(f"/manager/projects/{saved['id']}",headers=h,json={**payload,'version':1}).status_code==422
    assert projection_snapshot(db_session)==before


def test_create_projection_failure_leaves_no_partial_records(client, accounts, brief, db_session, monkeypatch):
    import app.modules.manager.service as service
    db_session.commit()
    before=projection_snapshot(db_session)
    original=service.reconcile
    def fail(db,project_id,model,*args):
        original(db,project_id,model,*args)
        if model is ProjectStaffingRequirement:
            raise RuntimeError('Create projection failure')
    monkeypatch.setattr(service,'reconcile',fail)
    with pytest.raises(RuntimeError,match='Create projection failure'):
        client.post('/manager/projects',headers=accounts[0][0],json=brief)
    assert projection_snapshot(db_session)==before


@pytest.mark.parametrize("method,path", [
    ("GET", "/manager/projects/1/staffing-progress"),
    ("GET", "/manager/projects/1/assignments"),
    ("POST", "/manager/projects/1/recommendations"),
    ("GET", "/manager/workforce-calendar"),
    ("GET", "/manager/workforce-analytics"),
])
def test_system_administrator_cannot_use_manager_resource_endpoints(client, administrator_headers, method, path):
    assert client.request(method, path, headers=administrator_headers).status_code == 403
