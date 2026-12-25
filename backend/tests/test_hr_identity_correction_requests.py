"""Exercise the self-view and official identity workflow on PostgreSQL."""

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.main import app
from app.modules.auth.router import get_db
from app.modules.hr import personnel
from tests.test_hr_employee_numbers import migrate
from tests.test_hr_official_identity import checked, create_identity, review
from tests.test_hr_onboarding import account, fixture, link, onboarding_database, submit, verified


SELF = "/employees/me/official-record"
QUEUE = "/hr/identity-corrections"


def linked_fixture(client, db):
    hr, admin, outsider, path, person = create_identity(client, db)
    official = checked(client.get(path + "/official-identity", headers=hr))
    official = review(client, path, hr, official)
    email = "official-subject@example.com"
    employee_id, employee = account(db, "employee", email=email)
    verification = verified(client, path + "/onboarding", hr, email, official["version"])
    handoff = checked(submit(client, path + "/onboarding", hr, verification, official["version"]), 201)["id"]
    checked(link(client, handoff, admin, employee_id))
    return hr, admin, outsider, employee, employee_id, path, person, handoff


def proposed(record, name="Updated Official Name"):
    return {"revision_id": record["revision_id"], "proposed": {"full_legal_name": name}}


def enqueue(client, employee, record, name="Updated Official Name"):
    return checked(client.post(SELF + "/corrections", headers=employee, json=proposed(record, name)), 201)


def test_subject_view_allowlist_and_legacy_absence(client, db_session):
    hr, _, _, employee, _, path, _, _ = linked_fixture(client, db_session)
    _, outsider = account(db_session, "employee")
    state = checked(client.get(SELF, headers=employee))
    record = state["record"]
    assert record["verification_status"] == "verified"
    assert record["employment_status"] == "pre_employment"
    assert record["employee_number"] is None
    assert record["personnel_reference"] == checked(client.get(path, headers=hr))["intake_reference"]
    assert set(record) == {"legal_identity","revision_id","verification_status","personnel_reference","employee_number",
        "as_of","employment_status","starts_on","ends_before","department_name","unit_name","job_title",
        "placement_effective_on"}
    assert checked(client.get(SELF + "?personnel_id=1", headers=outsider)) == {
        "record":None,"requests":[],"next_cursor":None,
    }
    checked(client.post(SELF+"/corrections", headers=outsider, json=proposed(record)), 404)
    checked(client.get(path + "/official-identity", headers=employee), 403)
    checked(client.put(path + "/official-identity", headers=employee, json={"version":1,"identity":proposed(record)["proposed"]}), 403)
    checked(client.get(SELF), 401)
    checked(client.get("/employees/me/profile", headers=outsider))


def test_requests_validate_and_hr_decisions_preserve_downstream_state(client, db_session):
    hr, admin, outsider, employee, employee_id, path, person, handoff = linked_fixture(client, db_session)
    from tests.test_hr_employment import path as employment_path, payload
    from app.modules.hr.scope import today
    job = db_session.scalar(text("INSERT INTO job_titles(title) VALUES ('Correction Fixture') RETURNING id"))
    department = db_session.scalar(text("SELECT department_id FROM hr_personnel WHERE id=:id"), {"id":person})
    employment = employment_path(person)
    date = today(db_session)
    version = checked(client.get(employment, headers=hr))["version"]
    checked(client.post(employment+"/commence", headers=hr, json=payload(date,department,job,version)), 201)
    checked(client.post(employment+"/reconcile", headers=hr,
                        json={"version":checked(client.get(employment, headers=hr))["version"]}), 201)
    before = checked(client.get(SELF, headers=employee))["record"]
    assert before["employee_number"].startswith("EMP-")
    assert before["department_name"] and before["starts_on"] == date.isoformat()
    payload_before = checked(client.get(employment, headers=hr))
    for invalid in ({"employee_number":"EMP-000111"}, {"full_legal_name":"  "}, {"starts_on":"2026-12-01"}):
        checked(client.post(SELF+"/corrections", headers=employee,
                            json={**proposed(before),"proposed":invalid}), 422)
    checked(client.post(SELF+"/corrections", headers=employee,
                        json={**proposed(before),"revision_id":before["revision_id"]+10}), 409)
    checked(client.post(SELF+"/corrections", headers=employee,
                        json={**proposed(before),"proposed":before["legal_identity"]}), 422)
    request = enqueue(client, employee, before)
    assert checked(client.get(SELF, headers=employee))["record"] == before
    checked(client.post(SELF+"/corrections", headers=employee, json=proposed(before)), 409)
    checked(client.get(QUEUE, headers=admin), 403)
    assert checked(client.get(QUEUE, headers=outsider))["records"] == []
    item, = checked(client.get(QUEUE, headers=hr))["records"]
    assert item["current"] == before["legal_identity"] and not item["stale"]
    decision_url = f"{QUEUE}/{request['id']}/decision"
    decision = {"decision":"approved","personnel_version":item["personnel_version"]}
    checked(client.post(decision_url, headers=outsider, json=decision), 404)
    checked(client.post(decision_url, headers=employee, json=decision), 403)
    checked(client.post(decision_url, headers=hr, json=decision))
    checked(client.post(decision_url, headers=hr, json=decision), 409)
    after = checked(client.get(SELF, headers=employee))
    assert after["record"]["legal_identity"]["full_legal_name"] == "Updated Official Name"
    assert after["record"]["verification_status"] == "unverified"
    assert after["requests"][0]["state"] == "approved" and after["requests"][0]["decided_at"]
    assert "decided_by" not in after["requests"][0]
    assert checked(client.get(employment, headers=hr)) == {
        **payload_before, "identity_verification_status": "unverified",
    }
    assert db_session.execute(text("""
        SELECT e.full_name,h.state,e.is_active FROM hr_account_handoffs h
        JOIN hr_personnel p ON p.id=h.personnel_id JOIN employees e ON e.id=p.employee_id
        WHERE h.id=:handoff AND e.id=:employee
    """), dict(handoff=handoff,employee=employee_id)).one() == ("Fictional Intake","linked",True)
    assert len(checked(client.get(path+"/official-identity",headers=hr))["revisions"]) == 2
    assert checked(client.get(QUEUE,headers=hr))["records"] == []
    assert checked(client.get(QUEUE+"?pending_only=false",headers=hr))["records"][0]["state"] == "approved"


def test_stale_request_rejection_and_approval_rollback(client, db_session, monkeypatch):
    hr, _, _, employee, _, path, person, _ = linked_fixture(client, db_session)
    record = checked(client.get(SELF,headers=employee))["record"]
    first = enqueue(client,employee,record)
    page = checked(client.get(path+"/official-identity",headers=hr))
    checked(client.put(path+"/official-identity",headers=hr,json={"version":page["version"],
        "identity":{"full_legal_name":"Authorized direct correction"}}))
    queue, = checked(client.get(QUEUE,headers=hr))["records"]
    assert queue["stale"] and checked(client.get(SELF,headers=employee))["requests"][0]["stale"]
    decision_url = f"{QUEUE}/{first['id']}/decision"
    checked(client.post(decision_url,headers=hr,json={"personnel_version":queue["personnel_version"],"decision":"approved"}),409)
    checked(client.post(decision_url,headers=hr,json={"personnel_version":queue["personnel_version"],"decision":"rejected"}))
    before = checked(client.get(SELF,headers=employee))
    assert before["requests"][0]["state"] == "rejected"
    new = enqueue(client,employee,before["record"],"Retry after correction")
    queue, = checked(client.get(QUEUE,headers=hr))["records"]

    def fail(*args, **kwargs):
        raise RuntimeError("synthetic audit failure")

    monkeypatch.setattr(personnel,"audit",fail)
    with pytest.raises(RuntimeError,match="synthetic audit failure"), db_session.begin_nested():
        client.post(f"{QUEUE}/{new['id']}/decision",headers=hr,
                    json={"personnel_version":queue["personnel_version"],"decision":"approved"})
    after = checked(client.get(SELF,headers=employee))
    assert after["requests"][0]["state"] == "pending" and after["record"] == before["record"]
    with pytest.raises(DBAPIError), db_session.begin_nested():
        db_session.execute(text("DELETE FROM hr_identity_correction_requests WHERE personnel_id=:id"),{"id":person})


def test_reviewer_cannot_decide_own_request(client,db_session):
    _, _, _, employee, employee_id, _, person, _ = linked_fixture(client, db_session)
    record = checked(client.get(SELF,headers=employee))["record"]
    item = enqueue(client,employee,record)
    db_session.execute(text("UPDATE employees SET role='hr' WHERE id=:id"),{"id":employee_id})
    db_session.execute(text("""
        INSERT INTO hr_scope_grants SELECT :actor,department_id FROM hr_personnel WHERE id=:id
    """),dict(actor=employee_id,id=person))
    pending, = checked(client.get(QUEUE,headers=employee))["records"]
    for decision in ("approved","rejected"):
        checked(client.post(f"{QUEUE}/{item['id']}/decision",headers=employee,
                            json={"personnel_version":pending["personnel_version"],"decision":decision}),403)


def test_upgrade_and_concurrent_request_and_decision(onboarding_database,monkeypatch):
    engine, source = onboarding_database
    migrate(engine,source.parent,(source.name,"019_hr_employment_lifecycle.sql","026_hr_official_identity.sql",
                                  "027_hr_employee_numbers.sql"))
    with Session(engine) as db, db.begin():
        hr, _, _, person = fixture(db)
        employee_id, employee = account(db,"employee")
        reviewer_id, reviewer = account(db,"hr")
        db.execute(text("UPDATE hr_personnel SET employee_id=:employee,prospect_name=NULL WHERE id=:id"),
                   dict(employee=employee_id,id=person))
        db.execute(text("INSERT INTO hr_scope_grants SELECT :actor,department_id FROM hr_personnel WHERE id=:id"),
                   dict(actor=reviewer_id,id=person))

    def sessions():
        with Session(engine) as db:
            yield db

    monkeypatch.setitem(app.dependency_overrides,get_db,sessions)
    with TestClient(app) as client:
        path = f"/hr/personnel/{person}"
        baseline = checked(client.get(path,headers=hr))
        checked(client.get(SELF,headers=employee),503)
        migrate(engine,source.parent,("028_hr_identity_corrections.sql",))
        assert checked(client.get(path,headers=hr)) == baseline
        record = checked(client.get(SELF,headers=employee))["record"]
        assert record["legal_identity"] is None
        barrier = Barrier(2)

        def request(name):
            barrier.wait(timeout=10)
            return client.post(SELF+"/corrections",headers=employee,json=proposed(record,name)).status_code

        with ThreadPoolExecutor(max_workers=2) as pool:
            assert sorted(pool.map(request,["Synthetic A","Synthetic B"])) == [201,409]
        item, = checked(client.get(QUEUE,headers=hr))["records"]

        def decide(headers):
            barrier.wait(timeout=10)
            return client.post(f"{QUEUE}/{item['id']}/decision",headers=headers,
                               json={"personnel_version":item["personnel_version"],"decision":"approved"}).status_code

        with ThreadPoolExecutor(max_workers=2) as pool:
            assert sorted(pool.map(decide,[hr,reviewer])) == [200,409]
        result = checked(client.get(SELF,headers=employee))
        assert len(result["requests"]) == 1 and result["requests"][0]["state"] == "approved"
        assert result["record"]["legal_identity"]["full_legal_name"] in {"Synthetic A","Synthetic B"}
