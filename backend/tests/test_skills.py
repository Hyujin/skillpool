# [START] DAY6: Skills API tests

import pytest
from app.shared.models import Skill


@pytest.fixture
def authenticated_client(client):
    """Register and authenticate an isolated test employee."""

    email = "pytest.skills@example.com"
    password = "TestPassword123!"

    register_response = client.post(
        "/auth/register",
        json={
            "email": email,
            "full_name": "Skills Test Employee",
            "password": password,
        },
    )
    assert register_response.status_code == 201, register_response.text

    login_response = client.post(
        "/auth/login",
        json={"email": email, "password": password},
    )
    assert login_response.status_code == 200, login_response.text

    token = login_response.json()["access_token"]

    return client, {"Authorization": f"Bearer {token}"}


@pytest.fixture
def catalog_skill(db_session):
    """Create a temporary catalog skill."""

    skill = Skill(
        name="Pytest Skill",
        category="Testing",
    )

    db_session.add(skill)
    db_session.commit()
    db_session.refresh(skill)

    return skill


# [START] SKILLS-TEST-001
def test_get_skills_catalog(authenticated_client, catalog_skill):
    client, headers = authenticated_client

    response = client.get("/skills", headers=headers)

    assert response.status_code == 200
    assert any(
        item["id"] == catalog_skill.id
        for item in response.json()
    )
# [END] SKILLS-TEST-001


# [START] SKILLS-TEST-002
def test_get_empty_employee_skills(authenticated_client):
    client, headers = authenticated_client

    response = client.get("/skills/me", headers=headers)

    assert response.status_code == 200
    assert response.json() == []
# [END] SKILLS-TEST-002


# [START] SKILLS-TEST-003
def test_add_employee_skill(authenticated_client, catalog_skill):
    client, headers = authenticated_client

    response = client.post(
        "/skills/me",
        headers=headers,
        json={
            "skill_id": catalog_skill.id,
            "proficiency": "Intermediate",
            "years_experience": 2.5,
        },
    )

    assert response.status_code == 201, response.text

    data = response.json()

    assert data["skill_id"] == catalog_skill.id
    assert data["proficiency"] == "Intermediate"
    assert data["years_experience"] == 2.5
# [END] SKILLS-TEST-003


# [START] SKILLS-TEST-004
def test_reject_duplicate_employee_skill(
    authenticated_client,
    catalog_skill,
):
    client, headers = authenticated_client

    payload = {
        "skill_id": catalog_skill.id,
        "proficiency": "Beginner",
        "years_experience": 1,
    }

    first = client.post("/skills/me", headers=headers, json=payload)
    second = client.post("/skills/me", headers=headers, json=payload)

    assert first.status_code == 201, first.text
    assert second.status_code == 409, second.text
# [END] SKILLS-TEST-004


# [START] SKILLS-TEST-005
def test_update_employee_skill(authenticated_client, catalog_skill):
    client, headers = authenticated_client

    created = client.post(
        "/skills/me",
        headers=headers,
        json={
            "skill_id": catalog_skill.id,
            "proficiency": "Beginner",
            "years_experience": 1,
        },
    )

    assert created.status_code == 201, created.text

    employee_skill_id = created.json()["id"]

    response = client.patch(
        f"/skills/me/{employee_skill_id}",
        headers=headers,
        json={
            "proficiency": "Advanced",
            "years_experience": 4,
        },
    )

    assert response.status_code == 200, response.text
    assert response.json()["proficiency"] == "Advanced"
    assert response.json()["years_experience"] == 4
# [END] SKILLS-TEST-005


# [START] SKILLS-TEST-006
def test_delete_employee_skill(authenticated_client, catalog_skill):
    client, headers = authenticated_client

    created = client.post(
        "/skills/me",
        headers=headers,
        json={
            "skill_id": catalog_skill.id,
            "proficiency": "Beginner",
            "years_experience": 1,
        },
    )

    assert created.status_code == 201, created.text

    employee_skill_id = created.json()["id"]

    deleted = client.delete(
        f"/skills/me/{employee_skill_id}",
        headers=headers,
    )

    assert deleted.status_code == 204, deleted.text

    remaining = client.get("/skills/me", headers=headers)

    assert remaining.status_code == 200
    assert remaining.json() == []
# [END] SKILLS-TEST-006

# [START] DAY6: Cross-employee authorization

def test_prevent_cross_employee_skill_access(client, catalog_skill):
    """Employee B must not modify Employee A's skills."""

    def register_and_login(email):
        password = "TestPassword123!"

        registered = client.post(
            "/auth/register",
            json={
                "email": email,
                "full_name": "Authorization Test Employee",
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
        return {"Authorization": f"Bearer {token}"}

    employee_a = register_and_login("pytest.employee.a@example.com")
    employee_b = register_and_login("pytest.employee.b@example.com")

    # Employee A creates a skill.
    created = client.post(
        "/skills/me",
        headers=employee_a,
        json={
            "skill_id": catalog_skill.id,
            "proficiency": "Beginner",
            "years_experience": 1,
        },
    )

    assert created.status_code == 201, created.text
    employee_skill_id = created.json()["id"]

    # Employee B must not see Employee A's skills.
    employee_b_skills = client.get(
        "/skills/me",
        headers=employee_b,
    )

    assert employee_b_skills.status_code == 200
    assert employee_b_skills.json() == []

    # Employee B attempts to update Employee A's record.
    unauthorized_update = client.patch(
        f"/skills/me/{employee_skill_id}",
        headers=employee_b,
        json={"proficiency": "Expert"},
    )

    assert unauthorized_update.status_code == 404

    # Employee B attempts to delete Employee A's record.
    unauthorized_delete = client.delete(
        f"/skills/me/{employee_skill_id}",
        headers=employee_b,
    )

    assert unauthorized_delete.status_code == 404

    # Employee A's skill must remain unchanged.
    employee_a_skills = client.get(
        "/skills/me",
        headers=employee_a,
    )

    assert employee_a_skills.status_code == 200
    assert len(employee_a_skills.json()) == 1
    assert employee_a_skills.json()[0]["id"] == employee_skill_id
    assert employee_a_skills.json()[0]["proficiency"] == "Beginner"

# [END] DAY6
# [START] DAY6-WRITE-VERIFICATION
# [START] DAY6: Skills boundary and security tests

@pytest.mark.parametrize(
    "payload",
    [
        {"skill_id": 0, "proficiency": "Beginner", "years_experience": 1},
        {"skill_id": -1, "proficiency": "Beginner", "years_experience": 1},
        {"skill_id": 1, "proficiency": "Administrator", "years_experience": 1},
        {"skill_id": 1, "proficiency": "Expert", "years_experience": -1},
        {"skill_id": 1, "proficiency": "Expert", "years_experience": 60.1},
        {"skill_id": "1 OR 1=1", "proficiency": "Expert", "years_experience": 1},
        {"skill_id": 1, "proficiency": None, "years_experience": 1},
        {"skill_id": 1, "proficiency": "Expert"},
    ],
)
def test_reject_invalid_skill_payloads(authenticated_client, payload):
    client, headers = authenticated_client

    response = client.post(
        "/skills/me",
        headers=headers,
        json=payload,
    )

    assert response.status_code == 422, response.text


def test_reject_nonexistent_catalog_skill(authenticated_client):
    client, headers = authenticated_client

    response = client.post(
        "/skills/me",
        headers=headers,
        json={
            "skill_id": 2147483647,
            "proficiency": "Beginner",
            "years_experience": 1,
        },
    )

    assert response.status_code == 404, response.text


def test_reject_empty_skill_update(authenticated_client, catalog_skill):
    client, headers = authenticated_client

    created = client.post(
        "/skills/me",
        headers=headers,
        json={
            "skill_id": catalog_skill.id,
            "proficiency": "Beginner",
            "years_experience": 1,
        },
    )

    assert created.status_code == 201, created.text

    response = client.patch(
        f"/skills/me/{created.json()['id']}",
        headers=headers,
        json={},
    )

    assert response.status_code == 422, response.text


def test_reject_unauthenticated_skill_creation(catalog_skill, client):
    response = client.post(
        "/skills/me",
        json={
            "skill_id": catalog_skill.id,
            "proficiency": "Expert",
            "years_experience": 5,
        },
    )

    assert response.status_code == 401, response.text


def test_reject_nonexistent_employee_skill_update(authenticated_client):
    client, headers = authenticated_client

    response = client.patch(
        "/skills/me/2147483647",
        headers=headers,
        json={"proficiency": "Expert"},
    )

    assert response.status_code == 404, response.text


def test_reject_nonexistent_employee_skill_delete(authenticated_client):
    client, headers = authenticated_client

    response = client.delete(
        "/skills/me/2147483647",
        headers=headers,
    )

    assert response.status_code == 404, response.text

# [START] DAY6: Advanced Skills security tests

@pytest.mark.parametrize(
    "payload",
    [
        {"years_experience": -1},
        {"years_experience": 60.1},
        {"years_experience": "not-a-number"},
        {"proficiency": "Administrator"},
        {"proficiency": None},
        {"years_experience": None},
    ],
)
def test_reject_invalid_skill_updates(
    authenticated_client,
    catalog_skill,
    payload,
):
    client, headers = authenticated_client

    created = client.post(
        "/skills/me",
        headers=headers,
        json={
            "skill_id": catalog_skill.id,
            "proficiency": "Beginner",
            "years_experience": 1,
        },
    )
    assert created.status_code == 201, created.text

    skill_id = created.json()["id"]

    response = client.patch(
        f"/skills/me/{skill_id}",
        headers=headers,
        json=payload,
    )

    assert response.status_code == 422, response.text

    # Rejected updates must not change the stored record.
    current = client.get("/skills/me", headers=headers)
    assert current.status_code == 200
    assert current.json()[0]["proficiency"] == "Beginner"
    assert current.json()[0]["years_experience"] == 1


@pytest.mark.parametrize(
    "identifier",
    [
        "abc",
        "1%20OR%201%3D1",
        "-1",
        "999999999999999999999999999999",
    ],
)
def test_reject_malformed_skill_identifiers(
    authenticated_client,
    identifier,
):
    client, headers = authenticated_client

    response = client.patch(
        f"/skills/me/{identifier}",
        headers=headers,
        json={"proficiency": "Expert"},
    )

    assert response.status_code in (404, 422), response.text
    assert "Traceback" not in response.text


def test_prevent_skill_mass_assignment(
    authenticated_client,
    catalog_skill,
):
    client, headers = authenticated_client

    created = client.post(
        "/skills/me",
        headers=headers,
        json={
            "skill_id": catalog_skill.id,
            "proficiency": "Beginner",
            "years_experience": 1,
        },
    )
    assert created.status_code == 201, created.text

    original_id = created.json()["id"]

    response = client.patch(
        f"/skills/me/{original_id}",
        headers=headers,
        json={
            "employee_id": 999,
            "skill_id": 999,
            "proficiency": "Expert",
        },
    )

    assert response.status_code in (200, 422), response.text

    current = client.get("/skills/me", headers=headers)
    assert current.status_code == 200
    assert len(current.json()) == 1
    assert current.json()[0]["id"] == original_id
    assert current.json()[0]["skill_id"] == catalog_skill.id


def test_reject_unauthenticated_skill_deletion(
    client,
    authenticated_client,
    catalog_skill,
):
    authenticated, headers = authenticated_client

    created = authenticated.post(
        "/skills/me",
        headers=headers,
        json={
            "skill_id": catalog_skill.id,
            "proficiency": "Beginner",
            "years_experience": 1,
        },
    )
    assert created.status_code == 201, created.text

    skill_id = created.json()["id"]

    response = client.delete(f"/skills/me/{skill_id}")

    assert response.status_code == 401, response.text

    # Confirm the unauthorized request did not delete the record.
    remaining = authenticated.get("/skills/me", headers=headers)
    assert remaining.status_code == 200
    assert len(remaining.json()) == 1

# [START] DAY6: DELETE endpoint security tests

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
def test_reject_invalid_skill_delete_identifiers(
    authenticated_client,
    identifier,
):
    client, headers = authenticated_client

    response = client.delete(
        f"/skills/me/{identifier}",
        headers=headers,
    )

    assert response.status_code in (404, 422), response.text
    assert "Traceback" not in response.text


def test_reject_repeated_skill_deletion(
    authenticated_client,
    catalog_skill,
):
    client, headers = authenticated_client

    created = client.post(
        "/skills/me",
        headers=headers,
        json={
            "skill_id": catalog_skill.id,
            "proficiency": "Beginner",
            "years_experience": 1,
        },
    )
    assert created.status_code == 201, created.text

    employee_skill_id = created.json()["id"]

    first = client.delete(
        f"/skills/me/{employee_skill_id}",
        headers=headers,
    )
    assert first.status_code == 204, first.text

    second = client.delete(
        f"/skills/me/{employee_skill_id}",
        headers=headers,
    )
    assert second.status_code == 404, second.text

    remaining = client.get("/skills/me", headers=headers)
    assert remaining.status_code == 200
    assert remaining.json() == []

# [END] DAY6