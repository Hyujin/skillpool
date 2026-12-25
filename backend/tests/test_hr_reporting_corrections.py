"""Independent, disposable 033 integration and security regressions."""

from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from pathlib import Path
from threading import Barrier

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.modules.employment_authority import EmploymentAuthority
from app.modules.performance.eligibility import employment_record, individual_authority
from tests.test_employment_access import access_db, workforce
from tests.test_hr_employee_numbers import migrate
from tests.test_hr_reporting import reporting_upgrade_database, snapshot, assign, endpoint
from tests.test_hr_employment import seed_verified_identity, path, payload

URL = "/reporting-corrections"
MIGRATIONS = Path(__file__).resolve().parents[1] / "migrations"


def advance_reporting_clock(db):
    # Only this disposable fixture advances past assignments created by the real prospective API.
    db.execute(text("""
        CREATE OR REPLACE FUNCTION hr_reporting_business_day() RETURNS date LANGUAGE sql STABLE AS $$
            SELECT (transaction_timestamp() AT TIME ZONE 'Asia/Manila')::date + 4
        $$
    """))


def inbox(api, actor, record=None):
    result = api.get(URL, headers=actor, params={"record_id": record} if record else {})
    assert result.status_code == 200, result.text
    return result.json()


@pytest.fixture
def correction(access_db):
    engine, api, hr, people, day, admin, _ = access_db
    a, b, c, subject, hidden, officer = people
    assign(api, hr, subject, a, day)
    assign(api, hr, a, b, day)
    with Session(engine) as db, db.begin():
        reviewer, second = workforce(db, "hr", day)
        _, outsider = workforce(db, "hr", day)
        db.execute(text("""
            INSERT INTO hr_scope_grants SELECT :reviewer,department_id FROM hr_scope_grants WHERE actor_id=:hr
        """), {"reviewer": reviewer, "hr": officer[0]})
        for name, person in zip(("a","b","c","subject","hidden","officer"), people):
            db.execute(text("UPDATE employees SET email=:email WHERE id=:id"),
                       {"email": name + "@example.com", "id": person[0]})
        tables = ["hr_employment_reporting_assignments", "hr_employment_episodes", "employees",
                  "hr_employment_placements", "hr_reporting_assignment_ends"]
        before = snapshot(db, tables)
    migrate(engine, MIGRATIONS, ("032_hr_classification_transitions.sql", "033_hr_reporting_corrections.sql"))
    with Session(engine) as db, db.begin():
        assert snapshot(db, tables) == before
        advance_reporting_clock(db)

    def proposal(actor=subject[3], target=subject, manager="b"):
        row = inbox(api, actor, None if actor == target[3] else target[1])["history"][0]
        return {"assignment_id": row["id"], "version": row["version"], "manager_email": manager + "@example.com",
                "starts_on": (day + timedelta(days=1)).isoformat(), "ends_before": (day + timedelta(days=3)).isoformat(),
                "reason": "Confidential fictional reason", "evidence_reference": "Private reference 033"}

    return proposal, second, outsider


def submit(api, headers, body):
    response = api.post(URL, headers=headers, json=body)
    assert response.status_code == 201, response.text
    return response.json()["id"]


def terms(api, actor, decision="approved"):
    entry = inbox(api, actor)["notices"][0]
    return {"version": entry["version"], "decision": decision, "note": "Private review note"}


def decision(api, actor, request, body):
    return api.post(f"{URL}/{request}/decision", headers=actor, json=body)


def test_self_submission_scope_and_immutable_interval(access_db, correction):
    engine, api, hr, people, day, admin, _ = access_db
    proposal, second, outsider = correction
    a, b, c, subject, hidden, _ = people
    body = proposal()
    assert api.post(URL, headers=c[3], json=body).status_code == 404
    assert api.get(URL, headers=outsider, params={"record_id": subject[1]}).status_code == 404
    assert api.post(URL, headers=hr, json=proposal(hr, manager="hidden")).status_code == 404
    for invalid in ({"ends_before": body["starts_on"]}, {"starts_on": (day-timedelta(days=1)).isoformat()},
                    {"ends_before": (day+timedelta(days=5)).isoformat()}, {"manager_email": "a@example.com"},
                    {"manager_email": "subject@example.com"}, {"reason": "  "}):
        assert api.post(URL, headers=subject[3], json={**body, **invalid}).status_code == 422
    request = submit(api, subject[3], body)
    assert api.post(URL, headers=subject[3], json=body).status_code == 409
    assert inbox(api, hr, subject[1])["notices"][0]["id"] == request
    assert not inbox(api, hr, a[1])["notices"]
    review = terms(api, hr)
    for actor in (a[3], b[3], subject[3], admin[1]):
        assert decision(api, actor, request, review).status_code == 403
    assert decision(api, outsider, request, review).status_code == 404
    assert not inbox(api, outsider)["notices"]
    assert not inbox(api, a[3])["notices"]
    assert decision(api, hr, request, review).status_code == 201
    recorded = api.get(endpoint(subject), headers=hr).json()["records"][0]
    assert recorded["reporting_manager_id"] == a[0]
    assert recorded["corrections"][0]["id"] == request
    assert api.get(URL + "/notifications", headers=a[3]).json()["latest"] == "approved"
    for actor in (a[3], b[3]):
        notice, = inbox(api, actor)["notices"]
        assert notice["status"] == "approved"
        assert not {"reason", "evidence_reference", "note"} & notice.keys()
    assert not inbox(api, hidden[3])["notices"]
    assert api.post(URL, headers=subject[3], json=proposal()).status_code == 409
    with Session(engine) as db:
        authority = EmploymentAuthority(db, subject[0])
        assert [authority.reporting_manager(day+timedelta(days=n)) for n in range(4)] == [a[0], b[0], b[0], a[0]]
        record = employment_record(db, subject[0], reconciled=True)
        assert individual_authority(db, record, "employee", day+timedelta(days=1)) == (b[0], "reporting_manager")
        for table in ("hr_reporting_corrections", "hr_reporting_correction_decisions"):
            with pytest.raises(DBAPIError), db.begin_nested():
                db.execute(text(f"DELETE FROM {table}"))


def test_hr_rejection_withdrawal_stale_and_cycle(access_db, correction):
    engine, api, hr, people, day, admin, _ = access_db
    proposal, second, outsider = correction
    a, b, c, subject, _, _ = people
    assert api.post(URL, headers=a[3], json=proposal(a[3], a, "a")).status_code == 422
    assign(api, hr, c, a, day)
    assert api.post(URL, headers=a[3], json=proposal(a[3], a, "c")).status_code == 409
    request = submit(api, hr, proposal(hr))
    assert decision(api, hr, request, terms(api, hr)).status_code == 403
    assert decision(api, second, request, terms(api, second, "rejected")).status_code == 201
    assert inbox(api, a[3])["notices"][0]["status"] == "rejected"
    request = submit(api, subject[3], proposal())
    withdraw = terms(api, subject[3], "withdrawn")
    assert decision(api, hr, request, withdraw).status_code == 404
    assert decision(api, subject[3], request, withdraw).status_code == 201
    request = submit(api, subject[3], proposal())
    review = terms(api, hr)
    assign(api, hr, subject, c, day+timedelta(days=5), 2)
    assert decision(api, hr, request, review).status_code == 409
    assert inbox(api, subject[3])["notices"][0]["status"] == "stale"
    with Session(engine) as db:
        assert db.scalar(text("SELECT count(*) FROM hr_reporting_reviews")) == 0


def seed_downstream(db, people, day):
    a, b, c, subject, _, _ = people
    for status, key, delta in (("DRAFT", "open", 1), ("FINALIZED_LOCKED", "final", 2), ("DRAFT", "outside", 3)):
        item = db.scalar(text("""
            INSERT INTO ppr_evaluations(track,subject_id,subject_name,reviewer_id,reviewer_authority,
                period_key,period_start,period_end,template_version,status,finalized_at,final_score,final_decision)
            SELECT 'employee',:subject,'Fixture',:reviewer,'reporting_manager',:key,:day,:end,max(version),:state,
                CASE WHEN :locked THEN now() END,CASE WHEN :locked THEN 4 END,CASE WHEN :locked THEN 'Original' END
            FROM ppr_templates WHERE track='employee' RETURNING id
        """), {"subject": subject[0], "reviewer": a[0], "key": key, "day": day,
               "end": day + timedelta(days=delta), "state": status, "locked": status == "FINALIZED_LOCKED"})
        db.execute(text("""
            INSERT INTO ppr_audit_events(evaluation_id,actor_id,action,to_status) VALUES (:item,:actor,'created',:state)
        """), {"item": item, "actor": subject[0], "state": status})
    for owner, state, offset in ((a, "ACTIVE", 0), (a, "COMPLETED", 0), (c, "ACTIVE", 0), (b, "ACTIVE", 5)):
        project = db.scalar(text("""
            INSERT INTO projects(name,source,created_by,start_date,end_date,status)
            VALUES ('Fixture project','manager',:owner,:day,:end,'ACTIVE') RETURNING id
        """), {"owner": owner[0], "day": day + timedelta(days=offset), "end": day + timedelta(days=10)})
        db.execute(text("""
            INSERT INTO employee_projects(project_id,employee_id,start_date,end_date,allocation_percent,assignment_status,role)
            VALUES (:project,:employee,:day,:end,10,:state,'Historical role')
        """), {"project": project, "employee": subject[0], "day": day + timedelta(days=offset),
               "end": day + timedelta(days=9), "state": state})
        db.execute(text("""
            INSERT INTO project_invitations(project_id,employee_id,invited_by,status,role_name)
            VALUES (:project,:subject,:owner,:state,'Other role')
        """), {"project": project, "subject": subject[0], "owner": owner[0],
               "state": "PENDING" if state == "ACTIVE" else "DECLINED"})
    return snapshot(db, ["employee_projects", "project_invitations", "ppr_evaluations", "ppr_audit_events",
                         "hr_employment_reporting_assignments"])


def test_atomic_manual_reviews_and_competing_approvals(access_db, correction):
    engine, api, hr, people, day, admin, _ = access_db
    proposal, second, outsider = correction
    a, b, c, subject, _, _ = people
    with Session(engine) as db, db.begin():
        before = seed_downstream(db, people, day)
        db.execute(text("ALTER TABLE hr_reporting_reviews ADD CONSTRAINT injected_failure CHECK (invitation_id IS NULL)"))
    request = submit(api, subject[3], proposal())
    review = terms(api, hr)
    assert decision(api, hr, request, review).status_code == 409
    with Session(engine) as db, db.begin():
        assert db.scalar(text("SELECT count(*) FROM hr_reporting_reviews")) == 0
        assert db.scalar(text("SELECT count(*) FROM hr_reporting_correction_decisions")) == 0
        assert EmploymentAuthority(db, subject[0]).reporting_manager(day+timedelta(days=1)) == a[0]
        db.execute(text("ALTER TABLE hr_reporting_reviews DROP CONSTRAINT injected_failure"))
    barrier = Barrier(2)

    def approve(actor):
        payload = terms(api, actor)
        barrier.wait(timeout=10)
        return decision(api, actor, request, payload).status_code

    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(approve, (hr, second))) == [201, 409]
    tasks = inbox(api, a[3])["reviews"]
    assert len(tasks) == 2
    assert sum(bool(t["assignment_id"]) for t in tasks) == 1
    assert sum(bool(t["invitation_id"]) for t in tasks) == 1
    assert not inbox(api, c[3])["reviews"] and not inbox(api, outsider)["reviews"]
    ppr, = inbox(api, admin[1])["reviews"]
    assert ppr["period_key"] == "open" and ppr["correction_id"] == request
    own, = inbox(api, subject[3])["reviews"]
    assert own["id"] == ppr["id"] and not own["can_resolve"]
    for task, actor in [(ppr, admin[1]), (tasks[0], a[3]), (tasks[1], a[3])]:
        url = f"{URL}/reviews/{task['id']}/outcome"
        payload = {"outcome": "Verified unchanged decision"}
        assert api.post(url, headers=c[3], json=payload).status_code == 404
        assert api.post(url, headers=actor, json=payload).status_code == 201
        assert api.post(url, headers=actor, json=payload).status_code == 409
    with Session(engine) as db:
        assert snapshot(db, before.keys()) == before
        assert db.scalar(text("SELECT count(*) FROM hr_reporting_review_outcomes")) == 3
        with pytest.raises(DBAPIError), db.begin_nested():
            db.execute(text("DELETE FROM hr_reporting_review_outcomes"))


def test_approval_rechecks_manager_history_and_legacy_access(access_db, correction):
    engine, api, hr, people, day, admin, _ = access_db
    proposal, _, _ = correction
    _, _, c, subject, _, _ = people
    request = submit(api, subject[3], proposal(manager="c"))
    review = terms(api, hr)
    with Session(engine) as db, db.begin():
        db.execute(text("UPDATE hr_employment_episodes SET ends_before=:day WHERE id=:episode"),
                   {"day": day+timedelta(days=2), "episode": c[2]})
        _, legacy = workforce(db, "employee", day)
    assert decision(api, hr, request, review).status_code == 422
    assert inbox(api, legacy) == {"history": [], "notices": [], "reviews": []}
    assert api.post(URL, headers=legacy, json=proposal()).status_code == 404
    assert decision(api, hr, request, terms(api, hr, "rejected")).status_code == 201


def test_prior_episode_correction_cannot_extend_into_rehire(access_db, correction, monkeypatch):
    from app.modules.hr import scope
    engine, api, hr, people, day, _, _ = access_db
    proposal, _, _ = correction
    a, b, _, subject, _, officer = people
    with Session(engine) as db, db.begin():
        seed_verified_identity(db, subject[1], officer[0])
        placement = db.execute(text("""
            SELECT department_id,job_title_id FROM hr_employment_placements WHERE episode_id=:episode
        """), {"episode": subject[2]}).one()
    base = path(subject[1])
    state = api.get(base, headers=hr).json()
    end = day + timedelta(days=2)
    closed = api.post(f"{base}/{subject[2]}/separate", headers=hr, json={
        "version": state["version"], "effective_on": end.isoformat(),
        "category": "resignation", "justification": "Verified separation"})
    assert closed.status_code == 201, closed.text
    monkeypatch.setattr(scope, "today", lambda _: end)
    start = day + timedelta(days=3)
    rehire = api.post(base + "/rehire", headers=hr, json=payload(
        start, placement.department_id, placement.job_title_id, closed.json()["version"]))
    assert rehire.status_code == 201, rehire.text
    assert rehire.json()["episode_id"] != subject[2]
    body = proposal(hr)
    assert api.post(URL, headers=hr, json=body).status_code == 422
    body["ends_before"] = end.isoformat()
    request = submit(api, hr, body)
    reviewer = correction[1]
    assert decision(api, reviewer, request, terms(api, reviewer)).status_code == 201
    with Session(engine) as db:
        authority = EmploymentAuthority(db, subject[0])
        assert authority.reporting_manager(day) == a[0]
        assert authority.reporting_manager(end - timedelta(days=1)) == b[0]
        assert authority.reporting_manager(end) is None
        assert authority.reporting_manager(start) is None


def test_role_change_cannot_bypass_manager_or_subject_exclusion(access_db, correction):
    engine, api, hr, people, day, admin, _ = access_db
    proposal, _, _ = correction
    a, b, _, subject, _, officer = people
    request = submit(api, hr, proposal(hr))
    with Session(engine) as db, db.begin():
        for person in (a, b, subject):
            db.execute(text("UPDATE employees SET role='hr' WHERE id=:id"), {"id": person[0]})
            db.execute(text("""
                INSERT INTO hr_scope_grants SELECT :id,department_id FROM hr_scope_grants WHERE actor_id=:hr
            """), {"id": person[0], "hr": officer[0]})
    for person in (a, b, subject):
        assert decision(api, person[3], request, terms(api, hr)).status_code == 403
        assert not any(row["can_review"] for row in inbox(api, person[3])["notices"])
