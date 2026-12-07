"""Official identity coverage against the versioned disposable HR schema."""

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.main import app
from app.modules.auth.router import get_db
from app.modules.hr import personnel
from tests.test_hr_onboarding import ADMIN, account, fixture, link, onboarding_database, submit, verified


def checked(response, status=200):
    assert response.status_code == status, response.text
    return response.json()


def create_identity(client, db):
    hr, admin, onboarding, person = fixture(db)
    department = db.scalar(text("SELECT department_id FROM hr_personnel WHERE id=:id"), {"id": person})
    _, outsider = account(db, "hr")
    created = checked(client.post("/hr/personnel", headers=hr, json={
        "department_id": department, "prospect_name": "Fictional Intake",
        "official_identity": {"full_legal_name": "  Jose\u0301   李  ", "given_name": "José", "family_name": "李"},
    }), 201)
    path = f"/hr/personnel/{created['id']}"
    return hr, admin, outsider, path, created["id"]


def review(client, path, hr, page, outcome="verified"):
    return checked(client.post(path + "/official-identity/verification", headers=hr, json={
        "version": page["version"], "revision_id": page["current"]["id"], "method": "in_person", "outcome": outcome,
    }))


def test_official_identity_is_scoped_normalized_and_versioned(client, db_session):
    hr, admin, outsider, path, _ = create_identity(client, db_session)
    endpoint = path + "/official-identity"
    original = checked(client.get(endpoint, headers=hr))
    assert original["current"]["full_legal_name"] == "Jos\u00e9 \u674e"
    assert original["current"]["middle_name"] is None
    assert "official_identity" not in checked(client.get(path, headers=hr))
    checked(client.get(endpoint, headers=admin), 403)
    checked(client.get(endpoint, headers=outsider), 404)
    payload = {"version": original["version"], "identity": {"full_legal_name": " \u05e0\u05d5\u05e2\u05d4 "}}
    checked(client.put(endpoint, headers=outsider, json=payload), 404)
    changed = checked(client.put(endpoint, headers=hr, json=payload))
    assert changed["current"]["full_legal_name"] == "\u05e0\u05d5\u05e2\u05d4"
    assert changed["current"]["given_name"] is None and changed["current"]["family_name"] is None
    assert changed["current"]["previous_id"] == original["current"]["id"]
    assert len(changed["revisions"]) == 2
    checked(client.put(endpoint, headers=hr, json=payload), 409)
    assert checked(client.put(endpoint, headers=hr, json={**payload, "version": changed["version"]})) == changed


def test_material_correction_invalidates_pending_handoff_but_preserves_completed_link(client, db_session):
    hr, admin, _, path, person = create_identity(client, db_session)
    endpoint = path + "/official-identity"
    onboarding = path + "/onboarding"
    page = checked(client.get(endpoint, headers=hr))
    email = "official-fixture@example.com"
    payload = {"version": page["version"], "work_email": email, "method": "in_person", "identity_confirmed": True}
    checked(client.post(onboarding + "/verification", headers=hr, json=payload), 409)
    page = review(client, path, hr, page)
    assert page["evidence"]["outcome"] == "verified"
    first = verified(client, onboarding, hr, email, page["version"])
    handoff = checked(submit(client, onboarding, hr, first, page["version"]), 201)["id"]
    page = checked(client.put(endpoint, headers=hr, json={
        "version": page["version"], "identity": {"full_legal_name": "Revised Official Name"},
    }))
    assert page["evidence"] is None
    assert checked(client.get(f"{ADMIN}/{handoff}", headers=admin))["verification_current"] is False
    checked(client.post(f"{ADMIN}/{handoff}/provision", headers=admin, json={"version": 1}), 409)
    page = review(client, path, hr, page)
    second = verified(client, onboarding, hr, email, page["version"])
    checked(client.post(onboarding + f"/handoffs/{handoff}/cancel", headers=hr, json={"version": 1}))
    handoff = checked(submit(client, onboarding, hr, second, page["version"]), 201)["id"]
    employee, _ = account(db_session, "employee", email=email)
    checked(link(client, handoff, admin, employee))
    page = checked(client.get(endpoint, headers=hr))
    checked(client.put(endpoint, headers=hr, json={
        "version": page["version"], "identity": {"full_legal_name": "Later Official Name"},
    }))
    assert db_session.execute(text("""
        SELECT p.employee_id,e.full_name,e.email,h.state FROM hr_personnel p
        JOIN employees e ON e.id=p.employee_id JOIN hr_account_handoffs h ON h.personnel_id=p.id
        WHERE p.id=:person AND h.id=:handoff
    """), dict(person=person, handoff=handoff)).one() == (employee, "Fictional Intake", email, "linked")


def test_audit_failure_rolls_back_identity_revision_and_version(client, db_session, monkeypatch):
    hr, _, _, path, person = create_identity(client, db_session)
    endpoint = path + "/official-identity"
    original = checked(client.get(endpoint, headers=hr))

    def fail(*args, **kwargs):
        raise RuntimeError("synthetic audit failure")

    monkeypatch.setattr(personnel, "audit", fail)
    with pytest.raises(RuntimeError, match="synthetic audit failure"), db_session.begin_nested():
        client.put(endpoint, headers=hr, json={"version": original["version"],
            "identity": {"full_legal_name": "Must Not Persist"}})
    assert checked(client.get(endpoint, headers=hr)) == original
    assert db_session.scalar(text("""
        SELECT count(*) FROM hr_official_identity_revisions WHERE personnel_id=:person
    """), {"person": person}) == 1


def test_additive_upgrade_and_concurrent_identity_updates(onboarding_database, monkeypatch):
    engine, onboarding_migration = onboarding_database
    with Session(engine) as db, db.begin():
        hr, _, _, person = fixture(db)

    def sessions():
        with Session(engine) as db:
            yield db

    monkeypatch.setitem(app.dependency_overrides, get_db, sessions)
    path = f"/hr/personnel/{person}"
    with TestClient(app) as client:
        baseline = checked(client.get(path, headers=hr))
        checked(client.get(path + "/official-identity", headers=hr), 503)
        with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as db:
            for migration in (onboarding_migration, onboarding_migration.with_name("026_hr_official_identity.sql")):
                db.exec_driver_sql(migration.read_text(encoding="utf-8"), execution_options={"no_parameters": True})
        assert checked(client.get(path, headers=hr)) == baseline
        endpoint = path + "/official-identity"
        original = checked(client.get(endpoint, headers=hr))
        assert original["current"] is None
        race = Barrier(2)

        def correct(name):
            race.wait(timeout=10)
            return client.put(endpoint, headers=hr, json={
                "version": original["version"], "identity": {"full_legal_name": name},
            }).status_code

        with ThreadPoolExecutor(max_workers=2) as pool:
            assert sorted(pool.map(correct, ["Synthetic Alpha", "Synthetic Beta"])) == [200, 409]
        result = checked(client.get(endpoint, headers=hr))
        assert len(result["revisions"]) == 1
        assert result["version"] == original["version"] + 1
