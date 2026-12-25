"""Employment lifecycle API on PostgreSQL with department scope and immutable history."""

from datetime import timedelta
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, Event
from time import monotonic, sleep

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.main import app
from app.modules.auth.router import get_db
from app.modules.hr.scope import today
from app.modules.hr.employment import etag
from app.core.security import decode_access_token
from tests.test_hr_foundation import actor
from tests.test_hr_onboarding import account, onboarding_database, submit, verified
from tests.test_hr_official_identity import checked, review


def seed_verified_identity(db, person, actor_id):
    revision = db.scalar(text("""
        INSERT INTO hr_official_identity_revisions(personnel_id,full_legal_name,recorded_by)
        VALUES (:person,'Fictional Legal Identity',:actor) RETURNING id
    """), {"person": person, "actor": actor_id})
    db.execute(text("""
        INSERT INTO hr_official_identity_evidence(personnel_id,revision_id,method,outcome,reviewed_by)
        VALUES (:person,:revision,'in_person','verified',:actor)
    """), {"person": person, "revision": revision, "actor": actor_id})


@pytest.fixture
def lifecycle(db_session):
    return create_lifecycle_record(db_session)


def create_lifecycle_record(db, *, verified_identity=True):
    hr, headers = actor(db, "hr")
    deps = db.execute(text("""
        INSERT INTO departments(name) VALUES ('Employment A'),('Employment B'),('Employment Hidden') RETURNING id
    """)).scalars().all()
    db.execute(text("INSERT INTO hr_scope_grants VALUES (:actor,:a),(:actor,:b)"),
               dict(actor=hr, a=deps[0], b=deps[1]))
    titles = db.execute(text("INSERT INTO job_titles(title) VALUES ('Engineer I'),('Engineer II') RETURNING id")).scalars().all()
    pid = db.scalar(text("""
        INSERT INTO hr_personnel(department_id,intake_reference,prospect_name)
        VALUES (:dep,'EMP-101','Fictional Employee') RETURNING id
    """), {"dep": deps[0]})
    if verified_identity:
        seed_verified_identity(db, pid, hr)
    return headers, deps, titles, pid, today(db)


def token(pid, headers, revision):
    return etag(pid, decode_access_token(headers["Authorization"].split()[1]), revision)


def payload(day, department, title, version="0" * 64, classification="REGULAR"):
    return dict(effective_on=day.isoformat(), department_id=department, job_title_id=title,
                version=version, classification=classification)


def path(pid):
    return f"/hr/personnel/{pid}/employment"


def identity_url(pid):
    return f"/hr/personnel/{pid}/official-identity"


def change_identity(client, pid, headers, name):
    url = identity_url(pid)
    page = checked(client.get(url, headers=headers))
    return checked(client.put(url, headers=headers, json={
        "version": page["version"], "identity": {"full_legal_name": name},
    }))


def employment_snapshot(db, pid):
    """Compare actual lifecycle records, including reservations, rather than counts."""
    result = {}
    for table in ("hr_employment_episodes", "hr_employment_events", "hr_employee_number_claims"):
        result[table] = db.scalar(text(f"""
            SELECT coalesce(jsonb_agg(to_jsonb(r) ORDER BY to_jsonb(r)::text),'[]'::jsonb)
            FROM {table} r WHERE personnel_id=:person
        """), {"person": pid})
    result["placements"] = db.scalar(text("""
        SELECT coalesce(jsonb_agg(to_jsonb(p) ORDER BY p.id),'[]'::jsonb)
        FROM hr_employment_placements p JOIN hr_employment_episodes e ON e.id=p.episode_id
        WHERE e.personnel_id=:person
    """), {"person": pid})
    result["employment_version"] = db.scalar(text(
        "SELECT employment_version FROM hr_personnel WHERE id=:person"
    ), {"person": pid})
    return result


def assert_identity_blocked(response, status):
    detail = checked(response, 409)["detail"]
    assert detail["code"] == "official_identity_verification_required"
    assert detail["identity_verification_status"] == status
    assert detail["message"]


@pytest.mark.parametrize("state", ["unrecorded", "unverified", "rejected", "superseded"])
def test_commencement_requires_current_verified_identity(client, db_session, state):
    headers, deps, titles, pid, day = create_lifecycle_record(db_session, verified_identity=False)
    url = path(pid)
    if state != "unrecorded":
        page = change_identity(client, pid, headers, "Fictional Initial Legal Name")
        if state == "rejected":
            review(client, identity_url(pid).removesuffix("/official-identity"), headers, page, "verified")
            page = checked(client.get(identity_url(pid), headers=headers))
            review(client, identity_url(pid).removesuffix("/official-identity"), headers, page, "rejected")
        elif state == "superseded":
            review(client, identity_url(pid).removesuffix("/official-identity"), headers, page)
            change_identity(client, pid, headers, "Fictional Corrected Legal Name")
    status = "unverified" if state == "superseded" else state
    before = employment_snapshot(db_session, pid)
    summary = checked(client.get(url, headers=headers))
    assert summary["identity_verification_status"] == status
    request = payload(day, deps[0], titles[0], summary["version"])
    assert_identity_blocked(client.post(url+"/commence", headers=headers, json=request), status)
    assert employment_snapshot(db_session, pid) == before
    sequence = db_session.execute(text("SELECT last_value,is_called FROM hr_employee_number_seq")).one()
    assert_identity_blocked(client.post(url+"/commence", headers=headers, json=request), status)
    assert db_session.execute(text("SELECT last_value,is_called FROM hr_employee_number_seq")).one() == sequence

    _, outsider = account(db_session, "hr")
    assert client.post(url+"/commence", headers=outsider, json=request).status_code == 404
    assert client.get(url, headers=outsider).status_code == 404
    assert employment_snapshot(db_session, pid) == before

    page = checked(client.get(identity_url(pid), headers=headers))
    if page["current"] is None:
        page = change_identity(client, pid, headers, "Fictional Verified Legal Name")
    review(client, identity_url(pid).removesuffix("/official-identity"), headers, page)
    assert checked(client.get(url, headers=headers))["identity_verification_status"] == "verified"
    assert client.post(url+"/commence", headers=headers, json=request).status_code == 201


def test_rehire_requires_renewed_verification_preserving_original_history(client, db_session, lifecycle):
    headers, deps, titles, pid, day = lifecycle
    url = path(pid)
    started = checked(client.post(url+"/commence", headers=headers,
        json=payload(day-timedelta(days=3), deps[0], titles[0], token(pid, headers, 1))), 201)
    checked(client.post(f"{url}/{started['episode_id']}/separate", headers=headers, json={
        "version": started["version"], "effective_on": day.isoformat(),
        "category": "retirement", "justification": "Fictional separation.",
    }), 201)
    original = employment_snapshot(db_session, pid)
    number = checked(client.get(url, headers=headers))["employee_number"]
    identity = change_identity(client, pid, headers, "Fictional Changed Rehire Name")
    summary = checked(client.get(url, headers=headers))
    assert summary["status"] == "separated"
    request = payload(day, deps[0], titles[0], summary["version"])
    assert_identity_blocked(client.post(url+"/rehire", headers=headers, json=request), "unverified")
    identity = review(client, identity_url(pid).removesuffix("/official-identity"), headers, identity, "rejected")
    assert_identity_blocked(client.post(url+"/rehire", headers=headers, json=request), "rejected")
    assert employment_snapshot(db_session, pid) == original
    review(client, identity_url(pid).removesuffix("/official-identity"), headers, identity)
    reused = checked(client.post(url+"/rehire", headers=headers, json=request), 201)
    assert reused["episode_id"] != started["episode_id"]
    assert checked(client.get(url, headers=headers))["employee_number"] == number
    after = employment_snapshot(db_session, pid)
    assert after["hr_employee_number_claims"] == original["hr_employee_number_claims"]
    for key in ("hr_employment_episodes", "hr_employment_events", "placements"):
        assert all(entry in after[key] for entry in original[key])


@pytest.mark.parametrize("role,expected", [(None,401),("employee",403),("manager",403),("admin",403),("unknown",403)])
def test_role_scope(client, db_session, lifecycle, role, expected):
    _, deps, titles, pid, day = lifecycle
    headers = actor(db_session, role)[1] if role else {}
    assert client.get(path(pid), headers=headers).status_code == expected
    assert client.post(path(pid)+"/commence", headers=headers,
                       json=payload(day,deps[0],titles[0])).status_code == expected


def test_full_lifecycle_and_unchanged_account(client, db_session, lifecycle):
    headers, deps, titles, _, day = lifecycle
    created = client.post("/hr/personnel", headers=headers, json={
        "department_id": deps[0], "prospect_name": "Generated lifecycle reference",
    })
    assert created.status_code == 201, created.text
    pid = created.json()["id"]
    seed_verified_identity(db_session, pid, decode_access_token(headers["Authorization"].split()[1]))
    assert "employee_number" not in created.json()
    reference = created.json()["intake_reference"]
    employee, _ = actor(db_session,"employee")
    db_session.execute(text("UPDATE hr_personnel SET employee_id=:employee,prospect_name=NULL WHERE id=:pid"),
                       {"employee": employee, "pid": pid})
    legacy = db_session.execute(text("""
        INSERT INTO employee_employment(employee_id,hire_date,employment_status)
        VALUES (:id,'2020-01-01','ACTIVE') RETURNING to_jsonb(employee_employment)::text
    """), {"id": employee}).scalar_one()
    reviewer, _ = actor(db_session, "manager")
    project = db_session.scalar(text("""
        INSERT INTO projects(name,source,created_by,start_date)
        VALUES ('Fictional assignment project','manager',:reviewer,:day) RETURNING id
    """), {"reviewer": reviewer, "day": day})
    assignment = db_session.execute(text("""
        INSERT INTO employee_projects(employee_id,project_id,role,start_date,end_date,assignment_status)
        VALUES (:id,:project,'Engineer',:day,:end,'ACTIVE') RETURNING id,to_jsonb(employee_projects)::text
    """), {"id": employee, "project": project, "day": day, "end": day+timedelta(days=90)}).one()
    evaluation = db_session.execute(text("""
        INSERT INTO ppr_evaluations(track,subject_id,subject_name,reviewer_id,reviewer_authority,
            period_key,period_start,period_end,template_version)
        VALUES ('employee',:id,'Fictional subject',:reviewer,'project_manager','legacy-test',:day,:day,1)
        RETURNING id,to_jsonb(ppr_evaluations)::text
    """), {"id": employee, "reviewer": reviewer, "day": day}).one()
    db_session.execute(text("INSERT INTO employee_profiles(employee_id,preferred_name) VALUES (:id,'Fixture')"),
                       {"id": employee})
    url=path(pid)
    response = client.post(url+"/commence", headers=headers, json=payload(day-timedelta(days=10),deps[0],titles[0],token(pid,headers,1)))
    assert response.status_code == 201, response.text
    personnel = client.get(f"/hr/personnel/{pid}", headers=headers).json()
    assert personnel["intake_reference"] == reference
    number = personnel["employee_number"]
    assert number.startswith("EMP-") and len(number.removeprefix("EMP-")) >= 6
    episode=response.json()["episode_id"]
    assert client.get(url,headers=headers).json()["status"]=="active"
    assert client.get(url,headers=headers).json()["employee_number"] == number
    assert client.post(url+"/commence",headers=headers,json=payload(day,deps[0],titles[0],version=token(pid,headers,2))).status_code==409
    assert client.post(url+"/rehire",headers=headers,json=payload(day,deps[0],titles[0],version=token(pid,headers,2))).status_code==409
    move=payload(day,deps[2],titles[1],version=token(pid,headers,2))
    move.pop("classification")
    assert client.post(f"{url}/{episode}/move",headers=headers,json=move).status_code==404
    assert client.post(f"{url}/{episode}/move",headers=headers,json={**move,"department_id":deps[1],"version":token(pid,headers,1)}).status_code==409
    changed=client.post(f"{url}/{episode}/move",headers=headers,json={**move,"department_id":deps[1]})
    assert changed.status_code==201,changed.text
    assert client.get(url,headers=headers).json()["placement"]["department_id"]==deps[1]
    assert client.get(url,headers=headers).json()["employee_number"] == number
    separation={"version":token(pid,headers,3),"effective_on":(day+timedelta(days=2)).isoformat(),
                "category":"resignation","justification":"Fictional resignation recorded."}
    result=client.post(f"{url}/{episode}/separate",headers=headers,json=separation)
    assert result.status_code==201,result.text
    assert client.get(f"/hr/personnel/{pid}",headers=headers).json()["intake_reference"] == reference
    summary=client.get(url,headers=headers).json()
    assert summary["status"]=="separation_scheduled" and summary["account_followup"] and summary["staffing_followup"]
    assert summary["employee_number"] == number
    assert client.post(f"{url}/{episode}/separate",headers=headers,json={**separation,"version":token(pid,headers,4)}).status_code==409
    assert client.post(url+"/rehire",headers=headers,json=payload(day+timedelta(days=2),deps[1],titles[1],token(pid,headers,4))).status_code==409
    # Advance the application clock without rewriting historical rows.
    from app.modules.hr import scope as hr_scope
    original=hr_scope.today
    try:
        hr_scope.today=lambda _: day+timedelta(days=2)
        assert client.get(url,headers=headers).json()["status"]=="separated"
        assert client.post(url+"/rehire",headers=headers,json=payload(day,deps[1],titles[1],token(pid,headers,4))).status_code==409
        new=client.post(url+"/rehire",headers=headers,json=payload(day+timedelta(days=2),deps[1],titles[1],token(pid,headers,4)))
        assert new.status_code==201 and new.json()["episode_id"]!=episode
        assert client.get(f"/hr/personnel/{pid}",headers=headers).json()["intake_reference"] == reference
        assert client.get(url,headers=headers).json()["employee_number"] == number
    finally:
        hr_scope.today=original
    episodes=client.get(url+"/history?kind=episodes",headers=headers).json()["records"]
    assert len(episodes)==2 and episodes[1]["ends_before"]==separation["effective_on"]
    placements=client.get(url+"/history?kind=placements&limit=2",headers=headers).json()
    assert placements["next_cursor"] and len(placements["records"])==2
    assert [e["operation"] for e in client.get(url+"/history?kind=events",headers=headers).json()["records"]]==[
        "rehired","separated","moved","commenced"]
    assert db_session.scalar(text("SELECT to_jsonb(e)::text FROM employee_employment e WHERE employee_id=:id"),
                             {"id":employee})==legacy
    assert db_session.scalar(text("SELECT is_active FROM employees WHERE id=:id"), {"id":employee})
    for table, original in (("employee_projects",assignment),("ppr_evaluations",evaluation)):
        assert db_session.scalar(text(f"SELECT to_jsonb(t)::text FROM {table} t WHERE id=:id"),
                                 {"id":original.id}) == original[1]
    assert db_session.scalar(text("SELECT preferred_name FROM employee_profiles WHERE employee_id=:id"),
                             {"id":employee}) == "Fixture"
    with pytest.raises(DBAPIError), db_session.begin_nested():
        db_session.execute(text("DELETE FROM hr_employment_events"))


def test_scheduled_start_and_movement_are_date_derived(client, lifecycle):
    headers, deps, titles, pid, day = lifecycle
    url=path(pid)
    future=day+timedelta(days=10)
    created=client.post(url+"/commence",headers=headers,json=payload(future,deps[0],titles[0],token(pid,headers,1)))
    assert created.status_code==201
    assert client.get(url,headers=headers).json()["status"]=="scheduled"
    assert client.post(url+f"/{created.json()['episode_id']}/move",headers=headers,
                       json={"version":token(pid,headers,2),"effective_on":future.isoformat(),"department_id":deps[0],
                             "job_title_id":titles[1]}).status_code==409


def test_current_scope_and_history_disclosure(client, db_session, lifecycle, monkeypatch):
    from app.modules.hr import scope as hr_scope
    both, deps, titles, pid, day = lifecycle
    source, source_headers = account(db_session, "hr")
    destination, destination_headers = account(db_session, "hr")
    db_session.execute(text("INSERT INTO hr_scope_grants VALUES (:source,:a),(:destination,:b)"),
                       dict(source=source, destination=destination, a=deps[0], b=deps[1]))
    url = path(pid)
    detail = f"/hr/personnel/{pid}"
    assert client.get(detail, headers=source_headers).json()["employment_status"] == "pre_employment"
    assert client.get(detail, headers=destination_headers).status_code == 404
    assert client.get(f"/hr/personnel/{pid+1000000}/employment", headers=destination_headers).status_code == 404
    first = client.post(url+"/commence", headers=both, json=payload(day-timedelta(days=3),deps[0],titles[0],token(pid,both,1)))
    assert first.status_code == 201, first.text
    assert client.get(detail, headers=source_headers).json()["employment_status"] == "active"
    assert not client.get(detail, headers=source_headers).json()["has_account"]
    episode = first.json()["episode_id"]
    move = {"effective_on":(day+timedelta(days=1)).isoformat(), "department_id":deps[1],"job_title_id":titles[1]}
    assert client.post(f"{url}/{episode}/move",headers=source_headers,
                       json={**move,"version":token(pid,source_headers,2)}).status_code == 404
    assert client.post(f"{url}/{episode}/move",headers=destination_headers,
                       json={**move,"version":token(pid,destination_headers,2)}).status_code == 404
    scheduled = client.post(f"{url}/{episode}/move",headers=both,
                            json={**move,"version":token(pid,both,2)})
    assert scheduled.status_code == 201, scheduled.text
    before = client.get(url+"/history?kind=placements",headers=source_headers).json()
    assert len(before["records"]) == 1 and before["records"][0]["ends_before"] is None
    assert before["next_cursor"] is None
    assert client.get(url,headers=destination_headers).status_code == 404

    monkeypatch.setattr(hr_scope, "today", lambda _: day+timedelta(days=1))
    for route in (detail, url, url+"/history", detail+"/onboarding"):
        assert client.get(route, headers=source_headers).status_code == 404
    listing = client.get("/hr/personnel",headers=destination_headers,params={"department_id":deps[1]}).json()["records"]
    assert listing[0]["id"] == pid and listing[0]["intake_reference"] is None
    assert client.get("/hr/personnel?q=EMP-101",headers=destination_headers).json()["records"] == []
    person = client.get(detail,headers=destination_headers).json()
    assert person["department_id"] == deps[1] and person["employment_episodes"] == []
    assert person["intake_reference"] is None and person["version"] is None
    assert client.get(detail+"/onboarding",headers=destination_headers).status_code == 404
    current = client.get(url, headers=destination_headers).json()
    assert current["status"] == "active" and current["episode"]["starts_on"] is None
    assert current["placement"]["department_id"] == deps[1]
    assert client.get(url+"/history?kind=events",headers=destination_headers).json()["records"] == []
    assert client.get(url+"/history?kind=episodes",headers=destination_headers).json()["records"] == []
    both_placements = client.get(url+"/history?kind=placements",headers=both).json()["records"]
    assert len(both_placements) == 2 and both_placements[1]["ends_before"] == move["effective_on"]
    assert len(client.get(detail,headers=both).json()["employment_episodes"]) == 1
    visible = client.get(url+"/history?kind=placements&limit=1",headers=destination_headers).json()
    assert [p["department_id"] for p in visible["records"]] == [deps[1]] and visible["next_cursor"] is None
    db_session.execute(text("""
        DELETE FROM hr_scope_grants WHERE actor_id=:actor AND department_id=:department
    """), {"actor": decode_access_token(both["Authorization"].split()[1]), "department": deps[0]})
    assert client.get(detail,headers=both).json()["employment_episodes"] == []
    assert client.get(url+"/history?kind=placements",headers=both).json()["records"] == visible["records"]

    separation = dict(version=current["version"], effective_on=(day+timedelta(days=2)).isoformat(),
                      category="retirement", justification="Fictional technical fixture.")
    assert client.post(f"{url}/{episode}/separate",headers=destination_headers,json=separation).status_code == 201
    separation_event, = client.get(url+"/history?kind=events",headers=destination_headers).json()["records"]
    assert separation_event["operation"] == "separated"
    assert separation_event["justification"] is None and separation_event["actor_id"] is None
    db_session.execute(text("DELETE FROM hr_scope_grants WHERE actor_id=:id AND department_id=:dep"),
                       {"id":destination,"dep":deps[1]})
    assert client.get(detail,headers=destination_headers).status_code == 404
    assert client.get(url+"/history?kind=placements",headers=destination_headers).status_code == 404


def test_failed_audit_rolls_back_employment(client, db_session, lifecycle):
    headers, deps, titles, pid, day = lifecycle
    db_session.execute(text("""
        CREATE FUNCTION pg_temp.fail_employment_audit() RETURNS trigger LANGUAGE plpgsql
        AS $$BEGIN RAISE EXCEPTION 'injected audit failure'; END$$;
        CREATE TRIGGER fail_employment_audit BEFORE INSERT ON hr_employment_events
        FOR EACH STATEMENT EXECUTE FUNCTION pg_temp.fail_employment_audit();
    """))
    with pytest.raises(DBAPIError), db_session.begin_nested():
        client.post(path(pid)+"/commence",headers=headers,json=payload(day,deps[0],titles[0],token(pid,headers,1)))
    assert client.get(path(pid),headers=headers).json()["status"]=="pre_employment"


def test_employment_writes_preserve_onboarding_verification(client, lifecycle):
    headers, deps, titles, pid, day = lifecycle
    onboarding = f"/hr/personnel/{pid}/onboarding"
    verification = verified(client, onboarding, headers, "employment-verification@example.com")
    started = client.post(path(pid)+"/commence", headers=headers, json=payload(day,deps[0],titles[0],token(pid,headers,1)))
    assert started.status_code == 201
    assert client.get(onboarding,headers=headers).json()["verified"]
    assert submit(client,onboarding,headers,verification).status_code == 201


def test_concurrent_identity_invalidation_blocks_commencement(onboarding_database, monkeypatch):
    from app.modules.hr import personnel

    engine, migration = onboarding_database
    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as db:
        for name in (migration.name, "019_hr_employment_lifecycle.sql",
                     "026_hr_official_identity.sql", "027_hr_employee_numbers.sql"):
            db.exec_driver_sql(migration.with_name(name).read_text(encoding="utf-8"),
                               execution_options={"no_parameters": True})

    def sessions():
        with Session(engine) as db:
            yield db

    monkeypatch.setitem(app.dependency_overrides, get_db, sessions)
    with Session(engine) as db, db.begin():
        headers, deps, titles, pid, day = create_lifecycle_record(db)
        reviewer, reviewer_headers = account(db, "hr")
        db.execute(text("INSERT INTO hr_scope_grants VALUES (:reviewer,:department)"),
                   {"reviewer": reviewer, "department": deps[0]})
        baseline = employment_snapshot(db, pid)

    # Hold the correction transaction after changing the latest revision,
    # before its commit. Commencement must wait rather than read old evidence.
    changed, release = Event(), Event()
    original_apply = personnel.apply_official_identity

    def pause_after_change(*args, **kwargs):
        original_apply(*args, **kwargs)
        changed.set()
        assert release.wait(timeout=10), "Correction transaction was not released"

    monkeypatch.setattr(personnel, "apply_official_identity", pause_after_change)
    with TestClient(app) as api, ThreadPoolExecutor(2) as pool:
        page = checked(api.get(identity_url(pid), headers=reviewer_headers))
        request = payload(day, deps[0], titles[0], token(pid, headers, 1))
        correction = pool.submit(api.put, identity_url(pid), headers=reviewer_headers,
                                 json={"version": page["version"],
                                       "identity": {"full_legal_name": "Updated During Commencement"}})
        try:
            assert changed.wait(timeout=8), "Identity transaction did not change revision"
            commencement = pool.submit(api.post, path(pid)+"/commence", headers=headers, json=request)
            deadline = monotonic() + 8
            with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as observer:
                while not observer.scalar(text("""
                    SELECT EXISTS (SELECT 1 FROM pg_stat_activity WHERE datname=current_database()
                        AND wait_event_type='Lock' AND query LIKE '%hr_personnel%FOR UPDATE%')
                """)):
                    assert not commencement.done() and monotonic() < deadline, "Expected commencement to wait for identity transaction"
                    sleep(0.02)
        finally:
            release.set()
        assert correction.result(timeout=10).status_code == 200
        assert_identity_blocked(commencement.result(timeout=10), "unverified")
        assert checked(api.get(path(pid), headers=headers))["identity_verification_status"] == "unverified"

    with Session(engine) as db:
        assert employment_snapshot(db, pid) == baseline


def test_concurrent_lifecycle_updates(onboarding_database, monkeypatch):
    engine, migration018 = onboarding_database
    migration019 = migration018.with_name("019_hr_employment_lifecycle.sql")
    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as db:
        db.exec_driver_sql(migration018.read_text(encoding="utf-8"), execution_options={"no_parameters": True})
    with engine.begin() as db:
        legacy = db.scalar(text("""
            WITH d AS (INSERT INTO departments(name) VALUES ('Legacy personnel scope') RETURNING id),
            p AS (INSERT INTO hr_personnel(department_id,intake_reference,prospect_name)
                  SELECT id,'EMP-LEGACY','Legacy fixture' FROM d RETURNING id)
            INSERT INTO hr_employment_episodes(personnel_id,starts_on,ends_before)
            SELECT id,'2020-01-01','2021-01-01' FROM p RETURNING id
        """))
    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as db:
        db.exec_driver_sql(migration019.read_text(encoding="utf-8"), execution_options={"no_parameters": True})
        for name in ("026_hr_official_identity.sql", "027_hr_employee_numbers.sql"):
            db.exec_driver_sql(migration019.with_name(name).read_text(encoding="utf-8"),
                               execution_options={"no_parameters": True})
        assert db.execute(text("""
            SELECT starts_on::text,ends_before::text,classification FROM hr_employment_episodes WHERE id=:id
        """), {"id":legacy}).one() == ("2020-01-01","2021-01-01",None)

    def sessions():
        with Session(engine) as session:
            yield session

    monkeypatch.setitem(app.dependency_overrides, get_db, sessions)
    with Session(engine) as db, db.begin():
        _, headers = actor(db, "hr")
        _, other = account(db, "hr")
        deps = db.execute(text("INSERT INTO departments(name) VALUES ('Race A'),('Race B') RETURNING id")).scalars().all()
        db.execute(text("""
            INSERT INTO hr_scope_grants SELECT e.id,d.id FROM employees e CROSS JOIN departments d
            WHERE e.role='hr'
        """))
        job = db.scalar(text("INSERT INTO job_titles(title) VALUES ('Race title') RETURNING id"))
        second_job = db.scalar(text("INSERT INTO job_titles(title) VALUES ('Race title 2') RETURNING id"))
        pid = db.scalar(text("""
            INSERT INTO hr_personnel(department_id,intake_reference,prospect_name)
            VALUES (:dep,'EMP-RACE','Fictional Race') RETURNING id
        """), {"dep":deps[0]})
        seed_verified_identity(db, pid, decode_access_token(headers["Authorization"].split()[1]))
        day = today(db)
    url = path(pid)
    with TestClient(app) as api:
        def race(endpoint, bodies):
            barrier = Barrier(2)

            def send(pair):
                identity, body = pair
                barrier.wait(timeout=10)
                return api.post(endpoint, headers=identity, json={**body, "version":token(pid,identity,body["version"])})

            with ThreadPoolExecutor(2) as pool:
                results = list(pool.map(send, zip((headers,other), bodies)))
            assert sorted(r.status_code for r in results) == [201,409]
            return next(r.json()["episode_id"] for r in results if r.status_code==201)

        initial = payload(day-timedelta(days=3),deps[0],job,1)
        episode = race(url+"/commence", [initial,initial])
        move = dict(version=2, effective_on=day.isoformat(), department_id=deps[1], job_title_id=job)
        race(f"{url}/{episode}/move", [move,{**move,"job_title_id":second_job}])
        separation = dict(version=3, effective_on=(day+timedelta(days=1)).isoformat(),
                          category="retirement", justification="Fictional duplicate request.")
        race(f"{url}/{episode}/separate", [separation,separation])
        result = api.get(url+"/history?kind=events",headers=headers).json()
        assert [event["operation"] for event in result["records"]] == ["separated","moved","commenced"]
        assert api.get(url,headers=headers).json()["version"] == token(pid,headers,4)
