"""Exercise the migration upgrade and concurrent intake reference allocation."""

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.main import app
from app.modules.auth.router import get_db
from tests.test_hr_onboarding import account, onboarding_database


def test_upgrade_skips_legacy_collisions_and_concurrent_intakes_are_unique(onboarding_database, monkeypatch):
    engine, migration_018 = onboarding_database
    migration = migration_018.with_name("020_hr_intake_reference.sql")

    def sessions():
        with Session(engine) as db:
            yield db

    monkeypatch.setitem(app.dependency_overrides, get_db, sessions)
    with Session(engine) as db, db.begin():
        first, first_headers = account(db, "hr")
        second, second_headers = account(db, "hr")
        a, b = db.execute(text("""
            INSERT INTO departments(name) VALUES ('Intake first'),('Intake second') RETURNING id
        """)).scalars().all()
        db.execute(text("INSERT INTO hr_scope_grants VALUES (:first,:a),(:second,:b)"),
                   dict(first=first, second=second, a=a, b=b))
        year = db.scalar(text("SELECT to_char(clock_timestamp() AT TIME ZONE 'Asia/Manila','YYYY')"))
        existing = f"HR-{year}-000001"
        legacy = db.execute(text("""
            INSERT INTO hr_personnel(department_id,intake_reference,prospect_name)
            VALUES (:a,:reference,'Legacy Alpha'),(:b,:reference,'Legacy Beta')
            RETURNING id
        """), dict(a=a, b=b, reference=existing)).scalars().all()
        account_count = db.scalar(text("SELECT count(*) FROM employees"))

    path = "/hr/personnel"
    with TestClient(app) as api:
        assert api.post(path, headers=first_headers,
                        json={"department_id": a, "prospect_name": "Before migration"}).status_code == 503
        with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as connection:
            connection.exec_driver_sql(migration.read_text(encoding="utf-8"),
                                       execution_options={"no_parameters": True})
        barrier = Barrier(2)

        def create(pair):
            department, headers = pair
            barrier.wait(timeout=10)
            return api.post(path, headers=headers, json={"department_id": department, "prospect_name": "Fictional Intake"})

        with ThreadPoolExecutor(2) as pool:
            responses = list(pool.map(create, [(a, first_headers), (b, second_headers)]))
        assert [response.status_code for response in responses] == [201, 201]
        records = [response.json() for response in responses]
        assert {row["intake_reference"] for row in records} == {f"HR-{year}-000002", f"HR-{year}-000003"}
        assert all(not row["has_account"] for row in records)
        for row, headers in zip(records, [first_headers, second_headers], strict=True):
            assert api.get(f"{path}/{row['id']}", headers=headers).json()["intake_reference"] == row["intake_reference"]
            found = api.get(path, headers=headers, params={"q": row["intake_reference"]}).json()["records"]
            assert [entry["id"] for entry in found] == [row["id"]]
        assert api.post(path, headers=first_headers,
                        json={"department_id": b, "prospect_name": "Forbidden"}).status_code == 404
        assert api.get(f"{path}/{records[1]['id']}", headers=first_headers).status_code == 404
        def probe(reference):
            return api.post(path, headers=first_headers, json={"department_id": a, "prospect_name": "Probe",
                            "intake_reference": reference})
        collision = probe(records[1]["intake_reference"])
        unused = probe(f"HR-{year}-999999")
        assert collision.status_code == unused.status_code == 422
        assert collision.json() == unused.json()
        manual = api.post(path, headers=first_headers, json={"department_id": a, "prospect_name": "Legacy client",
                          "intake_reference": "EXPLICIT-LEGACY"})
        assert manual.status_code == 201 and manual.json()["intake_reference"] == "EXPLICIT-LEGACY"
        with Session(engine) as db, db.begin():
            db.execute(text("""
                INSERT INTO hr_personnel(department_id,intake_reference,prospect_name)
                VALUES (:department,:reference,'Explicit database import')
            """), {"department": b, "reference": f"HR-{year}-000004"})
        with pytest.raises(IntegrityError), Session(engine) as db, db.begin():
            db.execute(text("""
                INSERT INTO hr_personnel(department_id,intake_reference,prospect_name)
                VALUES (:department,:reference,'Conflicting database import')
            """), {"department": a, "reference": records[1]["intake_reference"]})
        next_record = api.post(path, headers=first_headers, json={"department_id": a, "prospect_name": "Another intake"})
        assert next_record.status_code == 201 and next_record.json()["intake_reference"] == f"HR-{year}-000005"

    with Session(engine) as db:
        for pid in legacy:
            assert db.scalar(text("SELECT intake_reference FROM hr_personnel WHERE id=:id"), {"id": pid}) == existing
        assert db.scalar(text("SELECT count(*) FROM employees")) == account_count
        with pytest.raises(IntegrityError), db.begin_nested():
            db.execute(text("UPDATE hr_personnel SET intake_reference='CHANGED' WHERE id=:id"), {"id": records[0]["id"]})
