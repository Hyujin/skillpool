# [START] DAY6-STEP52: Authentication API tests

import pytest
from sqlalchemy import text


TEST_EMPLOYEE = {
    "email": "pytest.auth@skillpool.example.com",
    "full_name": "SkillPool Test Employee",
    "password": "TestPassword123!",
}


@pytest.fixture
def registered_employee(provision_employee):
    return provision_employee(**TEST_EMPLOYEE)


# [START] AUTH-TEST-001: Employee registration
def test_public_registration_is_absent(client):
    assert client.post("/auth/register", json=TEST_EMPLOYEE).status_code == 404
# [END] AUTH-TEST-001


# [START] AUTH-TEST-002: Successful login
def test_login_employee(client, registered_employee):
    response = client.post(
        "/auth/login",
        json={
            "email": TEST_EMPLOYEE["email"],
            "password": TEST_EMPLOYEE["password"],
        },
    )

    assert response.status_code == 200, response.text

    data = response.json()

    assert data["access_token"]
    assert data["token_type"] == "bearer"
    assert data["employee"]["email"] == TEST_EMPLOYEE["email"]
# [END] AUTH-TEST-002


# [START] AUTH-TEST-003: Incorrect password
def test_login_invalid_password(client, registered_employee):
    response = client.post(
        "/auth/login",
        json={
            "email": TEST_EMPLOYEE["email"],
            "password": "IncorrectPassword123!",
        },
    )

    assert response.status_code == 401, response.text
# [END] AUTH-TEST-003


# [START] AUTH-TEST-004: JWT-protected employee profile
def test_get_authenticated_profile(client, registered_employee):
    login_response = client.post(
        "/auth/login",
        json={
            "email": TEST_EMPLOYEE["email"],
            "password": TEST_EMPLOYEE["password"],
        },
    )

    assert login_response.status_code == 200, login_response.text

    token = login_response.json()["access_token"]

    response = client.get(
        "/auth/me",
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 200, response.text
    assert response.json()["email"] == TEST_EMPLOYEE["email"]
# [END] AUTH-TEST-004


@pytest.mark.parametrize("invalid", ["fixture@local.invalid", "bad-address"])
def test_bad_stored_email_is_a_private_profile_conflict(client, registered_employee, db_session, invalid):
    credentials = {key: TEST_EMPLOYEE[key] for key in ("email", "password")}
    token = client.post("/auth/login", json=credentials).json()["access_token"]
    db_session.execute(text("UPDATE employees SET email=:bad WHERE email=:email"),
                       {"bad": invalid, "email": credentials["email"]})
    db_session.expire_all()
    result = client.get("/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert result.status_code == 409
    assert "administrator" in result.json()["detail"]
    assert invalid not in result.text
    assert client.post("/auth/login", json={**credentials, "email": invalid}).status_code == 422


# [START] AUTH-TEST-005: Missing authentication token
def test_get_profile_without_token(client):
    response = client.get("/auth/me")

    assert response.status_code == 401
# [END] AUTH-TEST-005

# [START] SECURITY-TEST-001: SQL injection login attempt

def test_login_sql_injection(client):
    response = client.post(
        "/auth/login",
        json={
            "email": "' OR '1'='1' --@example.com",
            "password": "' OR '1'='1' --",
        },
    )

    assert response.status_code in (401, 422)

    if response.status_code == 200:
        raise AssertionError("Potential authentication bypass")

# [END] SECURITY-TEST-001
