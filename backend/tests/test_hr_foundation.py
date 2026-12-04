"""Exercise the mounted HR API and migration 017 against PostgreSQL."""

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.core.security import create_access_token
from app.shared.models import Employee


PATH = "/hr/personnel"


def actor(db, role, *, active=True):
    employee = Employee(full_name=f"Fictional {role}", email=f"{role}-{active}@example.test",
                        role=role, is_active=active, hashed_password="unused")
    db.add(employee)
    db.flush()
    return employee.id, {"Authorization": f"Bearer {create_access_token(employee.id)}"}


@pytest.fixture
def scoped(db_session):
    db = db_session
    hr, headers = actor(db, "hr")
    departments = db.execute(text("""
        INSERT INTO departments(name) VALUES ('Stage 11 Alpha'), ('Stage 11 Beta') RETURNING id
    """)).scalars().all()
    db.execute(text("INSERT INTO hr_scope_grants VALUES (:actor, :department)"),
               {"actor": hr, "department": departments[0]})
    return hr, headers, *departments


def intake(department, reference="HR-001"):
    return {"department_id": department, "intake_reference": reference, "prospect_name": "Fictional Person"}


@pytest.mark.parametrize("role,expected", [(None, 401), ("employee", 403), ("manager", 403),
                                           ("admin", 403), ("unknown", 403)])
def test_hr_denies_other_roles(client, db_session, role, expected):
    headers = actor(db_session, role)[1] if role else {}
    assert client.get(PATH, headers=headers).status_code == expected
    assert client.post(PATH, headers=headers, json=intake(1)).status_code == expected
    assert client.get("/hr/organization", headers=headers).status_code == expected


def test_personnel_intake_audit_paging_and_profile_compatibility(client, db_session, scoped):
    hr, headers, department, other = scoped
    count = db_session.scalar(text("SELECT count(*) FROM employees"))
    first = client.post(PATH, headers=headers, json=intake(department, "hr-001"))
    assert first.status_code == 201, first.text
    data = first.json()
    assert first.headers["cache-control"] == "no-store"
    assert data["intake_reference"] == "HR-001"
    assert data["has_account"] is False
    assert data["employment_episodes"] == []
    assert db_session.scalar(text("SELECT count(*) FROM employees")) == count
    assert client.post(PATH, headers=headers, json=intake(department)).status_code == 409
    assert client.post(PATH, headers=headers, json=intake(other)).status_code == 404
    invalid = client.post(PATH, headers=headers, json={**intake(department), "personal_email": "private@example.test"})
    assert invalid.status_code == 422 and "private@example.test" not in invalid.text
    second = client.post(PATH, headers=headers, json=intake(department, "HR-002"))
    assert second.status_code == 201
    page = client.get(PATH, headers=headers, params={"limit": 1, "q": "Fictional"}).json()
    assert [r["id"] for r in page["records"]] == [data["id"]]
    assert client.get(PATH, headers=headers, params={"cursor": page["next_cursor"]}).json()["records"][0]["id"] == second.json()["id"]
    assert client.get(PATH, headers=headers, params={"q": "%"}).json()["records"] == []
    assert client.get("/employees/me/profile", headers=headers).status_code == 200
    events = db_session.execute(text("SELECT actor_id,operation,changed_fields FROM hr_audit_events WHERE actor_id=:id"),
                                {"id": hr}).all()
    assert len(events) == 2 and all(event.actor_id == hr and event.operation == "personnel.create" for event in events)
    assert "Fictional Person" not in str(events)


def test_scope_units_and_version_checks(client, db_session, scoped):
    _, headers, department, other = scoped
    secret = db_session.execute(text("""
        INSERT INTO hr_personnel(department_id,intake_reference,prospect_name)
        VALUES (:department,'OTHER-1','Hidden person') RETURNING id
    """), {"department": other}).scalar_one()
    assert client.get(f"{PATH}/{secret}", headers=headers).status_code == 404
    patch = {"version": 1, "unit_id": None, "job_title_id": None}
    assert client.patch(f"{PATH}/{secret}", headers=headers, json=patch).status_code == 404
    assert client.get(PATH, headers=headers, params={"q": "Hidden", "department_id": other}).json()["records"] == []
    path = "/hr/organization/units"
    unauthorized = client.post(path, headers=headers, json={"department_id": other, "name": "Foreign"})
    assert unauthorized.status_code == 404
    unit = client.post(path, headers=headers, json={"department_id": department, "name": "Operations"})
    assert unit.status_code == 201, unit.text
    assert client.post(path, headers=headers, json={"department_id": department, "name": "operations"}).status_code == 409
    unit_id = unit.json()["id"]
    record = client.post(PATH, headers=headers, json=intake(department)).json()
    changed = client.patch(f"{PATH}/{record['id']}", headers=headers, json={**patch, "unit_id": unit_id})
    assert changed.status_code == 200 and changed.json()["version"] == 2
    assert client.patch(f"{PATH}/{record['id']}", headers=headers, json=patch).status_code == 409
    update = client.patch(f"{path}/{unit_id}", headers=headers,
                          json={"version": 1, "name": "Operations", "is_active": False})
    assert update.status_code == 200 and not update.json()["is_active"]
    assert client.post(PATH, headers=headers, json={**intake(department, "HR-002"), "unit_id": unit_id}).status_code == 422


def test_history_is_read_only_and_episodes_cannot_overlap(client, db_session, scoped):
    hr, headers, department, _ = scoped
    record = db_session.execute(text("""
        INSERT INTO hr_personnel(employee_id,department_id,intake_reference)
        VALUES (:employee,:department,'LINKED-1') RETURNING id
    """), {"employee": hr, "department": department}).scalar_one()
    db_session.execute(text("""
        INSERT INTO hr_employment_episodes(personnel_id, starts_on, ends_before)
        VALUES (:id,'2020-01-01','2021-01-01'), (:id,'2021-01-01',NULL)
    """), {"id": record})
    with pytest.raises(IntegrityError), db_session.begin_nested():
        db_session.execute(text("""
            INSERT INTO hr_employment_episodes(personnel_id, starts_on, ends_before)
            VALUES (:id,'2020-12-01','2021-02-01')
        """), {"id": record})
    result = client.get(f"{PATH}/{record}", headers=headers).json()
    assert result["has_account"] and result["display_name"] == "Fictional hr"
    assert result["employment_episodes"] == [
        {"starts_on": "2021-01-01", "ends_before": None},
        {"starts_on": "2020-01-01", "ends_before": "2021-01-01"},
    ]
    assert client.patch(f"{PATH}/{record}", headers=headers,
                        json={"version": 1, "unit_id": None, "job_title_id": None}).status_code == 403


def test_audit_failure_rolls_back_creation(client, db_session, scoped, monkeypatch):
    hr_id, headers, department, _ = scoped
    from app.modules.hr import personnel as hr

    def fail_audit(db, *args, **kwargs):
        db.execute(text("SELECT 1 / 0"))

    with monkeypatch.context() as patch:
        patch.setattr(hr, "audit", fail_audit)
        # The API session is transaction-isolated by the shared fixture. A
        # nested transaction reproduces request rollback after the SQL error.
        from sqlalchemy.exc import DBAPIError
        with pytest.raises(DBAPIError), db_session.begin_nested():
            client.post(PATH, headers=headers, json=intake(department))

    assert client.get(PATH, headers=headers).json()["records"] == []
    assert db_session.scalar(text("SELECT count(*) FROM hr_audit_events WHERE actor_id=:id"), {"id": hr_id}) == 0
    assert client.post(PATH, headers=headers, json=intake(department)).status_code == 201
    with pytest.raises(DBAPIError), db_session.begin_nested():
        db_session.execute(text("DELETE FROM hr_audit_events"))


def test_upgrade_preserves_employment_and_handles_missing_schema(test_database, monkeypatch):
    import os
    from pathlib import Path
    from uuid import uuid4

    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session

    from app.main import app
    from app.modules.auth.router import get_db
    from app.shared.models import Base

    if os.getenv("TEST_DISPOSABLE_POSTGRES") != "1":
        pytest.skip("Requires a separate database on disposable PostgreSQL.")
    url = test_database.url
    assert url.host == "127.0.0.1" and url.port not in (5432, 5433) and url.database == "teyvatcore_test"
    name = "teyvatcore_hr_" + uuid4().hex
    with test_database.connect().execution_options(isolation_level="AUTOCOMMIT") as control:
        control.exec_driver_sql(f'CREATE DATABASE "{name}"')
    engine = create_engine(url.set(database=name))
    migrations = Path(__file__).resolve().parents[1] / "migrations"

    def apply(*numbers):
        with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as connection:
            for number in numbers:
                path, = migrations.glob(f"{number:03}_*.sql")
                connection.exec_driver_sql(path.read_text(encoding="utf-8"),
                                           execution_options={"no_parameters": True})

    def isolated():
        with Session(engine) as db:
            yield db

    try:
        Base.metadata.create_all(engine)
        apply(2, 4)
        with Session(engine) as db, db.begin():
            employee, headers = actor(db, "hr")
            db.execute(text("INSERT INTO employee_employment(employee_id, hire_date) VALUES (:id,'2020-01-01')"),
                       {"id": employee})
        monkeypatch.setitem(app.dependency_overrides, get_db, isolated)
        with TestClient(app) as api:
            assert api.get(PATH, headers=headers).status_code == 503
            apply(17)
            assert api.get(PATH, headers=headers).json() == {"records": [], "next_cursor": None}
        with engine.connect() as db:
            assert db.scalar(text("SELECT hire_date::text FROM employee_employment")) == "2020-01-01"
            assert db.scalar(text("SELECT count(*) FROM hr_employment_episodes")) == 0
            assert db.scalar(text("SELECT count(*) FROM employees")) == 1
    finally:
        engine.dispose()
        with test_database.connect().execution_options(isolation_level="AUTOCOMMIT") as control:
            control.exec_driver_sql(f'DROP DATABASE "{name}"')
