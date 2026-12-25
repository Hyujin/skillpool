"""Strict Phase 2B.5 integration tests on a disposable migration 032 database."""

from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from pathlib import Path
from threading import Barrier

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from tests.test_employment_access import access_db, workforce, login, prepare_rehire, reactivation_terms
from tests.test_hr_reporting import reporting_upgrade_database, snapshot
from tests.test_hr_employee_numbers import migrate
from tests.test_hr_employment import path


@pytest.fixture
def transition(access_db):
    engine, api, hr, people, day, admin, _ = access_db
    employee, person, episode, headers = people[3]
    with Session(engine) as db, db.begin():
        reviewer, review = workforce(db, "hr", day)
        _, outsider = workforce(db, "hr", day)
        db.execute(text("""
            INSERT INTO hr_scope_grants SELECT :reviewer,department_id FROM hr_scope_grants WHERE actor_id=:actor
        """), {"reviewer": reviewer, "actor": people[5][0]})
        original = snapshot(db, ["hr_employment_episodes", "hr_employee_number_claims", "employees",
                                 "hr_episode_access_authorizations", "hr_employment_placements"])
    migrate(engine, Path(__file__).resolve().parents[1] / "migrations", ("032_hr_classification_transitions.sql",))
    with Session(engine) as db:
        assert snapshot(db, original.keys()) == original
    base = path(person)
    url = f"{base}/{episode}/classification-requests"

    def summary(actor):
        response = api.get(base, headers=actor)
        assert response.status_code == 200, response.text
        return response.json()

    def propose(target, effective, actor=hr):
        return api.post(url, headers=actor, json={"classification": target, "effective_on": effective.isoformat(),
                        "reason": "Confirmed signed classification change", "version": summary(hr)["version"]})

    def decide(actor, approved=True):
        state = summary(actor)
        current_url = f"{base}/{state['episode']['id']}/classification-requests"
        return api.post(f"{current_url}/{state['pending_classification']['id']}/decision", headers=actor,
                        json={"approved": approved, "version": state["version"]})

    return summary, propose, decide, review, outsider, original


def test_classification_periods_and_independent_review(access_db, transition):
    engine, api, hr, people, day, admin, _ = access_db
    summary, propose, decide, review, outsider, original = transition
    employee, person, episode, headers = people[3]
    signed = login(api, engine, employee).json()["access_token"]
    session = {"Authorization": "Bearer " + signed}
    for actor in (headers, admin[1], outsider):
        assert propose("INTERN", day, actor).status_code in (403, 404)
    assert propose("REGULAR", day).status_code == 409
    assert propose("UNKNOWN", day).status_code == 422
    assert propose("INTERN", day - timedelta(days=1)).status_code == 422
    assert propose("CONTRACTUAL", day).status_code == 201
    queue = "/hr/classification-requests"
    assert api.get(queue, headers=admin[1]).status_code == 403
    assert api.get(queue, headers=outsider).json()["records"] == []
    assert api.get(queue + "?view=review", headers=hr).json()["records"] == []
    own, = api.get(queue + "?view=mine", headers=hr).json()["records"]
    assert own["mine"] and "reason" not in own
    request, = api.get(queue + "?view=review", headers=review).json()["records"]
    assert request["personnel_id"] == person and not request["mine"]
    assert propose("INTERN", day).status_code == 409
    assert decide(hr).status_code == 403
    assert decide(review, False).status_code == 201
    assert api.get(queue + "?status=rejected", headers=hr).json()["records"][0]["id"] == own["id"]
    assert summary(hr)["episode"]["classification"] == "REGULAR"
    assert propose("PROBATIONARY", day).status_code == 201
    assert decide(review).status_code == 201
    assert propose("REGULAR", day).status_code == 422
    tomorrow = day + timedelta(days=1)
    assert propose("REGULAR", tomorrow).status_code == 201
    assert decide(review).status_code == 201
    current = summary(hr)
    assert current["episode"]["classification"] == "PROBATIONARY"
    record = api.get("/employees/me/official-record", headers=session).json()["record"]
    periods = record["classification_periods"]
    assert [p["classification"] for p in periods] == ["REGULAR", "PROBATIONARY", "REGULAR"]
    page = api.get(path(person) + "/history?kind=episodes&timeline=true", headers=hr)
    assert page.status_code == 200
    assert [p["classification"] for p in page.json()["records"][0]["classification_periods"]] == [
        "REGULAR", "PROBATIONARY", "REGULAR",
    ]
    assert periods[0]["ends_before"] == periods[1]["starts_on"] == day.isoformat()
    assert periods[1]["ends_before"] == periods[2]["starts_on"] == tomorrow.isoformat()
    assert "reason" not in periods[1]
    with Session(engine) as db:
        assert snapshot(db, original.keys()) == original
        with pytest.raises(DBAPIError), db.begin_nested():
            db.execute(text("DELETE FROM hr_classification_decisions"))
    separation = {"version": current["version"], "effective_on": tomorrow.isoformat(),
                  "category": "resignation", "justification": "Signed notice"}
    assert api.post(f"{path(person)}/{episode}/separate", headers=hr, json=separation).status_code == 409
    separation["effective_on"] = (tomorrow + timedelta(days=1)).isoformat()
    assert api.post(f"{path(person)}/{episode}/separate", headers=hr, json=separation).status_code == 201
    assert propose("INTERN", tomorrow + timedelta(days=2)).status_code == 422


def test_rehire_keeps_classification_and_account_authority_separate(access_db, transition):
    engine, api, hr, people, day, admin, _ = access_db
    summary, _, decide, review, _, _ = transition
    employee, person, _, _ = people[3]
    episode, number = prepare_rehire(engine, api, hr, people[3], day)
    url = f"{path(person)}/{episode}/classification-requests"
    proposed = api.post(url, headers=hr, json={"version": summary(hr)["version"],
        "classification": "INTERN", "effective_on": day.isoformat(), "reason": "New signed terms"})
    assert proposed.status_code == 201
    state = summary(review)
    stale_url = f"{path(person)}/{people[3][2]}/classification-requests/{state['pending_classification']['id']}/decision"
    assert api.post(stale_url, headers=review, json={"version": state["version"], "approved": True}).status_code == 409
    assert decide(review).status_code == 201
    assert login(api, engine, employee).json()["detail"]["code"] == "REACTIVATION_REQUIRED"
    terms = reactivation_terms(api, admin, employee)
    assert api.post(f"/administration/accounts/{employee}/reactivation", headers=admin[1], json=terms).status_code == 201
    jwt = login(api, engine, employee).json()["access_token"]
    record = api.get("/employees/me/official-record", headers={"Authorization": "Bearer " + jwt}).json()["record"]
    assert record["employee_number"].upper() == number.upper()
    periods = record["classification_periods"]
    assert [p["classification"] for p in periods] == ["REGULAR", "REGULAR", "INTERN"]
    assert periods[0]["ends_before"] < periods[1]["starts_on"]


def test_concurrent_classification_decisions_and_stale_requests(access_db, transition):
    engine, api, hr, people, day, _, _ = access_db
    summary, propose, _, review, _, _ = transition
    _, person, episode, _ = people[3]
    assert propose("PROJECT_BASED", day).status_code == 201
    state = summary(review)
    request_id = state["pending_classification"]["id"]
    base = f"{path(person)}/{episode}"
    action = f"{base}/classification-requests/{request_id}/decision"
    barrier = Barrier(2)

    def decide(_):
        barrier.wait(timeout=10)
        return api.post(action, headers=review, json={"version": state["version"], "approved": True}).status_code

    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(decide, range(2))) == [201, 409]
    assert propose("INTERN", day + timedelta(days=3)).status_code == 201
    state = summary(review)
    pending = state["pending_classification"]["id"]
    assert api.post(base + "/separate", headers=hr, json={
        "version": summary(hr)["version"], "effective_on": (day + timedelta(days=2)).isoformat(),
        "category": "retirement", "justification": "Verified retirement"}).status_code == 201
    assert api.post(f"{base}/classification-requests/{pending}/decision", headers=review,
                    json={"version": summary(review)["version"], "approved": True}).status_code == 409
    with Session(engine) as db:
        assert db.scalar(text("SELECT count(*) FROM hr_classification_decisions")) == 1
