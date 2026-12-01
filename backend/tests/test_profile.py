import os
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from app.core.security import create_access_token
from app.main import app
from app.modules.auth.router import get_db, password_hash
from app.shared.models import Base, Employee

PATH = "/employees/me/profile"
BACKEND = Path(__file__).resolve().parents[1]


def person(db, role="employee", *, active=True):
    employee = Employee(full_name="Profile Fixture", email=f"{uuid4().hex}@example.com",
                        hashed_password="fixture-only", role=role, is_active=active)
    db.add(employee)
    db.flush()
    return employee


def headers(employee):
    return {"Authorization": f"Bearer {create_access_token(employee.id)}"}


@pytest.mark.parametrize("role", ["employee", "manager", "admin"])
def test_self_service_profile_reuses_identity_and_limits_access(client, db_session, role):
    account, other = person(db_session, role), person(db_session)
    auth = headers(account)
    response = client.get(PATH, headers=auth)
    assert response.status_code == 200 and response.headers["Cache-Control"] == "no-store"
    assert response.json() == {
        "full_name": account.full_name, "work_email": account.email, "phone_number": None,
        "city": None, "province": None, "country": None, "residential_address": None, "professional_summary": None,
    }
    details = {"full_name": "  Renée 李  ", "phone_number": "+63 (917) 123-4567",
               "city": "  Quezon City ", "province": "Metro Manila", "country": "Philippines",
               "residential_address": "Unit 2\nSampaguita Street", "professional_summary": "Développeuse\nPlatform team"}
    updated = client.patch(PATH, headers=auth, json=details)
    assert updated.status_code == 200
    assert updated.json() == {**details, "full_name": "Renée 李", "city": "Quezon City", "work_email": account.email}
    partial = client.patch(PATH, headers=auth, params={"employee_id": other.id}, json={"country": None, "city": "  "})
    assert partial.status_code == 200
    assert partial.json() == {**updated.json(), "country": None, "city": None}
    assert client.get(PATH, headers=headers(other)).json()["full_name"] == "Profile Fixture"
    assert client.get(PATH, headers=headers(other)).json()["phone_number"] is None
    assert client.patch(f"/employees/{other.id}/profile", headers=auth, json={"city": "Denied"}).status_code == 404
    assert client.get("/auth/me", headers=auth).json()["full_name"] == "Renée 李"
    db_session.refresh(account)
    assert (account.role, account.email, account.is_active, account.hashed_password) == (
        role, updated.json()["work_email"], True, "fixture-only")


def test_profile_authentication_rejects_anonymous_and_inactive_accounts(client, db_session):
    inactive = person(db_session, active=False)
    for method in ("GET", "PATCH"):
        options = {"json": {"full_name": "Denied"}} if method == "PATCH" else {}
        assert client.request(method, PATH, **options).status_code == 401
        result = client.request(method, PATH, headers=headers(inactive), **options)
        assert result.status_code == 403 and result.json()["detail"]["code"] == "ACCOUNT_INACTIVE"


@pytest.mark.parametrize("field,value", [
    ("full_name", ""), ("full_name", None), ("full_name", "x" * 151), ("full_name", 21),
    ("phone_number", "+63 letters"), ("phone_number", "12"), ("city", "x" * 121),
    ("province", {"name": "private"}), ("country", "x" * 81), ("residential_address", "x" * 256),
    ("professional_summary", "secret-input" * 201), ("professional_summary", "\x00"),
    ("id", 99), ("employee_id", 99), ("role", "admin"), ("email", "different@example.invalid"),
    ("work_email", "different@example.invalid"), ("hashed_password", "secret-input"),
    ("password", "secret-input"), ("is_active", False), ("activation_token", "secret-input"),
    ("salary", 1000), ("salary_grade_id", 1), ("seniority", "Senior"), ("office_location_id", 1),
    ("tin", "secret-input"), ("reporting_manager_id", 1), ("hire_date", "2023-01-01"),
])
def test_profile_strict_validation_is_atomic_and_redacts_inputs(client, db_session, field, value):
    account = person(db_session)
    payload = {"city": "Must not persist", field: value}
    result = client.patch(PATH, headers=headers(account), json=payload)
    assert result.status_code == 422
    assert any(issue["loc"] == ["body", field] and "input" not in issue for issue in result.json()["detail"])
    assert "secret-input" not in result.text
    assert client.get(PATH, headers=headers(account)).json()["city"] is None


def test_profile_rejects_malformed_json_and_handles_empty_updates(client, db_session):
    auth = headers(person(db_session))
    result = client.patch(PATH, headers={**auth, "Content-Type": "application/json"}, content='{"city":"secret-input"')
    assert result.status_code == 422 and "secret-input" not in result.text
    assert client.patch(PATH, headers=auth, json={}).json() == client.get(PATH, headers=auth).json()
    assert client.patch(PATH, headers=auth, json={"city": "Makati"}).json()["country"] is None


def test_profile_upgrade_preserves_seeded_fields_and_commits_across_sessions(test_database, monkeypatch):
    if os.getenv("TEST_DISPOSABLE_POSTGRES") != "1":
        pytest.skip("Requires a separate database on disposable PostgreSQL.")
    assert test_database.url.host == "127.0.0.1" and test_database.url.port not in (5432, 5433)
    name = "teyvatcore_profile_" + uuid4().hex
    with test_database.connect().execution_options(isolation_level="AUTOCOMMIT") as control:
        control.exec_driver_sql(f'CREATE DATABASE "{name}"')
    engine = create_engine(test_database.url.set(database=name))
    try:
        Base.metadata.create_all(engine)
        with engine.begin() as db:
            db.exec_driver_sql((BACKEND / "dev_seed/verification_schema.sql").read_text(encoding="utf-8"))
        with Session(engine, expire_on_commit=False) as db, db.begin():
            account = person(db)
            password = "Fixture-only profile password"
            original_hash = password_hash.hash(password)
            account.hashed_password = original_hash
            db.execute(text("""
                INSERT INTO employee_profiles(employee_id,mobile_number,address_line1,address_line2,personal_email,birth_date)
                VALUES (:id,'+63 912 000 1234','Existing address','Unit 20','private@example.invalid','1990-01-01')
            """), {"id": account.id})

        def isolated():
            with Session(engine) as db:
                yield db

        monkeypatch.setitem(app.dependency_overrides, get_db, isolated)
        with TestClient(app) as api:
            auth = headers(account)
            assert api.get(PATH, headers=auth).status_code == 503
            assert api.patch(PATH, headers=auth, json={"full_name": "Must not persist"}).status_code == 503
            with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as db:
                migration = (BACKEND / "migrations/015_employee_self_service_profile.sql").read_text(encoding="utf-8")
                for _ in range(2):
                    db.exec_driver_sql(migration, execution_options={"no_parameters": True})
                assert db.scalar(text("SELECT to_regclass('ppr_reviewer_designation_history')")) is None
            before = api.get(PATH, headers=auth).json()
            assert before["full_name"] == "Profile Fixture"
            assert before["country"] == "Philippines" and before["phone_number"] == "+63 912 000 1234"
            assert before["residential_address"] == "Existing address"
            assert "private@example.invalid" not in str(before) and "1990-01-01" not in str(before)
            response = api.patch(PATH, headers=auth, json={
                "full_name": "Saved Name", "country": None, "professional_summary": "Saved summary",
            })
            assert response.status_code == 200
        with TestClient(app) as fresh_client:
            login = fresh_client.post("/auth/login", json={"email": account.email, "password": password})
            assert login.status_code == 200 and login.json()["employee"]["full_name"] == "Saved Name"
            new_session = {"Authorization": f"Bearer {login.json()['access_token']}"}
            assert fresh_client.get(PATH, headers=new_session).json() == response.json()
        with engine.connect() as db:
            assert db.execute(text("""
                SELECT e.full_name,e.role,e.hashed_password,p.address_line2,p.personal_email,p.birth_date::text
                FROM employees e JOIN employee_profiles p ON p.employee_id=e.id WHERE e.id=:id
            """), {"id": account.id}).one() == (
                "Saved Name", "employee", original_hash, "Unit 20", "private@example.invalid", "1990-01-01")
    finally:
        engine.dispose()
        with test_database.connect().execution_options(isolation_level="AUTOCOMMIT") as control:
            control.exec_driver_sql(f'DROP DATABASE "{name}" WITH (FORCE)')
