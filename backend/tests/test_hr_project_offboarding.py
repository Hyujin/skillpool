"""Exercise confidential separation and versioned project handover via FastAPI."""

from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier

from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session
import pytest

from app.main import app
from app.modules.auth.router import get_db
from app.modules.hr.scope import today
from tests.test_hr_foundation import actor
from tests.test_hr_employment import path, payload, seed_verified_identity
from tests.test_hr_onboarding import account, onboarding_database


def test_notice_creates_owned_tasks_and_handover_keeps_assignment(client, db_session):
    hr, hr_headers = actor(db_session, "hr")
    employee, _ = actor(db_session, "employee")
    manager, manager_headers = actor(db_session, "manager")
    other, other_headers = account(db_session, "manager")
    db = db_session
    day = today(db)
    end = day + timedelta(days=3)
    dep = db.scalar(text("INSERT INTO departments(name) VALUES ('Offboarding') RETURNING id"))
    title = db.scalar(text("INSERT INTO job_titles(title) VALUES ('Offboarding engineer') RETURNING id"))
    db.execute(text("INSERT INTO hr_scope_grants VALUES (:hr,:dep)"), {"hr": hr, "dep": dep})
    person = db.scalar(text("""
        INSERT INTO hr_personnel(department_id,intake_reference,employee_id)
        VALUES (:dep,'NOTICE-TEST',:employee) RETURNING id
    """), {"dep": dep, "employee": employee})
    seed_verified_identity(db, person, hr)
    projects = []
    for owner in (manager, other):
        project = db.scalar(text("""
            INSERT INTO projects(name,source,created_by,start_date,end_date,status)
            VALUES ('Offboarding project','manager',:owner,:day,:end,'ACTIVE') RETURNING id
        """), {"owner": owner, "day": day, "end": end + timedelta(days=1)})
        db.execute(text("""
            INSERT INTO employee_projects(project_id,employee_id,start_date,end_date,allocation_percent,assignment_status,role)
            VALUES (:project,:employee,:day,:end,20,'ACTIVE','Engineer')
        """), {"project": project, "employee": employee, "day": day, "end": end + timedelta(days=1)})
        projects.append(project)
    url = path(person)
    version = client.get(url, headers=hr_headers).json()["version"]
    result = client.post(url + "/commence", headers=hr_headers,
                         json=payload(day - timedelta(days=1), dep, title, version))
    assert result.status_code == 201, result.text
    employed = result.json()
    notice = {
        "version": employed["version"], "effective_on": end.isoformat(),
        "received_on": day.isoformat(), "justification": "Private fictional reason.",
    }
    notice_url = f"{url}/{employed['episode_id']}/resignation-notice"
    assert client.post(notice_url, headers=hr_headers, json=notice).status_code == 201
    assert client.post(notice_url, headers=hr_headers, json=notice).status_code == 409
    assert client.get(url, headers=hr_headers).json()["notice_received_on"] == day.isoformat()
    project_url = f"/manager/projects/{projects[0]}/offboarding"
    assert client.get(project_url, headers=other_headers).status_code == 404
    response = client.get(project_url, headers=manager_headers)
    task, = response.json()["records"]
    assert task["ends_before"] == end.isoformat() and task["status"] == "pending"
    assert "Private fictional reason" not in response.text and "resignation" not in response.text
    task_url = f"{project_url}/{task['id']}"
    assert client.patch(task_url, headers=other_headers, json={"status": "complete", "version": 0}).status_code == 404
    first = client.patch(task_url, headers=manager_headers, json={"status": "in_progress", "version": 0})
    assert first.status_code == 200, first.text
    assert client.patch(task_url, headers=manager_headers, json={"status": "complete", "version": 0}).status_code == 409
    assert client.patch(task_url, headers=manager_headers,
                        json={"status": "complete", "version": first.json()["version"]}).status_code == 200
    assert client.get(project_url, headers=manager_headers).json()["records"][0]["status"] == "complete"
    assert db.scalar(text("SELECT count(*) FROM hr_project_offboarding_tasks")) == 2
    assert db.scalar(text("SELECT count(*) FROM hr_project_offboarding_events")) == 2
    assert db.scalar(text("SELECT count(*) FROM employee_projects WHERE employee_id=:id AND assignment_status='ACTIVE'"),
                     {"id": employee}) == 2
    correction_url = f"{url}/{employed['episode_id']}/separation-date-correction"
    version = client.get(url, headers=hr_headers).json()["version"]
    amended = (end + timedelta(days=1)).isoformat()
    correction = {"version": version, "effective_on": amended, "reason": "Corrected fictional notice record."}
    assert client.post(correction_url, headers=manager_headers, json=correction).status_code == 403
    assert client.post(correction_url, headers=hr_headers, json={**correction, "reason": ""}).status_code == 422
    assert client.post(correction_url, headers=hr_headers, json=correction).status_code == 201
    assert client.post(correction_url, headers=hr_headers, json=correction).status_code == 409
    item, = client.get(url + "/history?kind=corrections", headers=hr_headers).json()["records"]
    assert item["previous_ends_before"] == end.isoformat() and item["corrected_ends_before"] == amended
    assert item["actor_id"] == hr and item["reason"] == correction["reason"]
    response = client.get(project_url, headers=manager_headers)
    task, = response.json()["records"]
    assert task["date_corrected"] and task["ends_before"] == amended and task["status"] == "complete"
    assert correction["reason"] not in response.text
    assignments = client.get(f"/manager/projects/{projects[0]}/assignments", headers=manager_headers).json()
    assert assignments[0]["employment_review_required"] is True
    assert db.scalar(text("SELECT effective_on FROM hr_employment_events WHERE operation='separated'")) == end
    with pytest.raises(DBAPIError), db.begin_nested():
        db.execute(text("DELETE FROM hr_employment_date_corrections"))
    with pytest.raises(DBAPIError), db.begin_nested():
        db.execute(text("UPDATE hr_employment_episodes SET ends_before=ends_before+1 WHERE id=:id"),
                   {"id": employed["episode_id"]})


def test_concurrent_date_correction_and_upgrade_preserve_history(onboarding_database, monkeypatch):
    engine, migration = onboarding_database

    def apply(*names):
        with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as db:
            for name in names:
                db.exec_driver_sql(migration.with_name(name).read_text(encoding="utf-8"),
                                   execution_options={"no_parameters": True})

    apply("019_hr_employment_lifecycle.sql", "021_hr_employment_authority.sql")
    with Session(engine) as db, db.begin():
        hr, headers = account(db, "hr")
        dep = db.scalar(text("INSERT INTO departments(name) VALUES ('Correction test') RETURNING id"))
        db.execute(text("INSERT INTO hr_scope_grants VALUES (:hr,:dep)"), {"hr": hr, "dep": dep})
        person = db.scalar(text("""
            INSERT INTO hr_personnel(department_id,intake_reference,prospect_name)
            VALUES (:dep,'LEGACY-CORRECTION','Historical test employee') RETURNING id
        """), {"dep": dep})
        episode = db.scalar(text("""
            INSERT INTO hr_employment_episodes(personnel_id,starts_on,ends_before)
            VALUES (:person,'2020-01-01','2020-07-01') RETURNING id
        """), {"person": person})
        db.execute(text("""
            INSERT INTO hr_employment_episodes(personnel_id,starts_on,ends_before)
            VALUES (:person,'2021-01-01','2021-07-01')
        """), {"person": person})

    fingerprint = """
        SELECT jsonb_agg(to_jsonb(e) ORDER BY e.id) FROM hr_employment_episodes e
    """
    with engine.connect() as db:
        before = db.scalar(text(fingerprint))
    apply("022_hr_project_offboarding.sql", "023_hr_employment_corrections.sql",
          "024_hr_historical_corrections.sql", "025_hr_reconciliation_exception_reviews.sql")
    with engine.connect() as db:
        assert db.scalar(text(fingerprint)) == before

    def sessions():
        with Session(engine) as db:
            yield db

    monkeypatch.setitem(app.dependency_overrides, get_db, sessions)
    url = path(person)
    with TestClient(app) as client:
        version = client.get(url, headers=headers).json()["version"]
        target = f"{url}/{episode}/separation-date-correction"
        wrong = {"version": version, "effective_on": "2021-02-01", "reason": "Overlapping test."}
        assert client.post(target, headers=headers, json=wrong).status_code == 409
        barrier = Barrier(2)

        def correct(date):
            barrier.wait(timeout=10)
            return client.post(target, headers=headers,
                               json={"version": version, "effective_on": date, "reason": "Fictional correction."})

        with ThreadPoolExecutor(2) as pool:
            results = list(pool.map(correct, ("2020-07-02", "2020-07-03")))
        assert sorted(response.status_code for response in results) == [201, 409]
    with engine.connect() as db:
        saved = db.scalar(text("SELECT corrected_ends_before FROM hr_employment_date_corrections"))
        assert saved is not None
        after = db.scalar(text(fingerprint))
        assert after[0]["ends_before"] == saved.isoformat()
        assert after[1] == before[1]
        assert db.scalar(text("SELECT count(*) FROM hr_employment_date_corrections")) == 1
