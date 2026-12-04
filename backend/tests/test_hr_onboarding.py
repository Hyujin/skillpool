"""PostgreSQL and FastAPI coverage for verified account handoffs."""

import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from app.core.security import create_access_token
from app.main import app
from app.modules.hr import onboarding as hr_onboarding
from app.modules.auth.router import get_db
from app.shared.models import Base, Employee

ADMIN = "/administration/account-handoffs"


def account(db, role, *, email=None, name="Fictional Intake", active=True):
    row = Employee(email=email or f"{uuid4().hex}@example.com", full_name=name, role=role,
                   is_active=active, hashed_password="fixture-only")
    db.add(row)
    db.flush()
    return row.id, {"Authorization": f"Bearer {create_access_token(row.id)}"}


def fixture(db, *, scope=True):
    actor, hr = account(db, "hr")
    _, admin = account(db, "admin")
    dept = db.scalar(text("INSERT INTO departments(name) VALUES (:name) RETURNING id"), {"name": str(uuid4())})
    if scope:
        db.execute(text("INSERT INTO hr_scope_grants VALUES (:actor,:dept)"), {"actor": actor, "dept": dept})
    pid = db.scalar(text("""
        INSERT INTO hr_personnel(department_id,intake_reference,prospect_name)
        VALUES (:dept,'ONBOARD-1','Fictional Intake') RETURNING id
    """), {"dept": dept})
    return hr, admin, f"/hr/personnel/{pid}/onboarding", pid


def verified(api, path, hr, email, version=1):
    response = api.post(path + "/verification", headers=hr, json={
        "version": version, "work_email": email, "method": "in_person", "identity_confirmed": True,
    })
    assert response.status_code == 201, response.text
    return response.json()["id"]


def submit(api, path, hr, verification=1, version=1):
    return api.post(path + "/handoffs", headers=hr, json={"version": version, "verification_id": verification})


def pending(api, path, hr, email):
    response = submit(api, path, hr, verified(api, path, hr, email))
    assert response.status_code == 201, response.text
    return response.json()["id"]


def link(api, hid, admin, target, **kwargs):
    return api.post(f"{ADMIN}/{hid}/link", headers=admin,
                    json={"version": 1, "employee_id": target, "identity_confirmed": True}, **kwargs)


def test_provision_activate_and_preserve_employment(client, db_session):
    hr, admin, _, manual_pid = fixture(db_session)
    department = db_session.scalar(text("SELECT department_id FROM hr_personnel WHERE id=:id"), {"id": manual_pid})
    created = client.post("/hr/personnel", headers=hr, json={
        "department_id": department, "prospect_name": "Fictional Intake",
    })
    assert created.status_code == 201, created.text
    pid = created.json()["id"]
    reference = created.json()["intake_reference"]
    path = f"/hr/personnel/{pid}/onboarding"
    assert submit(client, path, hr).status_code == 409
    email = "onboarding-activate@example.com"
    hid = pending(client, path, hr, email)
    db_session.execute(text("INSERT INTO hr_employment_episodes(personnel_id,starts_on) VALUES (:pid,'2099-01-01')"),
                       {"pid": pid})
    assert client.get(ADMIN, headers=hr).status_code == 403
    queue = client.get(ADMIN, headers=admin).json()["records"]
    assert hid in [row["id"] for row in queue] and "work_email" not in queue[-1]
    handoff = client.get(f"{ADMIN}/{hid}", headers=admin).json()
    assert handoff["match"] == "none"
    assert handoff["intake_reference"] == reference
    action = f"{ADMIN}/{hid}/provision"
    response = client.post(action, headers=admin, json={"version": 1})
    assert response.status_code == 201, response.text
    assert response.headers["cache-control"] == "no-store"
    token = response.json()["activation_token"]
    status = client.get(path, headers=hr)
    assert status.json()["account_status"] == "pending_activation"
    assert token not in status.text
    assert token not in client.get(path + "/history", headers=hr).text
    assert client.get(f"{ADMIN}/{hid}", headers=admin).status_code == 404
    assert client.post(action, headers=admin, json={"version": 1}).status_code == 409
    assert client.post(path + f"/handoffs/{hid}/cancel", headers=hr, json={"version": 2}).status_code == 409
    secret = "Disposable onboarding password"
    assert client.post("/auth/activate", json={"token": "sp_" + "a" * 43, "password": secret}).status_code == 400
    db_session.execute(text("""
        UPDATE account_activations SET expires_at=clock_timestamp()-interval '1 second'
        WHERE employee_id=(SELECT employee_id FROM hr_personnel WHERE id=:id)
    """), {"id": pid})
    assert client.post("/auth/activate", json={"token": token, "password": secret}).status_code == 400
    db_session.execute(text("""
        UPDATE account_activations SET expires_at=clock_timestamp()+interval '1 hour'
        WHERE employee_id=(SELECT employee_id FROM hr_personnel WHERE id=:id)
    """), {"id": pid})
    assert client.post("/auth/activate", json={"token": token, "password": secret}).status_code == 204
    assert client.post("/auth/activate", json={"token": token, "password": secret}).status_code == 400
    assert client.get(path, headers=hr).json()["account_status"] == "active"
    assert client.get(f"/hr/personnel/{pid}", headers=hr).json()["intake_reference"] == reference
    employee = db_session.execute(text("""
        SELECT e.id,e.role FROM employees e JOIN hr_personnel p ON p.employee_id=e.id WHERE p.id=:id
    """), {"id": pid}).one()
    assert employee.role == "employee"
    assert not db_session.scalar(text("SELECT EXISTS(SELECT 1 FROM employee_employment WHERE employee_id=:id)"),
                                 {"id": employee.id})
    employee_headers = {"Authorization": f"Bearer {create_access_token(employee.id)}"}
    assert client.get("/auth/me", headers=employee_headers).status_code == 200
    assert client.get(ADMIN, headers=employee_headers).status_code == 403
    assert client.get(path, headers=employee_headers).status_code == 403


def test_grants_and_cross_department_enumeration(client, db_session):
    hr, admin, path, _ = fixture(db_session)
    other, _, foreign, _ = fixture(db_session)
    unscoped, _, record, _ = fixture(db_session, scope=False)
    hid = pending(client, path, hr, "scoped-onboarding@example.com")
    assert client.get(path, headers=other).status_code == 404
    assert client.get(path + "/history", headers=other, params={"before": hid+1}).status_code == 404
    assert client.get(record, headers=unscoped).status_code == 404
    assert submit(client, foreign, hr).status_code == 404
    assert client.get(path, headers=admin).status_code == 403
    assert client.get(path).status_code == 401
    for role in ("employee", "manager"):
        _, headers = account(db_session, role)
        assert submit(client, path, headers).status_code == 403
        assert client.get(ADMIN, headers=headers).status_code == 403
    assert link(client, hid, hr, 1).status_code == 403


def test_return_correct_reverify_resubmit_and_link(client, db_session):
    hr, admin, path, pid = fixture(db_session)
    email = "onboarding-link@example.com"
    target, _ = account(db_session, "employee", email=email, name="Corrected Name")
    discovery = ADMIN + "/account-discovery"
    assert client.post(discovery, headers=hr, json={"work_email": email}).status_code == 403
    assert client.post(discovery, headers=admin, json={"work_email": "absent@example.com"}).json() == {"state": "no_match"}
    assert client.post(discovery, headers=admin, json={"work_email": email}).json() == {"state": "available"}
    hid = pending(client, path, hr, email)
    initial = client.get(f"{ADMIN}/{hid}", headers=admin).json()
    assert initial["match"] == "conflict" and initial["match_issue"] == "identity_mismatch"
    assert link(client, hid, admin, target).status_code == 409
    assert client.patch(path + "/identity", headers=hr,
                        json={"version": 1, "prospect_name": "Corrected Name"}).status_code == 200
    assert not client.get(path, headers=hr).json()["verified"]
    assert link(client, hid, admin, target).status_code == 409
    assert client.post(f"{ADMIN}/{hid}/review", headers=admin, json={
        "version": 1, "action": "return", "reason": "identity_mismatch",
    }).status_code == 200
    verification = verified(client, path, hr, email, version=2)
    accepted = submit(client, path, hr, verification, version=2)
    assert accepted.status_code == 201, accepted.text
    second = accepted.json()["id"]
    assert client.get(f"{ADMIN}/{second}", headers=admin).json()["candidate_id"] == target
    assert link(client, second, admin, target).json() == {"state": "linked"}
    assert client.post(discovery, headers=admin, json={"work_email": email}).json() == {"state": "linked"}
    assert [row["state"] for row in client.get(path + "/history", headers=hr).json()["records"]] == ["linked","returned"]
    assert db_session.scalar(text("SELECT employee_id FROM hr_personnel WHERE id=:id"), {"id": pid}) == target
    assert "verification_invalidated" in db_session.execute(text(
        "SELECT operation FROM hr_onboarding_events WHERE personnel_id=:id"), {"id": pid}).scalars().all()


@pytest.mark.parametrize("conflict", ["already_linked", "inactive", "ambiguous"])
def test_existing_account_conflicts(client, db_session, conflict):
    hr, admin, path, pid = fixture(db_session)
    email = "ambiguous-account@example.com"
    target, _ = account(db_session, "employee", email=email)
    hid = pending(client, path, hr, email)
    if conflict == "already_linked":
        db_session.execute(text("""
           INSERT INTO hr_personnel(employee_id,department_id,intake_reference)
           SELECT :account,department_id,'ALREADY-LINKED' FROM hr_personnel WHERE id=:id
        """), {"account": target, "id": pid})
    if conflict == "inactive":
        assert client.get(f"{ADMIN}/{hid}", headers=admin).json()["match"] == "eligible"
        db_session.execute(text("UPDATE employees SET is_active=false WHERE id=:id"), {"id": target})
    if conflict == "ambiguous":
        account(db_session, "employee", email=email.upper())
    issue = "ineligible_account" if conflict == "inactive" else conflict
    assert client.get(f"{ADMIN}/{hid}", headers=admin).json()["match_issue"] == issue
    assert link(client, hid, admin, target).status_code == 409
    assert client.post(f"{ADMIN}/{hid}/provision", headers=admin, json={"version":1}).status_code == 409
    assert client.get(path, headers=hr).json()["handoff"]["state"] == "pending"


@pytest.mark.parametrize("step", ["activation", "audit"])
def test_provision_failure_rolls_back_new_account(client, db_session, monkeypatch, step):
    hr, admin, path, _ = fixture(db_session)
    email = "onboarding-rollback@example.com"
    hid = pending(client, path, hr, email)
    from sqlalchemy.exc import DBAPIError
    from app.modules.auth import accounts

    def fail(db, *args, **kwargs):
        db.execute(text("SELECT 1/0"))

    with monkeypatch.context() as patch:
        if step == "activation":
            patch.setattr(accounts, "issue_activation", fail)
        else:
            patch.setattr(hr_onboarding, "event", fail)
        with pytest.raises(DBAPIError), db_session.begin_nested():
            client.post(f"{ADMIN}/{hid}/provision", headers=admin, json={"version":1})
    assert not db_session.scalar(text("SELECT id FROM employees WHERE email=:email"), {"email":email})
    assert client.get(path, headers=hr).json()["handoff"]["state"] == "pending"


def test_reverification_cannot_change_a_pending_handoffs_email(client, db_session):
    hr, admin, path, _ = fixture(db_session)
    hid = pending(client, path, hr, "original-work-address@example.com")
    replacement = verified(client, path, hr, "corrected-work-address@example.com")
    detail = client.get(f"{ADMIN}/{hid}", headers=admin).json()
    assert detail["work_email"] == "original-work-address@example.com"
    assert detail["verification_current"] is False
    assert client.post(f"{ADMIN}/{hid}/provision", headers=admin, json={"version": 1}).status_code == 409
    assert submit(client, path, hr, replacement).status_code == 409


def test_cancel_pending_and_reject_terminal(client, db_session):
    hr, admin, path, _ = fixture(db_session)
    hid = pending(client, path, hr, "cancel-then-reject@example.com")
    cancel = path + f"/handoffs/{hid}/cancel"
    assert client.post(cancel, headers=hr, json={"version": 1}).json() == {"state": "cancelled"}
    assert client.post(cancel, headers=hr, json={"version": 2}).status_code == 409
    verification = client.get(path, headers=hr).json()["verification"]["id"]
    second = submit(client, path, hr, verification).json()["id"]
    assert client.post(f"{ADMIN}/{second}/review", headers=admin, json={
        "version": 1, "action": "reject", "reason": "other_policy",
    }).json() == {"state": "rejected"}
    assert submit(client, path, hr, verification).status_code == 409


@pytest.fixture
def onboarding_database(test_database):
    if os.getenv("TEST_DISPOSABLE_POSTGRES") != "1":
        pytest.skip("Requires disposable PostgreSQL and independent sessions")
    assert test_database.url.database == "teyvatcore_test" and test_database.url.port not in (5432,5433)
    name = "teyvatcore_onboarding_" + uuid4().hex
    with test_database.connect().execution_options(isolation_level="AUTOCOMMIT") as connection:
        connection.exec_driver_sql(f'CREATE DATABASE "{name}"')
    engine = create_engine(test_database.url.set(database=name))
    try:
        Base.metadata.create_all(engine)
        migrations = Path(__file__).resolve().parents[1] / "migrations"
        with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as connection:
            for number in (2, 4, 13, 17):
                path, = migrations.glob(f"{number:03}_*.sql")
                connection.exec_driver_sql(path.read_text(encoding="utf-8"),
                                           execution_options={"no_parameters": True})
        yield engine, migrations / "018_hr_onboarding.sql"
    finally:
        engine.dispose()
        with test_database.connect().execution_options(isolation_level="AUTOCOMMIT") as connection:
            connection.exec_driver_sql(f'DROP DATABASE "{name}"')


def test_upgrade_and_concurrent_administrator_decisions(onboarding_database, monkeypatch):
    engine, migration = onboarding_database

    def sessions():
        with Session(engine) as db:
            yield db
    monkeypatch.setitem(app.dependency_overrides, get_db, sessions)
    with Session(engine) as db, db.begin():
        hr, first, path, pid = fixture(db)
        _, second = account(db, "admin")
    email = f"{uuid4().hex}@example.com"
    with TestClient(app) as api:
        assert api.get(path, headers=hr).status_code == 503
        with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as connection:
            connection.exec_driver_sql(migration.read_text(encoding="utf-8"),
                                       execution_options={"no_parameters": True})
        assert api.get(path, headers=hr).json()["handoff"] is None
        hid = pending(api, path, hr, email)
        barrier = Barrier(2)
        def approve(headers):
            barrier.wait(timeout=10)
            return api.post(f"{ADMIN}/{hid}/provision", headers=headers, json={"version":1}).status_code
        with ThreadPoolExecutor(max_workers=2) as pool:
            assert sorted(pool.map(approve, [first,second])) == [201,409]
    with Session(engine) as db:
        assert db.scalar(text("SELECT count(*) FROM employees WHERE email=:email"), {"email":email}) == 1
        assert db.scalar(text("""SELECT count(*) FROM hr_onboarding_events
                               WHERE personnel_id=:id AND operation='provisioned'"""), {"id":pid}) == 1
