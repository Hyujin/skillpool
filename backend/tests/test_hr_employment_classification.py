"""Classification changes must use the scoped, versioned employment audit."""

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.main import app
from app.modules.auth.router import get_db
from tests.test_hr_employee_numbers import migrate
from tests.test_hr_employment import create_lifecycle_record, lifecycle, path, payload, token
from tests.test_hr_onboarding import account, onboarding_database


def commence(client, scenario):
    headers, departments, titles, person, day = scenario
    url = path(person)
    response = client.post(url + "/commence", headers=headers,
                           json=payload(day, departments[0], titles[0], token(person, headers, 1)))
    assert response.status_code == 201, response.text
    receipt = response.json()
    return url, f"{url}/{receipt['episode_id']}/classification-correction", receipt


def test_classification_correction_scope_version_and_audit(client, db_session, lifecycle):
    headers, departments, _, person, _ = lifecycle
    url, endpoint, receipt = commence(client, lifecycle)
    before = client.get(url, headers=headers).json()
    assert before["classification_corrections_available"] is True
    correction = dict(version=receipt["version"], classification="CONTRACTUAL", reason="Verified contract.")
    _, manager = account(db_session, "manager")
    assert client.post(endpoint, headers=manager, json=correction).status_code == 403
    limited_id, limited = account(db_session, "hr")
    db_session.execute(text("INSERT INTO hr_scope_grants VALUES (:actor,:department)"),
                       dict(actor=limited_id, department=departments[1]))
    assert client.post(endpoint, headers=limited, json=correction).status_code == 404
    same = {**correction, "classification": "REGULAR"}
    assert client.post(endpoint, headers=headers, json=same).status_code == 409
    response = client.post(endpoint, headers=headers, json=correction)
    assert response.status_code == 201, response.text
    assert client.post(endpoint, headers=headers, json=correction).status_code == 409
    after = client.get(url, headers=headers).json()
    assert after == {**before, "version": response.json()["version"],
                     "episode": {**before["episode"], "classification": "CONTRACTUAL"}}
    entry, = client.get(url + "/history?kind=historical_corrections", headers=headers).json()["records"]
    assert entry["kind"] == "classification" and entry["reason"] == correction["reason"]
    assert entry["actor_id"] and entry["recorded_at"]
    assert entry["original"]["episode"] == {**before["episode"], "personnel_id": person}
    assert entry["corrected"]["episode"] == {**after["episode"], "personnel_id": person}
    assert db_session.scalar(text("SELECT employment_version FROM hr_historical_corrections WHERE id=:id"),
                             {"id": entry["id"]}) == 2


def test_classification_requires_audit_and_rolls_back_on_failure(client, db_session, lifecycle):
    headers, _, _, _, _ = lifecycle
    url, endpoint, receipt = commence(client, lifecycle)
    before = client.get(url, headers=headers).json()
    with pytest.raises(DBAPIError, match="audited correction"), db_session.begin_nested():
        db_session.execute(text("UPDATE hr_employment_episodes SET classification='INTERN' WHERE id=:id"),
                           {"id": receipt["episode_id"]})
    db_session.execute(text("""
        CREATE FUNCTION pg_temp.fail_classification_update() RETURNS trigger LANGUAGE plpgsql
        AS $$BEGIN RAISE EXCEPTION 'injected episode update failure'; END$$;
        CREATE TRIGGER fail_classification_update BEFORE UPDATE ON hr_employment_episodes
        FOR EACH ROW EXECUTE FUNCTION pg_temp.fail_classification_update();
    """))
    with pytest.raises(DBAPIError, match="injected episode update failure"):
        client.post(endpoint, headers=headers, json=dict(version=receipt["version"],
                    classification="INTERN", reason="Verified contract."))
    assert client.get(url, headers=headers).json() == before
    assert client.get(url + "/history?kind=historical_corrections", headers=headers).json()["records"] == []


def test_classification_upgrade_and_concurrent_writes(onboarding_database, monkeypatch):
    engine, source = onboarding_database
    migrate(engine, source.parent, tuple(file.name for file in sorted(source.parent.glob("*.sql"))
            if 18 <= int(file.name[:3]) <= 28))

    def sessions():
        with Session(engine) as db:
            yield db

    monkeypatch.setitem(app.dependency_overrides, get_db, sessions)
    with Session(engine) as db, db.begin():
        scenario = create_lifecycle_record(db)
        second_id, second = account(db, "hr")
        db.execute(text("INSERT INTO hr_scope_grants VALUES (:actor,:department)"),
                   dict(actor=second_id, department=scenario[1][0]))

    headers, _, _, person, _ = scenario
    with TestClient(app) as client:
        url, endpoint, receipt = commence(client, scenario)
        before = client.get(url, headers=headers).json()
        assert client.post(endpoint, headers=headers, json=dict(version=receipt["version"],
                           classification="INTERN", reason="Verified contract.")).status_code == 503
        migrate(engine, source.parent, ("029_hr_classification_corrections.sql",))
        assert client.get(url, headers=headers).json() == {**before, "classification_corrections_available": True}
        barrier = Barrier(2)

        def correct(arguments):
            identity, classification = arguments
            barrier.wait(timeout=10)
            return client.post(endpoint, headers=identity, json=dict(
                version=token(person, identity, 2), classification=classification, reason="Verified contract.",
            )).status_code

        with ThreadPoolExecutor(2) as pool:
            assert sorted(pool.map(correct, [(headers, "INTERN"), (second, "CONTRACTUAL")])) == [201, 409]
        entries = client.get(url + "/history?kind=historical_corrections", headers=headers).json()["records"]
        assert len(entries) == 1
