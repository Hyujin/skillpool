# [START] CERTIFICATIONS-FUNCTIONAL-TESTS

import pytest


@pytest.fixture
def authenticated_client(client):
    """Register and authenticate a test employee."""

    email = "pytest.certifications@example.com"
    password = "TestPassword123!"

    registered = client.post(
        "/auth/register",
        json={
            "email": email,
            "full_name": "Certifications Test Employee",
            "password": password,
        },
    )
    assert registered.status_code == 201, registered.text

    logged_in = client.post(
        "/auth/login",
        json={
            "email": email,
            "password": password,
        },
    )
    assert logged_in.status_code == 200, logged_in.text

    token = logged_in.json()["access_token"]

    return client, {"Authorization": f"Bearer {token}"}


@pytest.fixture
def certification_payload():
    """Valid certification request payload."""

    return {
        "title": "AWS Certified Developer",
        "issuing_organization": "Amazon Web Services",
        "issue_date": "2026-01-15",
        "expiration_date": "2029-01-15",
        "credential_id": "AWS-TEST-12345",
        "credential_url": "https://example.com/certificates/aws-test",
    }


# [START] CERTIFICATIONS-GET-EMPTY
def test_get_empty_certifications(authenticated_client):
    client, headers = authenticated_client

    response = client.get(
        "/certifications/me",
        headers=headers,
    )

    assert response.status_code == 200, response.text
    assert response.json() == []
# [END] CERTIFICATIONS-GET-EMPTY


# [START] CERTIFICATIONS-CREATE
def test_create_certification(
    authenticated_client,
    certification_payload,
):
    client, headers = authenticated_client

    response = client.post(
        "/certifications/me",
        headers=headers,
        json=certification_payload,
    )

    assert response.status_code == 201, response.text

    data = response.json()

    assert isinstance(data["id"], int)
    assert isinstance(data["employee_id"], int)
    assert data["title"] == certification_payload["title"]
    assert data["issuing_organization"] == (
        certification_payload["issuing_organization"]
    )
    assert data["issue_date"] == certification_payload["issue_date"]
    assert data["expiration_date"] == certification_payload["expiration_date"]
# [END] CERTIFICATIONS-CREATE


# [START] CERTIFICATIONS-GET-CREATED
def test_get_created_certification(
    authenticated_client,
    certification_payload,
):
    client, headers = authenticated_client

    created = client.post(
        "/certifications/me",
        headers=headers,
        json=certification_payload,
    )
    assert created.status_code == 201, created.text

    response = client.get(
        "/certifications/me",
        headers=headers,
    )

    assert response.status_code == 200, response.text
    assert len(response.json()) == 1

    certification = response.json()[0]

    assert certification["id"] == created.json()["id"]
    assert certification["title"] == certification_payload["title"]
    assert certification["credential_id"] == (
        certification_payload["credential_id"]
    )
# [END] CERTIFICATIONS-GET-CREATED


# [START] CERTIFICATIONS-UPDATE
def test_update_certification(
    authenticated_client,
    certification_payload,
):
    client, headers = authenticated_client

    created = client.post(
        "/certifications/me",
        headers=headers,
        json=certification_payload,
    )
    assert created.status_code == 201, created.text

    certification_id = created.json()["id"]

    response = client.patch(
        f"/certifications/me/{certification_id}",
        headers=headers,
        json={
            "title": "AWS Certified Developer Associate",
            "credential_id": "AWS-UPDATED-12345",
        },
    )

    assert response.status_code == 200, response.text
    assert response.json()["title"] == "AWS Certified Developer Associate"
    assert response.json()["credential_id"] == "AWS-UPDATED-12345"

    listed = client.get("/certifications/me", headers=headers)

    assert listed.status_code == 200
    assert listed.json()[0]["title"] == "AWS Certified Developer Associate"
# [END] CERTIFICATIONS-UPDATE


# [START] CERTIFICATIONS-DELETE
def test_delete_certification(
    authenticated_client,
    certification_payload,
):
    client, headers = authenticated_client

    created = client.post(
        "/certifications/me",
        headers=headers,
        json=certification_payload,
    )
    assert created.status_code == 201, created.text

    certification_id = created.json()["id"]

    deleted = client.delete(
        f"/certifications/me/{certification_id}",
        headers=headers,
    )

    assert deleted.status_code == 204, deleted.text

    remaining = client.get("/certifications/me", headers=headers)

    assert remaining.status_code == 200
    assert remaining.json() == []
# [END] CERTIFICATIONS-DELETE


# [START] CERTIFICATIONS-REPEATED-DELETE
def test_reject_repeated_certification_deletion(
    authenticated_client,
    certification_payload,
):
    client, headers = authenticated_client

    created = client.post(
        "/certifications/me",
        headers=headers,
        json=certification_payload,
    )
    assert created.status_code == 201, created.text

    certification_id = created.json()["id"]

    first = client.delete(
        f"/certifications/me/{certification_id}",
        headers=headers,
    )
    assert first.status_code == 204, first.text

    second = client.delete(
        f"/certifications/me/{certification_id}",
        headers=headers,
    )
    assert second.status_code == 404, second.text
# [END] CERTIFICATIONS-REPEATED-DELETE

# [END] CERTIFICATIONS-FUNCTIONAL-TESTS

# [START] CERTIFICATIONS-SECURITY-TESTS

def test_prevent_cross_employee_certification_access(
    authenticated_client,
    certification_payload,
):
    client, headers_a = authenticated_client

    created = client.post(
        "/certifications/me",
        headers=headers_a,
        json=certification_payload,
    )
    assert created.status_code == 201, created.text

    certification_id = created.json()["id"]
    owner_id = created.json()["employee_id"]

    # Authenticate a different employee.
    registered = client.post(
        "/auth/register",
        json={
            "email": "pytest.certifications.attacker@example.com",
            "full_name": "Second Certifications Employee",
            "password": "TestPassword123!",
        },
    )
    assert registered.status_code == 201, registered.text

    logged_in = client.post(
        "/auth/login",
        json={
            "email": "pytest.certifications.attacker@example.com",
            "password": "TestPassword123!",
        },
    )
    assert logged_in.status_code == 200, logged_in.text

    headers_b = {
        "Authorization": f"Bearer {logged_in.json()['access_token']}"
    }

    # Employee B must not see Employee A's certification.
    listed = client.get("/certifications/me", headers=headers_b)
    assert listed.status_code == 200
    assert listed.json() == []

    # Employee B must not modify Employee A's certification.
    updated = client.patch(
        f"/certifications/me/{certification_id}",
        headers=headers_b,
        json={"title": "Hijacked Certification"},
    )
    assert updated.status_code == 404, updated.text

    # Employee B must not delete Employee A's certification.
    deleted = client.delete(
        f"/certifications/me/{certification_id}",
        headers=headers_b,
    )
    assert deleted.status_code == 404, deleted.text

    # Verify the original certification remains unchanged.
    owner_list = client.get("/certifications/me", headers=headers_a)
    assert owner_list.status_code == 200
    assert len(owner_list.json()) == 1
    assert owner_list.json()[0]["id"] == certification_id
    assert owner_list.json()[0]["employee_id"] == owner_id
    assert owner_list.json()[0]["title"] == certification_payload["title"]


@pytest.mark.parametrize(
    "method,path,payload",
    [
        ("GET", "/certifications/me", None),
        ("POST", "/certifications/me", {
            "title": "Unauthorized Certification",
            "issuing_organization": "Test Organization",
            "issue_date": "2026-01-01",
        }),
        ("PATCH", "/certifications/me/1", {
            "title": "Unauthorized Update",
        }),
        ("DELETE", "/certifications/me/1", None),
    ],
)
def test_reject_unauthenticated_certification_requests(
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


def test_prevent_certification_mass_assignment(
    authenticated_client,
    certification_payload,
):
    client, headers = authenticated_client

    malicious_payload = {
        **certification_payload,
        "employee_id": 999999,
        "id": 999999,
    }

    created = client.post(
        "/certifications/me",
        headers=headers,
        json=malicious_payload,
    )
    assert created.status_code == 201, created.text

    certification_id = created.json()["id"]
    owner_id = created.json()["employee_id"]

    assert certification_id != 999999
    assert owner_id != 999999

    updated = client.patch(
        f"/certifications/me/{certification_id}",
        headers=headers,
        json={
            "title": "Safe Certification Update",
            "employee_id": 999999,
            "id": 999999,
        },
    )

    assert updated.status_code == 200, updated.text
    assert updated.json()["id"] == certification_id
    assert updated.json()["employee_id"] == owner_id
    assert updated.json()["title"] == "Safe Certification Update"

    listed = client.get("/certifications/me", headers=headers)
    assert listed.status_code == 200
    assert len(listed.json()) == 1
    assert listed.json()[0]["employee_id"] == owner_id


# [END] CERTIFICATIONS-SECURITY-TESTS

# [START] CERTIFICATIONS-VALIDATION-TESTS

@pytest.mark.parametrize(
    "changes",
    [
        {"title": ""},
        {"title": "A" * 201},
        {"issuing_organization": ""},
        {"issuing_organization": "A" * 151},
        {"issue_date": "invalid-date"},
        {"issue_date": None},
        {"issue_date": "2030-01-01"},
        {"expiration_date": "2025-01-01"},
        {"credential_id": "A" * 256},
        {"credential_url": "A" * 501},
    ],
)
def test_reject_invalid_certification_updates(
    authenticated_client,
    certification_payload,
    changes,
):
    client, headers = authenticated_client

    created = client.post(
        "/certifications/me",
        headers=headers,
        json=certification_payload,
    )
    assert created.status_code == 201, created.text

    certification_id = created.json()["id"]

    response = client.patch(
        f"/certifications/me/{certification_id}",
        headers=headers,
        json=changes,
    )

    assert response.status_code == 422, response.text

    # Failed updates must leave the original record unchanged.
    listed = client.get("/certifications/me", headers=headers)
    assert listed.status_code == 200

    certification = listed.json()[0]

    for field, expected in certification_payload.items():
        assert certification[field] == expected


@pytest.mark.parametrize(
    "changes",
    [
        {"title": ""},
        {"title": "A" * 201},
        {"issuing_organization": ""},
        {"issuing_organization": "A" * 151},
        {"issue_date": "invalid-date"},
        {"issue_date": None},
        {"expiration_date": "2025-01-01"},
        {"credential_id": "A" * 256},
        {"credential_url": "A" * 501},
    ],
)
def test_reject_invalid_certification_creation(
    authenticated_client,
    certification_payload,
    changes,
):
    client, headers = authenticated_client

    response = client.post(
        "/certifications/me",
        headers=headers,
        json={**certification_payload, **changes},
    )

    assert response.status_code == 422, response.text

    listed = client.get("/certifications/me", headers=headers)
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
def test_reject_invalid_certification_identifiers(
    authenticated_client,
    identifier,
    method,
):
    client, headers = authenticated_client

    response = client.request(
        method,
        f"/certifications/me/{identifier}",
        headers=headers,
        json={"title": "Unauthorized Change"} if method == "PATCH" else None,
    )

    assert response.status_code in (404, 422), response.text


def test_reject_empty_certification_update(
    authenticated_client,
    certification_payload,
):
    client, headers = authenticated_client

    created = client.post(
        "/certifications/me",
        headers=headers,
        json=certification_payload,
    )
    assert created.status_code == 201, created.text

    response = client.patch(
        f"/certifications/me/{created.json()['id']}",
        headers=headers,
        json={},
    )

    assert response.status_code == 422, response.text

# [END] CERTIFICATIONS-VALIDATION-TESTS