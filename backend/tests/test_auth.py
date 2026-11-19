# [START] DAY6-STEP52: Authentication API tests

import pytest


TEST_EMPLOYEE = {
    "email": "pytest.auth@skillpool.example.com",
    "full_name": "SkillPool Test Employee",
    "password": "TestPassword123!",
}


@pytest.fixture
def registered_employee(client):
    """Register a temporary employee in the isolated test database."""

    response = client.post(
        "/auth/register",
        json=TEST_EMPLOYEE,
    )

    assert response.status_code in (200, 201), response.text

    return response.json()


# [START] AUTH-TEST-001: Employee registration
def test_register_employee(client):
    response = client.post(
        "/auth/register",
        json=TEST_EMPLOYEE,
    )

    assert response.status_code in (200, 201), response.text

    data = response.json()

    assert data["email"] == TEST_EMPLOYEE["email"]
    assert data["full_name"] == TEST_EMPLOYEE["full_name"]
    assert "hashed_password" not in data
    assert "password" not in data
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