# [START] DAY6-STEP61: Projects functional tests

from pathlib import Path

import pytest


@pytest.fixture(autouse=True)
def assignment_schema(db_session):
    directory = Path(__file__).resolve().parents[1] / "migrations"
    for name in ("002_manager_requirement_projections.sql", "004_workforce_schema.sql",
                 "005_manager_invitations.sql", "008_assignment_confirmation.sql", "009_assignment_lifecycle.sql"):
        sql = "\n".join(line for line in (directory / name).read_text(encoding="utf-8").splitlines()
                        if line not in {"BEGIN;", "COMMIT;"})
        db_session.connection().exec_driver_sql(sql, execution_options={"no_parameters": True})


@pytest.fixture
def authenticated_client(client):
    """Register and authenticate an isolated test employee."""

    email = "pytest.projects@example.com"
    password = "TestPassword123!"

    registered = client.post(
        "/auth/register",
        json={
            "email": email,
            "full_name": "Projects Test Employee",
            "password": password,
        },
    )
    assert registered.status_code == 201, registered.text

    logged_in = client.post(
        "/auth/login",
        json={"email": email, "password": password},
    )
    assert logged_in.status_code == 200, logged_in.text

    token = logged_in.json()["access_token"]

    return client, {"Authorization": f"Bearer {token}"}


@pytest.fixture
def project_payload():
    """A valid employee-created project."""

    return {
        "name": "SkillPool Test Project",
        "client_name": "Test Client",
        "description": "Automated API testing project",
        "start_date": "2026-01-01",
        "end_date": "2026-06-30",
        "role": "Software Engineer",
        "responsibilities": "Backend development and testing",
    }


# [START] PROJECT-TEST-001
def test_get_empty_projects(authenticated_client):
    client, headers = authenticated_client

    response = client.get("/projects/me", headers=headers)

    assert response.status_code == 200, response.text
    assert response.json() == []
# [END] PROJECT-TEST-001


# [START] PROJECT-TEST-002
def test_create_project(authenticated_client, project_payload):
    client, headers = authenticated_client

    response = client.post(
        "/projects/me",
        headers=headers,
        json=project_payload,
    )

    assert response.status_code == 201, response.text

    data = response.json()

    assert data["name"] == project_payload["name"]
    assert data["role"] == project_payload["role"]
    assert data["source"] == "employee"
    assert isinstance(data["project_id"], int)
    assert isinstance(data["id"], int)
# [END] PROJECT-TEST-002


# [START] PROJECT-TEST-003
def test_get_created_project(authenticated_client, project_payload):
    client, headers = authenticated_client

    created = client.post(
        "/projects/me",
        headers=headers,
        json=project_payload,
    )
    assert created.status_code == 201, created.text

    response = client.get("/projects/me", headers=headers)

    assert response.status_code == 200, response.text
    assert len(response.json()) == 1

    project = response.json()[0]

    assert project["project_id"] == created.json()["project_id"]
    assert project["name"] == project_payload["name"]
    assert project["role"] == project_payload["role"]
    assert project["start_date"] == project_payload["start_date"]
    assert project["end_date"] == project_payload["end_date"]
# [END] PROJECT-TEST-003


# [START] PROJECT-TEST-004
def test_update_project(authenticated_client, project_payload):
    client, headers = authenticated_client

    created = client.post(
        "/projects/me",
        headers=headers,
        json=project_payload,
    )
    assert created.status_code == 201, created.text

    project_id = created.json()["project_id"]

    response = client.patch(
        f"/projects/me/{project_id}",
        headers=headers,
        json={
            "name": "Updated SkillPool Project",
            "role": "Senior Software Engineer",
        },
    )

    assert response.status_code == 200, response.text
    assert response.json()["name"] == "Updated SkillPool Project"
    assert response.json()["role"] == "Senior Software Engineer"

    remaining = client.get("/projects/me", headers=headers)

    assert remaining.status_code == 200
    assert remaining.json()[0]["name"] == "Updated SkillPool Project"
# [END] PROJECT-TEST-004


# [START] PROJECT-TEST-005
def test_delete_project(authenticated_client, project_payload):
    client, headers = authenticated_client

    created = client.post(
        "/projects/me",
        headers=headers,
        json=project_payload,
    )
    assert created.status_code == 201, created.text

    project_id = created.json()["project_id"]

    deleted = client.delete(
        f"/projects/me/{project_id}",
        headers=headers,
    )

    assert deleted.status_code == 204, deleted.text

    remaining = client.get("/projects/me", headers=headers)

    assert remaining.status_code == 200
    assert remaining.json() == []
# [END] PROJECT-TEST-005


# [START] PROJECT-TEST-006
def test_reject_repeated_project_deletion(
    authenticated_client,
    project_payload,
):
    client, headers = authenticated_client

    created = client.post(
        "/projects/me",
        headers=headers,
        json=project_payload,
    )
    assert created.status_code == 201, created.text

    project_id = created.json()["project_id"]

    first = client.delete(
        f"/projects/me/{project_id}",
        headers=headers,
    )
    assert first.status_code == 204, first.text

    second = client.delete(
        f"/projects/me/{project_id}",
        headers=headers,
    )
    assert second.status_code == 404, second.text
# [END] PROJECT-TEST-006

# [START] DAY6-STEP62: Projects security tests

def test_prevent_cross_employee_project_access(
    authenticated_client,
    project_payload,
):
    client, headers_a = authenticated_client

    created = client.post(
        "/projects/me",
        headers=headers_a,
        json=project_payload,
    )
    assert created.status_code == 201, created.text

    project_id = created.json()["project_id"]

    # Register a second employee.
    registered = client.post(
        "/auth/register",
        json={
            "email": "pytest.projects.attacker@example.com",
            "full_name": "Second Test Employee",
            "password": "TestPassword123!",
        },
    )
    assert registered.status_code == 201, registered.text

    logged_in = client.post(
        "/auth/login",
        json={
            "email": "pytest.projects.attacker@example.com",
            "password": "TestPassword123!",
        },
    )
    assert logged_in.status_code == 200, logged_in.text

    headers_b = {
        "Authorization": f"Bearer {logged_in.json()['access_token']}"
    }

    # Employee B cannot see Employee A's project.
    listed = client.get("/projects/me", headers=headers_b)
    assert listed.status_code == 200
    assert listed.json() == []

    # Employee B cannot modify Employee A's project.
    updated = client.patch(
        f"/projects/me/{project_id}",
        headers=headers_b,
        json={"name": "Hijacked Project"},
    )
    assert updated.status_code == 404, updated.text

    # Employee B cannot delete Employee A's project.
    deleted = client.delete(
        f"/projects/me/{project_id}",
        headers=headers_b,
    )
    assert deleted.status_code == 404, deleted.text

    # Confirm Employee A's project remains unchanged.
    owner_projects = client.get("/projects/me", headers=headers_a)
    assert owner_projects.status_code == 200
    assert len(owner_projects.json()) == 1
    assert owner_projects.json()[0]["name"] == project_payload["name"]


@pytest.mark.parametrize(
    "method,path,payload",
    [
        ("GET", "/projects/me", None),
        ("POST", "/projects/me", {
            "name": "Unauthorized Project",
            "start_date": "2026-01-01",
            "role": "Developer",
        }),
        ("PATCH", "/projects/me/1", {"name": "Unauthorized Update"}),
        ("DELETE", "/projects/me/1", None),
    ],
)
def test_reject_unauthenticated_project_requests(
    client,
    method,
    path,
    payload,
):
    response = client.request(
        method,
        path,
        json=payload,
    )

    assert response.status_code == 401, response.text


def test_prevent_project_mass_assignment(
    authenticated_client,
    project_payload,
):
    client, headers = authenticated_client

    malicious_payload = {
        **project_payload,
        "source": "admin",
        "created_by": 999999,
        "employee_id": 999999,
    }

    created = client.post(
        "/projects/me",
        headers=headers,
        json=malicious_payload,
    )
    assert created.status_code == 201, created.text

    project_id = created.json()["project_id"]

    # Protected fields must not be accepted from the request.
    assert created.json()["source"] == "employee"

    updated = client.patch(
        f"/projects/me/{project_id}",
        headers=headers,
        json={
            "name": "Safe Project Update",
            "source": "admin",
            "created_by": 999999,
            "employee_id": 999999,
        },
    )

    assert updated.status_code == 200, updated.text
    assert updated.json()["source"] == "employee"
    assert updated.json()["created_by"] != 999999
    assert updated.json()["name"] == "Safe Project Update"

    listed = client.get("/projects/me", headers=headers)
    assert listed.status_code == 200
    assert len(listed.json()) == 1
    assert listed.json()[0]["source"] == "employee"
    assert listed.json()[0]["created_by"] != 999999
# [START] PROJECTS-VALIDATION-TESTS

@pytest.mark.parametrize(
    "changes",
    [
        {"name": ""},
        {"name": "A" * 201},
        {"role": ""},
        {"role": "A" * 151},
        {"start_date": "not-a-date"},
        {"start_date": None},
        {"end_date": "2025-12-31"},
        {"description": "A" * 2001},
    ],
)
def test_reject_invalid_project_updates(
    authenticated_client,
    project_payload,
    changes,
):
    client, headers = authenticated_client

    created = client.post(
        "/projects/me",
        headers=headers,
        json=project_payload,
    )
    assert created.status_code == 201, created.text

    project_id = created.json()["project_id"]

    response = client.patch(
        f"/projects/me/{project_id}",
        headers=headers,
        json=changes,
    )

    assert response.status_code == 422, response.text

    # Invalid updates must not modify the original record.
    listed = client.get("/projects/me", headers=headers)
    assert listed.status_code == 200

    project = listed.json()[0]
    assert project["name"] == project_payload["name"]
    assert project["role"] == project_payload["role"]
    assert project["start_date"] == project_payload["start_date"]
    assert project["end_date"] == project_payload["end_date"]


@pytest.mark.parametrize(
    "changes",
    [
        {"name": ""},
        {"role": ""},
        {"start_date": "invalid"},
        {"start_date": None},
        {"end_date": "2025-12-31"},
        {"name": "A" * 201},
    ],
)
def test_reject_invalid_project_creation(
    authenticated_client,
    project_payload,
    changes,
):
    client, headers = authenticated_client

    response = client.post(
        "/projects/me",
        headers=headers,
        json={**project_payload, **changes},
    )

    assert response.status_code == 422, response.text

    listed = client.get("/projects/me", headers=headers)
    assert listed.status_code == 200
    assert listed.json() == []


@pytest.mark.parametrize(
    "identifier",
    [
        "abc",
        "1%20OR%201%3D1",
        "-1",
        "0",
        "999999999999999999999999999999",
    ],
)
@pytest.mark.parametrize("method", ["PATCH", "DELETE"])
def test_reject_invalid_project_identifiers(
    authenticated_client,
    identifier,
    method,
):
    client, headers = authenticated_client

    response = client.request(
        method,
        f"/projects/me/{identifier}",
        headers=headers,
        json={"name": "Should Not Apply"} if method == "PATCH" else None,
    )

    assert response.status_code in (404, 422), response.text


# [END] PROJECTS-VALIDATION-TESTS