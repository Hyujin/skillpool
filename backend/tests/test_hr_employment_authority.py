"""Exercise the authority cutover with real API requests and separate transactions."""

from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.main import app
from app.modules.auth.router import get_db
from app.modules.hr import scope as hr_scope
from app.modules.employment_authority import EmploymentAuthority
from app.modules.hr.scope import today
from app.modules.manager.invitations import search_employees
from tests.test_hr_employment import path, payload, seed_verified_identity
from tests.test_hr_onboarding import account, onboarding_database


def test_concurrent_employment_reconciliation(onboarding_database, monkeypatch):
    engine, migration = onboarding_database
    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as db:
        for name in ("018_hr_onboarding.sql", "019_hr_employment_lifecycle.sql", "021_hr_employment_authority.sql",
                     "026_hr_official_identity.sql", "027_hr_employee_numbers.sql"):
            db.exec_driver_sql(migration.with_name(name).read_text(encoding="utf-8"),
                               execution_options={"no_parameters": True})

    def sessions():
        with Session(engine) as db:
            yield db

    monkeypatch.setitem(app.dependency_overrides, get_db, sessions)
    with Session(engine) as db, db.begin():
        hr, headers = account(db, "hr")
        _, outsider = account(db, "hr")
        employee, employee_headers = account(db, "employee")
        db.execute(text("UPDATE employees SET full_name='Cutover Fixture Employee' WHERE id=:id"), {"id": employee})
        db.execute(text("""
            INSERT INTO employee_employment(employee_id,hire_date,employment_status)
            VALUES (:id,:hire,'SUSPENDED')
        """), {"id": employee, "hire": today(db) - timedelta(days=30)})
        department = db.scalar(text("INSERT INTO departments(name) VALUES ('Reconciliation') RETURNING id"))
        title = db.scalar(text("INSERT INTO job_titles(title) VALUES ('Engineer') RETURNING id"))
        db.execute(text("INSERT INTO hr_scope_grants VALUES (:actor,:department)"),
                   {"actor": hr, "department": department})
        pid = db.scalar(text("""
            INSERT INTO hr_personnel(department_id,intake_reference,employee_id)
            VALUES (:department,'LEGACY-AUTH',:employee) RETURNING id
        """), {"department": department, "employee": employee})
        seed_verified_identity(db, pid, hr)
        day = today(db)

    url = path(pid)
    with TestClient(app) as client:
        with Session(engine) as db:
            assert search_employees(db, "Cutover Fixture Employee") == []
        legacy = client.get(url, headers=headers).json()
        assert legacy["employment_authority"] == "legacy" and not legacy["can_reconcile"]
        assert client.post(url + "/reconcile", headers=headers, json={"version": legacy["version"]}).status_code == 409
        assert client.post(url + "/reconcile", headers=employee_headers, json={"version": legacy["version"]}).status_code == 403
        assert client.post(url + "/reconcile", headers=outsider, json={"version": legacy["version"]}).status_code == 404
        result = client.post(url + "/commence", headers=headers,
                             json=payload(day - timedelta(days=1), department, title, legacy["version"]))
        assert result.status_code == 201, result.text
        row = client.get(url, headers=headers).json()
        assert row["employment_authority"] == "legacy" and row["can_reconcile"]
        request = {"version": row["version"]}
        barrier = Barrier(2)

        def confirm():
            barrier.wait(timeout=10)
            return client.post(url + "/reconcile", headers=headers, json=request)

        with ThreadPoolExecutor(2) as pool:
            first = pool.submit(confirm)
            second = pool.submit(confirm)
            assert sorted([first.result().status_code, second.result().status_code]) == [201, 409]
        current = client.get(url, headers=headers).json()
        assert current["employment_authority"] == "hr" and not current["can_reconcile"]
        with Session(engine) as db:
            assert [row.employee_id for row in search_employees(db, "Cutover Fixture Employee")] == [employee]
        assert client.post(url + "/reconcile", headers=headers, json={"version": current["version"]}).status_code == 409
        end = day + timedelta(days=1)
        result = client.post(f"{url}/{current['episode']['id']}/separate", headers=headers, json={
            "version": current["version"], "effective_on": end.isoformat(),
            "category": "resignation", "justification": "Fictional separation.",
        })
        assert result.status_code == 201, result.text
        monkeypatch.setattr(hr_scope, "today", lambda _: end)
        separated = client.get(url, headers=headers).json()
        assert separated["status"] == "separated" and separated["employment_authority"] == "hr"
        rehired = client.post(url + "/rehire", headers=headers,
                              json=payload(end + timedelta(days=1), department, title, separated["version"]))
        assert rehired.status_code == 201, rehired.text
        assert client.get(url, headers=headers).json()["employment_authority"] == "hr"

    with Session(engine) as db:
        authority = EmploymentAuthority(db, employee)
        assert authority.reconciled and authority.covers(day, day)
        assert not authority.covers(day, end)
        assert not authority.covers(end, end)
        assert authority.covers(end + timedelta(days=1), end + timedelta(days=1))
        history = db.execute(text("""
            SELECT actor_id,employment_version,confirmed_at FROM hr_employment_reconciliations
            WHERE personnel_id=:personnel
        """), {"personnel": pid}).one()
        assert history.actor_id == hr and history.employment_version == 2 and history.confirmed_at is not None
        with pytest.raises(DBAPIError), db.begin_nested():
            db.execute(text("DELETE FROM hr_employment_reconciliations"))
