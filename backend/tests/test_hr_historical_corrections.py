"""Verify confirmed placement, immutable audit, and episode chronology through FastAPI."""

from datetime import timedelta

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.modules.hr.scope import today
from tests.test_hr_employment import path, payload, seed_verified_identity
from tests.test_hr_foundation import actor
from tests.test_hr_onboarding import account


def test_commencement_placement_and_category_corrections(client, db_session):
    hr, headers = actor(db_session, "hr")
    source_only, source_headers = account(db_session, "hr")
    destination_only, destination_headers = account(db_session, "hr")
    day = today(db_session)
    source, destination = db_session.execute(text("""
        INSERT INTO departments(name) VALUES ('Original department'),('Corrected department') RETURNING id
    """)).scalars().all()
    db_session.execute(text("INSERT INTO hr_scope_grants VALUES (:hr,:s),(:hr,:d),(:other,:s),(:destination_only,:d)"),
                       dict(hr=hr, other=source_only, destination_only=destination_only, s=source, d=destination))
    title = db_session.scalar(text("INSERT INTO job_titles(title) VALUES ('Historical title') RETURNING id"))
    unit = db_session.scalar(text("""
        INSERT INTO hr_org_units(department_id,name) VALUES (:department,'Corrected unit') RETURNING id
    """), {"department": destination})
    record = db_session.scalar(text("""
        INSERT INTO hr_personnel(department_id,intake_reference,prospect_name)
        VALUES (:department,'HISTORICAL-TEST','Fictional record') RETURNING id
    """), {"department": source})
    seed_verified_identity(db_session, record, hr)
    url = path(record)
    initial = client.get(url, headers=headers).json()
    result = client.post(url + "/commence", headers=headers,
                         json=payload(day - timedelta(days=2), source, title, initial["version"]))
    assert result.status_code == 201, result.text
    episode = result.json()["episode_id"]
    version = result.json()["version"]
    effective = (day - timedelta(days=3)).isoformat()
    proposed = {"version": version, "effective_on": effective, "placement_effective_on": effective,
                "placement_confirmed": True, "department_id": destination, "unit_id": unit,
                "job_title_id": title, "reason": "Corrected fictional verified source."}
    route = f"{url}/{episode}/commencement-correction"
    other_version = client.get(url, headers=source_headers).json()["version"]
    assert client.post(route, headers=source_headers, json={**proposed, "version": other_version}).status_code == 404
    assert client.post(route, headers=headers, json={**proposed, "placement_confirmed": False}).status_code == 422
    assert client.post(route, headers=headers, json={**proposed, "placement_effective_on": day.isoformat()}).status_code == 422
    changed = client.post(route, headers=headers, json=proposed)
    assert changed.status_code == 201, changed.text
    assert client.post(route, headers=headers, json=proposed).status_code == 409
    current = client.get(url, headers=headers).json()
    assert current["episode"]["starts_on"] == current["placement"]["effective_on"] == effective
    assert current["placement"]["department_id"] == destination
    assert client.get(url, headers=source_headers).status_code == 404
    assert client.get(f"/hr/personnel/{record}", headers=destination_headers).json()["employment_episodes"] == []
    assert client.get(url + "/history?kind=historical_corrections", headers=destination_headers).json()["records"] == []
    placement_id = current["placement"]["id"]
    change_placement = f"{url}/{episode}/placements/{placement_id}/correction"
    changed = client.post(change_placement, headers=headers, json={
        "version": current["version"], "effective_on": effective, "department_id": destination,
        "unit_id": None, "job_title_id": title, "reason": "Unit did not apply.",
    })
    assert changed.status_code == 201, changed.text
    separated = client.post(f"{url}/{episode}/separate", headers=headers, json={
        "version": changed.json()["version"], "effective_on": day.isoformat(),
        "category": "resignation", "justification": "Fictional reason.",
    })
    assert separated.status_code == 201, separated.text
    changed = client.post(f"{url}/{episode}/separation-category-correction", headers=headers, json={
        "version": separated.json()["version"], "category": "retirement", "reason": "Correct category.",
    })
    assert changed.status_code == 201, changed.text
    h = client.get(url + "/history?kind=historical_corrections", headers=headers).json()["records"]
    assert [row["kind"] for row in h] == ["separation_category", "placement", "commencement"]
    assert h[0]["original"]["category"] == "resignation" and h[0]["corrected"]["category"] == "retirement"
    assert h[2]["original"]["placement"]["department_id"] == source
    assert h[2]["corrected"]["placement"]["department_id"] == destination
    assert db_session.scalar(text("SELECT separation_category FROM hr_employment_events WHERE operation='separated'")) == "resignation"
    queue = "/hr/reconciliation-exceptions"
    item, = client.get(queue, headers=headers).json()["records"]
    assert item["kind"] == "history_corrected" and not item["acknowledged"]
    assert client.get(queue, headers=destination_headers).json()["records"] == []
    assert client.get(queue).status_code == 401
    action = f"{queue}/{record}/history_corrected/acknowledge"
    form = {"version": item["version"], "reason": "Reviewed the original employment evidence."}
    assert client.post(action, headers=source_headers, json=form).status_code == 404
    result = client.post(action, headers=headers, json=form)
    assert result.status_code == 201, result.text
    assert client.post(action, headers=headers, json=form).status_code == 409
    item, = client.get(queue, headers=headers).json()["records"]
    assert item["acknowledged"]
    assert db_session.scalar(text("SELECT count(*) FROM hr_reconciliation_exception_reviews")) == 1
    for table in ("hr_historical_corrections", "hr_reconciliation_exception_reviews"):
        with pytest.raises(DBAPIError), db_session.begin_nested():
            db_session.execute(text(f"DELETE FROM {table}"))


def test_commencement_correction_confirms_missing_legacy_initial_placement(client, db_session):
    hr, headers = actor(db_session, "hr")
    department = db_session.scalar(text("INSERT INTO departments(name) VALUES ('Legacy office') RETURNING id"))
    db_session.execute(text("INSERT INTO hr_scope_grants VALUES (:hr,:department)"), {"hr": hr, "department": department})
    title = db_session.scalar(text("INSERT INTO job_titles(title) VALUES ('Legacy Engineer') RETURNING id"))
    record = db_session.scalar(text("""
        INSERT INTO hr_personnel(department_id,intake_reference,prospect_name)
        VALUES (:department,'LEGACY-NO-PLACEMENT','Fictional old record') RETURNING id
    """), {"department": department})
    db_session.execute(text("""
        INSERT INTO hr_employment_episodes(personnel_id,starts_on,ends_before)
        VALUES (:record,'2019-12-01','2020-01-01')
    """), {"record": record})
    episode = db_session.scalar(text("""
        INSERT INTO hr_employment_episodes(personnel_id,starts_on,ends_before)
        VALUES (:record,'2020-01-02','2020-02-01') RETURNING id
    """), {"record": record})
    url = path(record)
    summary = client.get(url, headers=headers).json()
    assert summary["placement"] is None
    body = {
        "version": summary["version"], "effective_on": "2020-01-01", "placement_effective_on": "2020-01-01",
        "placement_confirmed": True, "department_id": department, "job_title_id": title,
        "reason": "Initial department and date verified against original fictional record.",
    }
    action = f"{url}/{episode}/commencement-correction"
    denied = client.post(action, headers=headers, json={**body, "effective_on": "2019-12-31",
                                                       "placement_effective_on": "2019-12-31"})
    assert denied.status_code == 409, denied.text
    assert db_session.scalar(text("SELECT count(*) FROM hr_historical_corrections")) == 0
    result = client.post(action, headers=headers, json=body)
    assert result.status_code == 201, result.text
    saved = client.get(url, headers=headers).json()
    assert saved["episode"]["starts_on"] == saved["placement"]["effective_on"] == "2020-01-01"
    correction, = client.get(url + "/history?kind=historical_corrections", headers=headers).json()["records"]
    assert correction["original"]["placement"] is None
    assert correction["original"]["intake_department_id"] == department
