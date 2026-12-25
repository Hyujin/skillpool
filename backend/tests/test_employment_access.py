"""Strict migration 031 acceptance on independent disposable PostgreSQL databases."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from threading import Barrier

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.orm import Session
from sqlalchemy.exc import DBAPIError

from app.main import app
from app.modules.auth.router import get_db, password_hash
from app.modules import employment_authority
from app.modules.hr import scope
from app.modules.manager.invitations import search_employees, visible_employees
from app.modules.manager.recommendation_repository import load_facts
from app.modules.manager.workforce_calendar import workforce_calendar
from app.modules.performance.eligibility import employment_record, individual_authority
from app.core.security import create_access_token
from tests.test_hr_reporting import reporting_upgrade_database, graph, endpoint, assign, snapshot
from tests.test_hr_employee_numbers import migrate
from tests.test_hr_onboarding import ADMIN, account, pending
from tests.test_hr_employment import seed_verified_identity, payload, path, token


PASSWORD="FictionalAccessPassword123!"


def workforce(db, role, day):
    identity,headers=account(db,role)
    db.execute(text("INSERT INTO employee_employment(employee_id,hire_date) VALUES (:id,:hire)"),
               {"id":identity,"hire":day-timedelta(days=500)})
    return identity,headers


@pytest.fixture
def access_db(reporting_upgrade_database,monkeypatch):
    engine,migrations=reporting_upgrade_database
    migrate(engine,migrations,("029_hr_classification_corrections.sql","030_hr_reporting_assignments.sql",
                               "031_employment_access.sql"))
    def sessions():
        with Session(engine) as db:
            yield db
    monkeypatch.setitem(app.dependency_overrides,get_db,sessions)
    with Session(engine) as db,db.begin():
        hr,people,day=graph(db)
        admin=workforce(db,"admin",day)
        other_admin=workforce(db,"admin",day)
        for person in people:
            db.execute(text("UPDATE employees SET hashed_password=:password WHERE id=:id"),
                       {"id":person[0],"password":password_hash.hash(PASSWORD)})
    with TestClient(app) as api:
        yield engine,api,hr,people,day,admin,other_admin


def login(api,engine,employee):
    with Session(engine) as db:
        email=db.scalar(text("SELECT email FROM employees WHERE id=:id"),{"id":employee})
    return api.post("/auth/login",json={"email":email,"password":PASSWORD})


def access_code(response,code):
    assert response.status_code==403,response.text
    assert response.json()["detail"]["code"]==code


def test_business_midnight_and_existing_jwt(access_db,monkeypatch):
    engine,api,hr,people,day,admin,_=access_db
    subject=people[3]
    issued=login(api,engine,subject[0])
    assert issued.status_code==200,issued.text
    headers={"Authorization":"Bearer "+issued.json()["access_token"]}
    effective=day+timedelta(days=1)
    response=api.post(endpoint(subject).removesuffix("/reporting")+"/separate",headers=hr,json={
        "version":token(subject[1],hr,1),"effective_on":effective.isoformat(),
        "category":"resignation","justification":"Fictional scheduled separation"})
    assert response.status_code==201,response.text
    midnight=datetime.combine(effective,datetime.min.time(),tzinfo=employment_authority.ZoneInfo("Asia/Manila"))
    monkeypatch.setattr(employment_authority,"business_day",lambda _:employment_authority.manila_business_date(
        midnight.astimezone(timezone.utc)-timedelta(microseconds=1)))
    assert login(api,engine,subject[0]).status_code==200
    assert api.get("/auth/me",headers=headers).status_code==200
    for instant in (midnight,midnight+timedelta(microseconds=1)):
        monkeypatch.setattr(employment_authority,"business_day",lambda _,instant=instant:
                            employment_authority.manila_business_date(instant.astimezone(timezone.utc)))
        access_code(login(api,engine,subject[0]),"EMPLOYMENT_INELIGIBLE")
        access_code(api.get("/auth/me",headers=headers),"EMPLOYMENT_INELIGIBLE")
        access_code(api.get("/employees/me/profile",headers=headers),"EMPLOYMENT_INELIGIBLE")
    assert employment_authority.manila_business_date(midnight.astimezone(timezone.utc))==effective


def test_handoff_activation_requires_commencement_for_self_service(access_db, monkeypatch):
    engine, api, hr, people, day, admin, _ = access_db
    with Session(engine) as db, db.begin():
        department, title = db.execute(text("""
            SELECT department_id, job_title_id FROM hr_employment_placements WHERE episode_id=:episode
        """), {"episode": people[3][2]}).one()
        person = db.scalar(text("""
            INSERT INTO hr_personnel(department_id,intake_reference,prospect_name)
            VALUES (:department,'HANDOFF-031','Fictional New Hire') RETURNING id
        """), {"department": department})
        seed_verified_identity(db, person, people[5][0])
    email = "new-hire-031@example.com"
    handoff = pending(api, f"/hr/personnel/{person}/onboarding", hr, email)
    issued = api.post(f"{ADMIN}/{handoff}/provision", headers=admin[1], json={"version": 1})
    assert issued.status_code == 201
    completed = api.get(ADMIN, headers=admin[1], params={"completed": True}).json()["records"]
    assert any(item["id"] == handoff and item["state"] == "linked" for item in completed)
    assert not any(item["id"] == handoff for item in api.get(ADMIN, headers=admin[1]).json()["records"])
    activated = api.post("/auth/activate", json={"token": issued.json()["activation_token"], "password": PASSWORD})
    assert activated.status_code == 204
    credentials = {"email": email, "password": PASSWORD}
    access_code(api.post("/auth/login", json=credentials), "EMPLOYMENT_INELIGIBLE")
    version = api.get(path(person), headers=hr).json()["version"]
    future = day + timedelta(days=2)
    start = api.post(path(person) + "/commence", headers=hr, json=payload(future, department, title, version))
    assert start.status_code == 201, start.text
    onboarding = f"/hr/personnel/{person}/onboarding"
    guidance = api.get(onboarding, headers=hr)
    assert guidance.status_code == 200, guidance.text
    assert guidance.json()["account_status"] == "active"
    assert guidance.json()["access_code"] == "EMPLOYMENT_INELIGIBLE"
    assert guidance.json()["commencement_on"] == future.isoformat()
    assert guidance.json()["scheduled_access_code"] == "ELIGIBLE"
    access_code(api.post("/auth/login", json=credentials), "EMPLOYMENT_INELIGIBLE")
    from app.modules import employment_authority
    from app.modules.hr import scope
    monkeypatch.setattr(employment_authority, "business_day", lambda _db: future)
    monkeypatch.setattr(scope, "today", lambda _db: future)
    signed_in = api.post("/auth/login", json=credentials)
    assert signed_in.status_code == 200
    headers = {"Authorization": "Bearer " + signed_in.json()["access_token"]}
    record = api.get("/employees/me/official-record", headers=headers).json()["record"]
    assert record["employee_number"] and record["verification_status"] == "verified"
    assert api.get(path(person), headers=headers).status_code == 403


def test_precommencement_legacy_and_staffing_visibility(access_db):
    engine, api, _, people, day, _, _ = access_db
    subject = people[3]
    with Session(engine) as db, db.begin():
        waiting, waiting_headers = account(db, "employee")
        db.execute(text("""
            INSERT INTO hr_personnel(department_id,intake_reference,employee_id)
            SELECT department_id,'WAITING-031',:employee FROM hr_personnel WHERE id=:person
        """), {"employee": waiting, "person": subject[1]})
        legacy, legacy_headers = workforce(db, "employee", day)
        db.execute(text("UPDATE hr_employment_episodes SET ends_before=:day WHERE id=:episode"),
                   {"day": day, "episode": subject[2]})
    access_code(api.get("/auth/me", headers=waiting_headers), "EMPLOYMENT_INELIGIBLE")
    access_code(api.get("/auth/me", headers=subject[3]), "EMPLOYMENT_INELIGIBLE")
    assert api.get("/auth/me", headers=legacy_headers).status_code == 200
    with Session(engine) as db:
        invitations = set(db.scalars(visible_employees(db)))
        recommendations = {p["id"] for p in load_facts(db, 0, people[0][0])["people"]}
        for visible in (invitations, recommendations):
            assert {legacy, people[0][0]} <= visible
            assert not {waiting, subject[0]} & visible


def test_current_move_changes_roster_filter_without_changing_assignment(access_db):
    engine, api, hr, people, day, _, _ = access_db
    employee, person, episode, headers = people[3]
    manager = people[0][0]
    end = day + timedelta(days=10)
    with Session(engine) as db, db.begin():
        project = db.scalar(text("""
            INSERT INTO projects(name,source,created_by,start_date,end_date,status)
            VALUES ('Placement test','manager',:owner,:day,:end,'ACTIVE') RETURNING id
        """), {"owner": manager, "day": day, "end": end})
        db.execute(text("""
            INSERT INTO employee_projects(project_id,employee_id,start_date,end_date,allocation_percent,assignment_status,role)
            VALUES (:project,:employee,:day,:end,20,'ACTIVE','Original project role')
        """), {"project": project, "employee": employee, "day": day, "end": end})
        original = snapshot(db, ["employee_projects", "hr_employment_episodes", "employee_employment"])
        dept = db.scalar(text("SELECT department_id FROM hr_personnel WHERE id=:id"), {"id": person})
        title = db.scalar(text("INSERT INTO job_titles(title) VALUES ('Current Engineer') RETURNING id"))
    version = api.get(path(person), headers=hr).json()["version"]
    moved = api.post(f"{path(person)}/{episode}/move", headers=hr, json={
        "version": version, "effective_on": day.isoformat(), "department_id": dept, "job_title_id": title})
    assert moved.status_code == 201, moved.text
    assert api.get("/employees/me/official-record", headers=headers).json()["record"]["job_title"] == "Current Engineer"
    with Session(engine) as db:
        def roster(role):
            return workforce_calendar(db, manager, day, end, "day", 0, "", role, None)["employees"]

        assert not roster("Reporting fixture title")
        row, = roster("Current Engineer")
        assert row["employee_id"] == employee and row["job_title"] == "Current Engineer"
        assert snapshot(db, original.keys()) == original


def test_placement_repair_serializes_and_updates_current_views(access_db):
    engine, api, hr, people, day, admin, _ = access_db
    with Session(engine) as db, db.begin():
        employee, headers = workforce(db, "employee", day)
        department = db.scalar(text("SELECT department_id FROM hr_scope_grants WHERE actor_id=:id"),
                               {"id": people[5][0]})
        title = db.scalar(text("INSERT INTO job_titles(title) VALUES ('Verified role') RETURNING id"))
        legacy = db.scalar(text("INSERT INTO job_titles(title) VALUES ('Legacy role') RETURNING id"))
        db.execute(text("UPDATE employee_employment SET job_title_id=:title WHERE employee_id=:employee"),
                   {"title": legacy, "employee": employee})
        person = db.scalar(text("""
            INSERT INTO hr_personnel(department_id,intake_reference,employee_id)
            VALUES (:dept,'REPAIR-25',:employee) RETURNING id
        """), {"dept": department, "employee": employee})
        start = day - timedelta(days=30)
        episode = db.scalar(text("""
            INSERT INTO hr_employment_episodes(personnel_id,starts_on) VALUES (:person,:start) RETURNING id
        """), {"person": person, "start": start})
        seed_verified_identity(db, person, people[5][0])
        db.execute(text("""
            INSERT INTO hr_employment_placements(episode_id,effective_on,department_id,job_title_id,
                department_name,job_title) VALUES (:episode,:day,:dept,:title,'Future department','Future role')
        """), {"episode": episode, "day": day + timedelta(days=2), "dept": department, "title": legacy})
        db.execute(text("""
            ALTER TABLE hr_historical_corrections ADD CONSTRAINT simulate_audit_rejection
            CHECK (reason <> 'Simulate audit rejection')
        """))
    url = path(person)
    action = f"{url}/{episode}/initial-placement-correction"
    assert api.get(url + "/history", headers=hr).json()["records"][0]["initial_placement_missing"]
    body = {"version": api.get(url, headers=hr).json()["version"], "effective_on": start.isoformat(),
            "department_id": department, "job_title_id": title, "reason": "Verified original signed placement"}
    for unauthorized in (headers, admin[1]):
        assert api.post(action, headers=unauthorized, json=body).status_code == 403
    for invalid in ({"reason": " "}, {"effective_on": day.isoformat()}):
        assert api.post(action, headers=hr, json={**body, **invalid}).status_code == 422
    denied = api.post(action, headers=hr, json={**body, "reason": "Simulate audit rejection"})
    assert denied.status_code == 409
    with Session(engine) as db:
        assert db.scalar(text("SELECT count(*) FROM hr_employment_placements WHERE episode_id=:id"),
                         {"id": episode}) == 1
        assert db.scalar(text("SELECT count(*) FROM hr_historical_corrections")) == 0
    barrier = Barrier(2)

    def repair(_):
        barrier.wait(timeout=10)
        return api.post(action, headers=hr, json=body).status_code

    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(repair, range(2))) == [201, 409]
    summary = api.get(url, headers=hr).json()
    assert summary["episode"]["starts_on"] == start.isoformat()
    assert summary["placement"]["job_title"] == "Verified role"
    assert api.post(action, headers=hr, json={**body, "version": summary["version"]}).status_code == 409
    audit, = api.get(url + "/history?kind=historical_corrections", headers=hr).json()["records"]
    assert audit["kind"] == "placement" and audit["original"]["placement"] is None
    assert audit["corrected"]["placement"]["job_title"] == "Verified role"
    assert api.get("/employees/me/official-record", headers=headers).json()["record"]["job_title"] == "Verified role"
    with Session(engine) as db:
        directory = {row.employee_id: row.job_title for row in search_employees(db, "Fictional")}
        facts = {row["id"]: row["job_title"] for row in load_facts(db, 0, people[0][0])["people"]}
        assert directory[employee] == facts[employee] == "Verified role"
        assert db.scalar(text("SELECT job_title_id FROM employee_employment WHERE employee_id=:id"),
                         {"id": employee}) == legacy


def test_legacy_reporting_edge_excludes_effective_separation(access_db):
    engine, _, _, people, day, _, _ = access_db
    with Session(engine) as db:
        legacy, _ = workforce(db, "employee", day)
        db.execute(text("""
            UPDATE employee_employment SET reporting_manager_id=:manager, separation_date=:day
            WHERE employee_id=:subject
        """), {"manager": people[0][0], "day": day, "subject": legacy})
        interval = db.scalar(text("""
            SELECT valid_during FROM hr_reporting_graph_edges WHERE subject_id=:subject
        """), {"subject": legacy})
        assert day - timedelta(days=1) in interval
        assert day not in interval


def test_role_independent_classification_and_technical_authorization(access_db):
    engine,api,hr,people,day,admin,_=access_db
    with Session(engine) as db,db.begin():
        unknown,unknown_headers=account(db,"admin")
        former=[]
        for role in ("admin","hr","manager","employee"):
            identity,headers=workforce(db,role,day)
            db.execute(text("UPDATE employee_employment SET separation_date=:day WHERE employee_id=:id"),
                       {"id":identity,"day":day})
            former.append((identity,headers))
    access_code(api.get("/auth/me",headers=unknown_headers),"ACCOUNT_CLASSIFICATION_REQUIRED")
    for identity,headers in former:
        access_code(api.get("/auth/me",headers=headers),"EMPLOYMENT_INELIGIBLE")
        assert api.post(f"/administration/accounts/{identity}/technical-authorization",headers=admin[1],
                        json={"confirm":True,"reason":"Invalid workforce exemption"}).status_code==409
    denied=api.post(f"/administration/accounts/{unknown}/technical-authorization",headers=hr,
                    json={"confirm":True,"reason":"Unauthorized"})
    assert denied.status_code==403
    spoof=api.post(f"/administration/accounts/{unknown}/technical-authorization",headers=unknown_headers,
                   json={"confirm":True,"reason":"Self exemption"})
    assert spoof.status_code==403
    approved=api.post(f"/administration/accounts/{unknown}/technical-authorization",headers=admin[1],
                      json={"confirm":True,"reason":"Verified exclusive technical account"})
    assert approved.status_code==201,approved.text
    assert api.get("/administration/accounts",headers=unknown_headers).status_code==200
    with Session(engine) as db,db.begin():
        db.execute(text("INSERT INTO employee_employment(employee_id,hire_date,separation_date) VALUES (:id,:hire,:end)"),
                   {"id":unknown,"hire":day-timedelta(days=10),"end":day})
    access_code(api.get("/auth/me",headers=unknown_headers),"EMPLOYMENT_INELIGIBLE")


def prepare_rehire(engine,api,hr,subject,day,*,disabled=False):
    with Session(engine) as db,db.begin():
        actor=db.scalar(text("SELECT actor_id FROM hr_scope_grants LIMIT 1"))
        seed_verified_identity(db,subject[1],actor)
        number=db.scalar(text("SELECT hr_issue_employee_number(:person,:episode,:actor)"),
                         {"person":subject[1],"episode":subject[2],"actor":actor})
        placement=db.execute(text("SELECT department_id,job_title_id FROM hr_employment_placements WHERE episode_id=:id"),
                             {"id":subject[2]}).one()
        db.execute(text("UPDATE hr_employment_episodes SET ends_before=:end WHERE id=:id"),
                   {"end":day-timedelta(days=3),"id":subject[2]})
        if disabled:
            db.execute(text("UPDATE employees SET is_active=false WHERE id=:id"),{"id":subject[0]})
    result=api.post(path(subject[1])+"/rehire",headers=hr,
                    json=payload(day-timedelta(days=2),placement.department_id,placement.job_title_id,token(subject[1],hr,1)))
    assert result.status_code==201,result.text
    return result.json()["episode_id"],number


def reactivation_terms(api,admin,employee,*,restore=False):
    detail=api.get(f"/administration/accounts/{employee}/employment-access",headers=admin[1])
    assert detail.status_code==200,detail.text
    access=detail.json()
    return {"confirm":True,"reason":"Verified independent authorization","episode_id":access["episode_id"],
            "employment_version":access["employment_version"],"restore_account_activity":restore}


def test_episode_reactivation_and_old_token_rejected(access_db):
    engine,api,hr,people,day,admin,_=access_db
    subject=people[3]
    old=login(api,engine,subject[0]).json()["access_token"]
    episode,number=prepare_rehire(engine,api,hr,subject,day,disabled=True)
    access_code(api.get("/auth/me",headers={"Authorization":"Bearer "+old}),"ACCOUNT_INACTIVE")
    terms=reactivation_terms(api,admin,subject[0])
    assert api.post(f"/administration/accounts/{subject[0]}/reactivation",headers=hr,json=terms).status_code==403
    assert api.post(f"/administration/accounts/{subject[0]}/reactivation",headers=admin[1],json=terms).status_code==409
    terms["restore_account_activity"]=True
    invalid={**terms,"episode_id":subject[2]}
    assert api.post(f"/administration/accounts/{subject[0]}/reactivation",headers=admin[1],json=invalid).status_code==409
    result=api.post(f"/administration/accounts/{subject[0]}/reactivation",headers=admin[1],json=terms)
    assert result.status_code==201,result.text
    assert result.json()["episode_id"]==episode
    access_code(api.get("/auth/me",headers={"Authorization":"Bearer "+old}),"EMPLOYMENT_SESSION_EXPIRED")
    assert login(api,engine,subject[0]).status_code==200
    assert api.post(f"/administration/accounts/{subject[0]}/reactivation",headers=admin[1],json=terms).status_code==409
    with Session(engine) as db:
        assert db.scalar(text("SELECT upper(number_key) FROM hr_employee_number_claims WHERE personnel_id=:id"),{"id":subject[1]})==number
        assert db.scalar(text("SELECT count(*) FROM hr_episode_access_authorizations WHERE employee_id=:id"),{"id":subject[0]})==1
        assert db.scalar(text("SELECT count(*) FROM hr_employment_episodes WHERE personnel_id=:id"),{"id":subject[1]})==2
    current=login(api,engine,subject[0]).json()["access_token"]
    summary=api.get(path(subject[1]),headers=hr).json()
    assert api.post(f"{path(subject[1])}/{episode}/separate",headers=hr,json={
        "version":summary["version"],"effective_on":day.isoformat(),"category":"resignation",
        "justification":"Second fictional separation"}).status_code==201
    with Session(engine) as db:
        placement=db.execute(text("SELECT department_id,job_title_id FROM hr_employment_placements WHERE episode_id=:id"),
                             {"id":episode}).one()
    summary=api.get(path(subject[1]),headers=hr).json()
    again=api.post(path(subject[1])+"/rehire",headers=hr,json=payload(day,placement.department_id,
                   placement.job_title_id,summary["version"]))
    assert again.status_code==201,again.text
    assert again.json()["episode_id"]!=episode
    access_code(api.get("/auth/me",headers={"Authorization":"Bearer "+current}),"REACTIVATION_REQUIRED")


def test_concurrent_reactivation_and_separation(access_db):
    engine,api,hr,people,day,admin,other_admin=access_db
    subject=people[3]
    episode,_=prepare_rehire(engine,api,hr,subject,day)
    access_code(login(api,engine,subject[0]),"REACTIVATION_REQUIRED")
    terms=reactivation_terms(api,admin,subject[0])
    barrier=Barrier(2)
    def reactivate(actor):
        barrier.wait(timeout=10)
        return api.post(f"/administration/accounts/{subject[0]}/reactivation",headers=actor[1],json=terms).status_code
    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(reactivate,(admin,other_admin)))==[201,409]
    second=people[0]
    second_episode,_=prepare_rehire(engine,api,hr,second,day)
    terms=reactivation_terms(api,admin,second[0])
    barrier=Barrier(2)
    def authorize():
        barrier.wait(timeout=10)
        return api.post(f"/administration/accounts/{second[0]}/reactivation",headers=admin[1],json=terms).status_code
    def separate():
        barrier.wait(timeout=10)
        return api.post(f"{path(second[1])}/{second_episode}/separate",headers=hr,json={
            "version":token(second[1],hr,terms["employment_version"]),"effective_on":day.isoformat(),
            "category":"resignation","justification":"Concurrent fictional separation"}).status_code
    with ThreadPoolExecutor(2) as pool:
        a,b=pool.submit(authorize),pool.submit(separate)
        assert sorted([a.result(),b.result()])==[201,409]
    with Session(engine) as db:
        assert db.scalar(text("SELECT count(*) FROM hr_episode_access_authorizations WHERE episode_id=:id"),{"id":episode})==1


def test_concurrent_reactivation_and_administrative_disable(access_db):
    engine,api,hr,people,day,admin,_=access_db
    subject=people[3]
    prepare_rehire(engine,api,hr,subject,day)
    terms=reactivation_terms(api,admin,subject[0])
    barrier=Barrier(2)
    def authorize():
        barrier.wait(timeout=10)
        return api.post(f"/administration/accounts/{subject[0]}/reactivation",headers=admin[1],json=terms).status_code
    def disable():
        barrier.wait(timeout=10)
        with Session(engine) as db,db.begin():
            db.execute(text("UPDATE employees SET is_active=false WHERE id=:id"),{"id":subject[0]})
    with ThreadPoolExecutor(2) as pool:
        first,second=pool.submit(authorize),pool.submit(disable)
        assert first.result() in (201,409)
        second.result()
    access_code(login(api,engine,subject[0]),"ACCOUNT_INACTIVE")


def test_reactivation_rollback_if_audit_rejected(access_db):
    engine,api,hr,people,day,admin,_=access_db
    subject=people[3]
    episode,_=prepare_rehire(engine,api,hr,subject,day,disabled=True)
    terms=reactivation_terms(api,admin,subject[0],restore=True)
    with Session(engine) as db,db.begin():
        db.execute(text("""CREATE FUNCTION refuse_authorization() RETURNS trigger LANGUAGE plpgsql
            AS $$BEGIN RAISE EXCEPTION 'injected authorization failure'; END$$;
            CREATE TRIGGER refuse_authorization BEFORE INSERT ON hr_episode_access_authorizations
            FOR EACH ROW EXECUTE FUNCTION refuse_authorization();"""))
    with pytest.raises(DBAPIError,match="injected authorization failure"):
        api.post(f"/administration/accounts/{subject[0]}/reactivation",headers=admin[1],json=terms)
    with Session(engine) as db:
        assert not db.scalar(text("SELECT is_active FROM employees WHERE id=:id"),{"id":subject[0]})
        assert db.scalar(text("SELECT count(*) FROM hr_episode_access_authorizations WHERE episode_id=:id"),{"id":episode})==0
        assert db.scalar(text("SELECT employment_version FROM hr_personnel WHERE id=:id"),{"id":subject[1]})==terms["employment_version"]


def test_reporting_dependency_resolution_and_history(access_db):
    engine,api,hr,people,day,_,_=access_db
    a,b,c,subject,_,_=people
    assign(api,hr,subject,a,day)
    assign(api,hr,b,a,day+timedelta(days=2))
    end=day+timedelta(days=1)
    url=endpoint(a).removesuffix("/reporting")
    result=api.get(url+"/separation-dependencies",headers=hr,params={"effective_on":end.isoformat()})
    assert result.status_code==200,result.text
    assert result.json()["blocked"] and len(result.json()["dependencies"])==2
    terms={"version":token(a[1],hr,1),"effective_on":end.isoformat(),"category":"resignation","justification":"Fictional separation"}
    blocked=api.post(url+"/separate",headers=hr,json=terms)
    assert blocked.status_code==409 and blocked.json()["detail"]["code"]=="REPORTING_DEPENDENCIES"
    for target,effective in ((subject,end),(b,day+timedelta(days=2))):
        data=api.get(endpoint(target),headers=hr).json()
        assignment=data["records"][0]["id"]
        ended=api.post(endpoint(target)+f"/{assignment}/end",headers=hr,json={
            "version":data["version"],"effective_on":effective.isoformat(),"reason":"Resolved departing manager"})
        assert ended.status_code==201,ended.text
    assert api.post(url+"/separate",headers=hr,json=terms).status_code==201
    with Session(engine) as db:
        assert db.scalar(text("SELECT count(*) FROM hr_employment_reporting_assignments"))==2
        assert db.scalar(text("SELECT count(*) FROM hr_reporting_assignment_ends"))==2
        assert employment_authority.EmploymentAuthority(db,subject[0]).reporting_manager(day)==a[0]
        assert employment_authority.EmploymentAuthority(db,subject[0]).reporting_manager(end) is None
        assert employment_authority.EmploymentAuthority(db,subject[0]).official_reporting_defined(end)
        record = employment_record(db, subject[0], reconciled=True)
        assert individual_authority(db, record, "employee", day) == (a[0], "reporting_manager")
        assert individual_authority(db, record, "employee", end) == (None, "reporting_manager")


def test_upgrade_preserves_original_records_and_no_implicit_classification(reporting_upgrade_database):
    engine,migrations=reporting_upgrade_database
    from sqlalchemy import inspect
    with Session(engine) as db,db.begin():
        graph(db)
        account(db,"admin")
        tables=inspect(db.connection()).get_table_names(schema="public")
        original=snapshot(db,tables)
    migrate(engine,migrations,("029_hr_classification_corrections.sql","030_hr_reporting_assignments.sql",
                               "031_employment_access.sql"))
    # Versioned DDL must reject a duplicate installation without partial changes.
    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as connection:
        with pytest.raises(DBAPIError) as duplicate:
            connection.exec_driver_sql((migrations / "031_employment_access.sql").read_text(encoding="utf-8"),
                                       execution_options={"no_parameters": True})
        connection.exec_driver_sql("ROLLBACK")
        assert duplicate.value.orig.sqlstate == "42P07"
    with Session(engine) as db:
        assert snapshot(db,tables)==original
        assert db.scalar(text("SELECT count(*) FROM account_technical_authorizations"))==0
        assert db.scalar(text("SELECT count(*) FROM hr_episode_access_authorizations"))==0
        assert db.scalar(text("SELECT count(*) FROM hr_reporting_assignment_ends"))==0


def test_migration_failure_rolls_back_inconsistent_legacy_reporting(reporting_upgrade_database):
    engine,migrations=reporting_upgrade_database
    migrate(engine,migrations,("029_hr_classification_corrections.sql","030_hr_reporting_assignments.sql"))
    with Session(engine) as db,db.begin():
        _,people,day=graph(db)
        subject=people[3]
        actor=people[5][0]
        dept=db.scalar(text("SELECT department_id FROM hr_personnel WHERE id=:id"),{"id":subject[1]})
        manager,_=account(db,"manager")
        db.execute(text("INSERT INTO employee_employment(employee_id,hire_date,separation_date,department_id) VALUES (:id,:start,:end,:dept)"),
                   {"id":manager,"start":day-timedelta(days=10),"end":day+timedelta(days=3),"dept":dept})
        db.execute(text("UPDATE hr_employment_episodes SET ends_before=:end WHERE id=:id"),
                   {"end":day+timedelta(days=4),"id":subject[2]})
        db.execute(text("""
            INSERT INTO hr_employment_reporting_assignments(episode_id,reporting_manager_id,effective_on,
              subject_department_id,manager_department_id,recorded_by,reason,employment_version)
            VALUES (:episode,:manager,:day,:dept,:dept,:actor,'Existing inclusive legacy boundary',1)
        """),{"episode":subject[2],"manager":manager,"day":day,"dept":dept,"actor":actor})
        original=snapshot(db,["hr_employment_episodes","hr_employment_reporting_assignments","employee_employment"])
    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as connection:
        with pytest.raises(DBAPIError,match="Existing reporting relationships need review"):
            connection.exec_driver_sql((migrations/"031_employment_access.sql").read_text(encoding="utf-8"),
                                       execution_options={"no_parameters":True})
        connection.exec_driver_sql("ROLLBACK")
    with Session(engine) as db:
        assert db.scalar(text("SELECT to_regclass('public.account_technical_authorizations')")) is None
        assert snapshot(db,original.keys())==original


def test_concurrent_rehire_cannot_use_prior_episode_authorization(access_db):
    engine,api,hr,people,day,admin,_=access_db
    subject=people[3]
    with Session(engine) as db,db.begin():
        seed_verified_identity(db,subject[1],people[5][0])
        placement=db.execute(text("SELECT department_id,job_title_id FROM hr_employment_placements WHERE episode_id=:id"),
                             {"id":subject[2]}).one()
        db.execute(text("UPDATE hr_employment_episodes SET ends_before=:end WHERE id=:id"),
                   {"end":day-timedelta(days=1),"id":subject[2]})
    barrier=Barrier(2)
    def rehire():
        barrier.wait(timeout=10)
        return api.post(path(subject[1])+"/rehire",headers=hr,json=payload(day,placement.department_id,
                        placement.job_title_id,token(subject[1],hr,1))).status_code
    def stale_authorization():
        barrier.wait(timeout=10)
        return api.post(f"/administration/accounts/{subject[0]}/reactivation",headers=admin[1],json={
            "confirm":True,"reason":"Stale episode","episode_id":subject[2],"employment_version":1,
            "restore_account_activity":False}).status_code
    with ThreadPoolExecutor(2) as pool:
        first,second=pool.submit(rehire),pool.submit(stale_authorization)
        assert (first.result(),second.result())==(201,409)
    access_code(login(api,engine,subject[0]),"REACTIVATION_REQUIRED")
