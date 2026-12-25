"""Exercise number reservations through real transactions and separate sessions."""

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from time import monotonic, sleep

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.main import app
from app.modules.auth.router import get_db
from app.modules.hr import employment
from app.modules.hr.scope import today
from tests.test_hr_employment import lifecycle, path, payload, seed_verified_identity, token
from tests.test_hr_onboarding import account, onboarding_database


def migrate(engine, directory, names):
    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as db:
        for name in names:
            db.exec_driver_sql((directory / name).read_text(encoding="utf-8"), execution_options={"no_parameters": True})


@pytest.fixture
def number_database(onboarding_database):
    engine, onboarding = onboarding_database
    migrate(engine, onboarding.parent, (
        onboarding.name, "019_hr_employment_lifecycle.sql", "026_hr_official_identity.sql",
    ))
    return engine, onboarding.parent


def insert_legacy(db, employee, number):
    db.execute(text("INSERT INTO employee_employment(employee_id, employee_number) VALUES (:employee,:number)"),
               dict(employee=employee, number=number))


def test_upgrade_preserves_legacy_and_serializes_commencement_and_claims(number_database, monkeypatch):
    engine, migrations = number_database
    with Session(engine) as db, db.begin():
        legacy_id, _ = account(db, "employee")
        insert_legacy(db, legacy_id, "eMp-000001")
        original_legacy = db.scalar(text("SELECT to_jsonb(e)::text FROM employee_employment e WHERE employee_id=:id"),
                                    {"id": legacy_id})
        hr_ids, headers = zip(*(account(db, "hr") for _ in range(2)))
        department = db.scalar(text("INSERT INTO departments(name) VALUES ('Number fixtures') RETURNING id"))
        title = db.scalar(text("INSERT INTO job_titles(title) VALUES ('Fixture Engineer') RETURNING id"))
        for actor in hr_ids:
            db.execute(text("INSERT INTO hr_scope_grants VALUES (:actor,:department)"), dict(actor=actor, department=department))
        people = [db.scalar(text("""
            INSERT INTO hr_personnel (department_id,intake_reference,prospect_name)
            VALUES (:department,:reference,'Synthetic prospect') RETURNING id
        """), dict(department=department, reference=f"NUM-FIXTURE-{index}")) for index in range(4)]
        for person in people:
            seed_verified_identity(db, person, hr_ids[0])
        day = today(db)

    def sessions():
        with Session(engine) as db:
            yield db

    monkeypatch.setitem(app.dependency_overrides, get_db, sessions)
    with TestClient(app) as api:
        request = payload(day, department, title, token(people[0], headers[0], 1))
        assert api.post(path(people[0]) + "/commence", headers=headers[0], json=request).status_code == 503
        migrate(engine, migrations, ("027_hr_employee_numbers.sql",))
        race = Barrier(2)

        def commence(pair):
            person, actor_headers = pair
            race.wait(timeout=10)
            return api.post(path(person) + "/commence", headers=actor_headers,
                            json=payload(day, department, title, token(person, actor_headers, 1))).status_code

        with ThreadPoolExecutor(max_workers=2) as pool:
            assert sorted(pool.map(commence, [(people[0], headers[0]), (people[0], headers[1])])) == [201, 409]
        assert api.post(path(people[0]) + "/commence", headers=headers[0], json=request).status_code == 409
        assert api.get(path(people[0]), headers=headers[0]).json()["employee_number"] == "EMP-000002"

        # Hold the uncommitted next key while the HR request allocates. The
        # unique index arbitrates even though the claim is not yet visible.
        with Session(engine) as legacy, ThreadPoolExecutor(max_workers=1) as pool:
            next_legacy, _ = account(legacy, "employee")
            insert_legacy(legacy, next_legacy, "emp-000003")

            def second_commencement():
                return api.post(path(people[1]) + "/commence", headers=headers[1],
                                json=payload(day, department, title, token(people[1], headers[1], 1)))

            task = pool.submit(second_commencement)
            try:
                deadline = monotonic() + 8
                with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as observer:
                    while not observer.scalar(text("""
                        SELECT EXISTS (SELECT 1 FROM pg_stat_activity WHERE datname=current_database()
                            AND wait_event_type='Lock' AND query LIKE 'SELECT hr_issue_employee_number%')
                    """)):
                        assert not task.done() and monotonic() < deadline, "Expected HR allocator to wait for the legacy claim"
                        sleep(0.02)
                legacy.commit()
            finally:
                legacy.rollback()
            assert task.result(timeout=10).status_code == 201
        assert api.get(path(people[1]), headers=headers[1]).json()["employee_number"] == "EMP-000004"
        with ThreadPoolExecutor(max_workers=2) as pool:
            assert list(pool.map(commence, [(people[2], headers[0]), (people[3], headers[1])])) == [201, 201]
        assert {api.get(path(person), headers=headers[0]).json()["employee_number"] for person in people[2:]} == {
            "EMP-000005", "EMP-000006",
        }

    with Session(engine) as db, db.begin():
        assert db.scalar(text("SELECT to_jsonb(e)::text FROM employee_employment e WHERE employee_id=:id"),
                         {"id": legacy_id}) == original_legacy
        assert db.scalar(text("SELECT count(*) FROM hr_personnel WHERE employee_id=:id"), {"id": legacy_id}) == 0
        blocked, _ = account(db, "employee")
        for number in ("EMP-000001", "eMP-000002"):
            with pytest.raises(DBAPIError) as error, db.begin_nested():
                insert_legacy(db, blocked, number)
            assert error.value.orig.sqlstate == "23505"
        with pytest.raises(DBAPIError), db.begin_nested():
            db.execute(text("DELETE FROM hr_employee_number_claims WHERE personnel_id=:id"), {"id": people[0]})


def test_migration_detects_existing_case_conflicts_without_rewriting_legacy(number_database):
    engine, migrations = number_database
    with Session(engine) as db, db.begin():
        for number in ("Case-Variant", "cASE-vARIANT"):
            employee, _ = account(db, "employee")
            insert_legacy(db, employee, number)
    with pytest.raises(DBAPIError, match="collide case-insensitively"):
        migrate(engine, migrations, ("027_hr_employee_numbers.sql",))
    with Session(engine) as db:
        assert db.scalar(text("SELECT to_regclass('hr_employee_number_claims')")) is None
        assert set(db.scalars(text("SELECT employee_number FROM employee_employment"))) == {"Case-Variant", "cASE-vARIANT"}


def test_failed_commencement_rolls_back_number_episode_and_placement(client, db_session, lifecycle, monkeypatch):
    headers, departments, titles, person, day = lifecycle
    endpoint = path(person)
    request = payload(day, departments[0], titles[0], token(person, headers, 1))
    save = employment.save

    def fail(db, *_args, **_kwargs):
        assert db.scalar(text("SELECT number_key FROM hr_employee_number_claims WHERE personnel_id=:id"),
                         {"id": person})
        raise RuntimeError("synthetic commencement audit failure")

    monkeypatch.setattr(employment, "save", fail)
    with pytest.raises(RuntimeError, match="synthetic commencement audit failure"), db_session.begin_nested():
        client.post(endpoint + "/commence", headers=headers, json=request)
    assert "employee_number" not in client.get(endpoint, headers=headers).json()
    for table in ("hr_employee_number_claims", "hr_employment_episodes", "hr_employment_events"):
        assert db_session.scalar(text(f"SELECT count(*) FROM {table} WHERE personnel_id=:id"), {"id": person}) == 0
    monkeypatch.setattr(employment, "save", save)
    assert client.post(endpoint + "/commence", headers=headers, json=request).status_code == 201
    assert client.get(endpoint, headers=headers).json()["employee_number"].startswith("EMP-")
