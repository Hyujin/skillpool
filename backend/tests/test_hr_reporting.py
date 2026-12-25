"""Reporting authority, effective dates and graph constraints on PostgreSQL."""

from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
import os
from pathlib import Path
from threading import Barrier
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.main import app
from app.shared.models import Base
from app.modules.auth.router import get_db
from app.modules.employment_authority import EmploymentAuthority
from app.modules.hr.scope import today
from app.modules.performance.eligibility import employment_record, individual_authority
from tests.test_hr_employee_numbers import migrate
from tests.test_hr_employment import token
from tests.test_hr_onboarding import account, onboarding_database
from tests.test_performance import assessment, set_business_clock
from app.modules.performance.fiscal import current_fiscal_quarter, fiscal_quarter


def graph(db):
    hr, headers = account(db, "hr")
    scoped, other = db.execute(text("""
        INSERT INTO departments(name) VALUES ('Reporting scoped'),('Reporting restricted') RETURNING id
    """)).scalars().all()
    db.execute(text("INSERT INTO hr_scope_grants VALUES (:hr,:dept)"), {"hr":hr,"dept":scoped})
    title = db.scalar(text("INSERT INTO job_titles(title) VALUES ('Reporting fixture title') RETURNING id"))
    day = today(db)
    people = []
    for index, role in enumerate(("manager", "manager", "manager", "employee", "manager", "hr")):
        employee, login = account(db,role) if index != 5 else (hr,headers)
        department = other if index == 4 else scoped
        person = db.scalar(text("""
            INSERT INTO hr_personnel(department_id,intake_reference,employee_id)
            VALUES (:dep,:ref,:employee) RETURNING id
        """), {"dep":department,"ref":f"REPORT-{index}","employee":employee})
        episode = db.scalar(text("""
            INSERT INTO hr_employment_episodes(personnel_id,starts_on,classification)
            VALUES (:person,:day,'REGULAR') RETURNING id
        """), {"person":person,"day":day-timedelta(days=400)})
        db.execute(text("""
            INSERT INTO hr_employment_placements(episode_id,effective_on,department_id,job_title_id,department_name,job_title)
            VALUES (:episode,:day,:dep,:title,'Reporting department','Reporting fixture title')
        """), {"episode":episode,"day":day-timedelta(days=400),"dep":department,"title":title})
        db.execute(text("""
            INSERT INTO hr_employment_reconciliations(personnel_id,episode_id,actor_id,employment_version)
            VALUES (:person,:episode,:actor,1)
        """), {"person":person,"episode":episode,"actor":hr})
        db.execute(text("""
            INSERT INTO employee_employment(employee_id,hire_date,department_id)
            VALUES (:employee,:day,:dep)
        """), {"employee":employee,"day":day-timedelta(days=400),"dep":department})
        people.append((employee,person,episode,login))
    return headers, people, day


def endpoint(person):
    return f"/hr/personnel/{person[1]}/employment/{person[2]}/reporting"


def body(person, manager, day, headers, version=1):
    return {"reporting_manager_id":manager[0], "effective_on":day.isoformat(),
            "reason":"Verified fictional reporting decision", "version":token(person[1],headers,version)}


def assign(client, headers, person, manager, day, version=1, expected=201):
    response = client.post(endpoint(person),headers=headers,json=body(person,manager,day,headers,version))
    assert response.status_code==expected,response.text
    return response.json()


@pytest.fixture
def reporting_upgrade_database(test_database):
    if os.getenv("TEST_DISPOSABLE_POSTGRES") != "1":
        pytest.skip("Requires disposable PostgreSQL and independent connections")
    assert test_database.url.database=="teyvatcore_test" and test_database.url.port not in (5432,5433)
    name="teyvatcore_reporting_"+uuid4().hex
    with test_database.connect().execution_options(isolation_level="AUTOCOMMIT") as control:
        control.exec_driver_sql(f'CREATE DATABASE "{name}"')
    engine=create_engine(test_database.url.set(database=name))
    migrations=Path(__file__).resolve().parents[1]/"migrations"
    try:
        Base.metadata.create_all(engine)
        migrate(engine,migrations,tuple(file.name for file in sorted(migrations.glob("*.sql"))
                                        if 2<=int(file.name[:3])<=28))
        yield engine,migrations
    finally:
        engine.dispose()
        with test_database.connect().execution_options(isolation_level="AUTOCOMMIT") as control:
            control.exec_driver_sql(f'DROP DATABASE "{name}"')


def snapshot(db, tables):
    return {name:db.scalar(text(f"""
        SELECT coalesce(jsonb_agg(to_jsonb(entry) ORDER BY to_jsonb(entry)::text),'[]'::jsonb)
        FROM public.{db.bind.dialect.identifier_preparer.quote(name)} entry
    """)) for name in tables}


def test_reporting_scope_history_dates_and_immutability(client, db_session):
    headers, people, day = graph(db_session)
    first, second, third, subject, hidden, self_actor = people
    for actor in (first,subject):
        assert client.get(endpoint(subject),headers=actor[3]).status_code==403
        assert client.post(endpoint(subject),headers=actor[3],json=body(subject,first,day,actor[3])).status_code==403
    _, outsider=account(db_session,"hr")
    assert client.get(endpoint(subject),headers=outsider).status_code==404
    assert client.post(endpoint(subject),headers=outsider,json=body(subject,first,day,outsider)).status_code==404
    assign(client,headers,self_actor,first,day,expected=403)
    assign(client,headers,subject,hidden,day,expected=404)
    assign(client,headers,subject,subject,day,expected=422)
    assign(client,headers,subject,first,day-timedelta(days=1),expected=422)
    assign(client,headers,subject,first,day)
    assign(client,headers,subject,second,day,2,expected=409)
    assign(client,headers,subject,second,day+timedelta(days=2),1,expected=409)
    assign(client,headers,subject,second,day+timedelta(days=2),2)
    authority=EmploymentAuthority(db_session,subject[0])
    assert authority.reporting_manager(day-timedelta(days=1)) is None
    assert authority.reporting_manager(day)==first[0]
    assert authority.reporting_manager(day+timedelta(days=2))==second[0]
    result=client.get(endpoint(subject),headers=headers)
    assert result.status_code==200,result.text
    page=result.json()
    assert page["current"]["reporting_manager_id"]==first[0]
    assert [r["reporting_manager_id"] for r in page["records"]]==[second[0],first[0]]
    assert page["records"][1]["ends_before"]==(day+timedelta(days=2)).isoformat()
    assert hidden[0] not in {r["id"] for r in page["managers"]}
    with pytest.raises(DBAPIError,match="append-only"), db_session.begin_nested():
        db_session.execute(text("UPDATE hr_employment_reporting_assignments SET reason='changed' WHERE episode_id=:ep"),{"ep":subject[2]})
    dept=db_session.scalar(text("SELECT department_id FROM hr_personnel WHERE id=:id"),{"id":hidden[1]})
    actor=self_actor[0]
    db_session.execute(text("INSERT INTO hr_scope_grants VALUES (:actor,:department)"),{"actor":actor,"department":dept})
    assign(client,headers,subject,hidden,day+timedelta(days=3),3)
    db_session.execute(text("DELETE FROM hr_scope_grants WHERE actor_id=:actor AND department_id=:department"),
                       {"actor":actor,"department":dept})
    assert not client.get(endpoint(subject),headers=headers).json()["can_assign"]
    assign(client,headers,subject,third,day+timedelta(days=4),4,expected=404)


def test_cycle_separation_and_reporting_manager_authority(client, db_session):
    headers, people, day=graph(db_session)
    a,b,c,subject,_,_=people
    assign(client,headers,a,b,day)
    assign(client,headers,b,c,day)
    assign(client,headers,c,a,day,expected=409)
    assign(client,headers,subject,a,day)
    # Separation cannot invalidate an open reporting interval.
    response=client.post(endpoint(a).removesuffix("/reporting")+"/separate",headers=headers,json={
        "version":token(a[1],headers,2),"effective_on":(day+timedelta(days=1)).isoformat(),
        "category":"resignation","justification":"Fictional separation"})
    assert response.status_code==409,response.text
    assert db_session.scalar(text("SELECT ends_before FROM hr_employment_episodes WHERE id=:id"),{"id":a[2]}) is None
    assign(client,headers,subject,c,day+timedelta(days=1),2)
    # An invalid manager cannot be selected, including an ordinary employee.
    assign(client,headers,c,subject,day,expected=422)
    # The employee's legacy fallback remains applicable only before the official date.
    db_session.execute(text("UPDATE employee_employment SET reporting_manager_id=:id WHERE employee_id=:subject"),
                       {"id":b[0],"subject":subject[0]})
    record=employment_record(db_session,subject[0],reconciled=True)
    assert individual_authority(db_session,record,"employee",day-timedelta(days=1))==(b[0],"reporting_manager")
    assert individual_authority(db_session,record,"employee",day)==(a[0],"reporting_manager")
    assert individual_authority(db_session,record,"employee",day+timedelta(days=1))==(c[0],"reporting_manager")
    admin,_=account(db_session,"admin")
    db_session.execute(text("INSERT INTO ppr_individual_reviewers(subject_id,reviewer_id,designated_by) VALUES (:subject,:id,:admin)"),
                       {"subject":subject[0],"id":b[0],"admin":admin})
    record=employment_record(db_session,subject[0],reconciled=True)
    assert individual_authority(db_session,record,"employee",day+timedelta(days=1))==(b[0],"designated_reviewer")
    db_session.execute(text("UPDATE employees SET is_active=false WHERE id=:id"),{"id":b[0]})
    assert individual_authority(db_session,record,"employee",day+timedelta(days=1))==(c[0],"reporting_manager")
    db_session.execute(text("UPDATE employees SET is_active=false WHERE id=:id"),{"id":c[0]})
    assert individual_authority(db_session,record,"employee",day+timedelta(days=1))[0] is None


def test_reporting_manager_legacy_eligibility_and_authoritative_scope(client, db_session):
    headers, people, day=graph(db_session)
    _,_,_,subject,_,self_actor=people
    dept=db_session.scalar(text("SELECT department_id FROM hr_personnel WHERE id=:id"),{"id":subject[1]})
    manager,_=account(db_session,"manager")
    db_session.execute(text("""
        INSERT INTO employee_employment(employee_id,hire_date,separation_date,department_id)
        VALUES (:id,:hire,:end,:dept)
    """),{"id":manager,"hire":day-timedelta(days=30),"end":day+timedelta(days=30),"dept":dept})
    assign(client,headers,subject,(manager,),day,expected=422)
    db_session.execute(text("UPDATE employee_employment SET separation_date=NULL WHERE employee_id=:id"),{"id":manager})
    assign(client,headers,subject,(manager,),day)
    orphan,_=account(db_session,"manager")
    db_session.execute(text("INSERT INTO employee_employment(employee_id,hire_date,department_id) VALUES (:id,:day,:dept)"),
                       {"id":orphan,"day":day-timedelta(days=10),"dept":dept})
    personnel=db_session.scalar(text("""
        INSERT INTO hr_personnel(department_id,intake_reference,employee_id)
        VALUES (:dept,'REPORT-MISSING-PLACEMENT',:employee) RETURNING id
    """),{"dept":dept,"employee":orphan})
    episode=db_session.scalar(text("""
        INSERT INTO hr_employment_episodes(personnel_id,starts_on,classification)
        VALUES (:person,:day,'REGULAR') RETURNING id
    """),{"person":personnel,"day":day-timedelta(days=10)})
    db_session.execute(text("""
        INSERT INTO hr_employment_reconciliations(personnel_id,episode_id,actor_id,employment_version)
        VALUES (:person,:episode,:actor,1)
    """),{"person":personnel,"episode":episode,"actor":self_actor[0]})
    assign(client,headers,subject,(orphan,),day+timedelta(days=1),2,expected=404)


def test_ppr_uses_period_end_and_keeps_existing_evaluation_provenance(client, db_session, monkeypatch):
    headers, people, day=graph(db_session)
    a,b,c,subject,_,_=people
    # Use the next fiscal period so both prospective changes precede its end.
    y,q=current_fiscal_quarter(day)
    if q==4:
        y,q=y+1,1
    else:
        q+=1
    start,end=fiscal_quarter(y,q)
    set_business_clock(monkeypatch,lambda:start)
    assign(client,headers,subject,a,day)
    assign(client,headers,subject,b,start+timedelta(days=1),2)
    response=client.post("/performance",headers=subject[3],json={
        "track":"employee","year":y,"quarter":q,"calendar":"fiscal"})
    assert response.status_code==201,response.text
    item=response.json()["id"]
    stored=db_session.execute(text("""
        SELECT reviewer_id,period_end FROM ppr_evaluations WHERE id=:id
    """),{"id":item}).one()
    assert stored==(b[0],end)
    assert db_session.scalar(text("""
        SELECT (details->>'reporting_assignment_id')::integer FROM ppr_audit_events
        WHERE evaluation_id=:id AND action='created'
    """),{"id":item})==EmploymentAuthority(db_session,subject[0]).reporting_assignment(end).id
    before=db_session.scalar(text("SELECT to_jsonb(e) FROM ppr_evaluations e WHERE id=:id"),{"id":item})
    assign(client,headers,subject,c,start+timedelta(days=2),3)
    separated=client.post(endpoint(b).removesuffix("/reporting")+"/separate",headers=headers,json={
        "version":token(b[1],headers,1),"effective_on":(start+timedelta(days=3)).isoformat(),
        "category":"resignation","justification":"Fictional separation"})
    assert separated.status_code==201,separated.text
    detail=client.get(f"/performance/{item}",headers=subject[3]).json()
    blocked=client.post(f"/performance/{item}/actions",headers=subject[3],json={
        "action":"submit","version":1,"assessment":assessment(detail)})
    assert blocked.status_code==409 and "no longer eligible" in blocked.json()["detail"]
    assert db_session.scalar(text("SELECT to_jsonb(e) FROM ppr_evaluations e WHERE id=:id"),{"id":item})==before
    old=db_session.scalar(text("""
        INSERT INTO ppr_evaluations(track,subject_id,subject_name,reviewer_id,reviewer_authority,
            period_key,period_start,period_end,template_version,status,finalized_at,final_score,final_decision)
        VALUES ('employee',:subject,'Fictional subject',:reviewer,'reporting_manager',
                'prior-review',:start,:end,1,'FINALIZED_LOCKED',now(),4,'Preserved final decision') RETURNING id
    """),{"subject":subject[0],"reviewer":a[0],"start":day-timedelta(days=30),"end":day-timedelta(days=1)})
    final=db_session.scalar(text("SELECT to_jsonb(e) FROM ppr_evaluations e WHERE id=:id"),{"id":old})
    assign(client,headers,subject,a,end+timedelta(days=2),4)
    assert db_session.scalar(text("SELECT to_jsonb(e) FROM ppr_evaluations e WHERE id=:id"),{"id":old})==final


def test_reporting_upgrade_and_concurrent_graph_updates(reporting_upgrade_database, monkeypatch):
    engine, migrations=reporting_upgrade_database
    with Session(engine) as db, db.begin():
        headers, people, day=graph(db)
        reviewer, second_headers=account(db,"hr")
        db.execute(text("""
            INSERT INTO hr_scope_grants SELECT :reviewer,department_id FROM hr_scope_grants
            WHERE actor_id=(SELECT actor_id FROM hr_employment_reconciliations LIMIT 1)
        """),{"reviewer":reviewer})
        original_tables=inspect(db.connection()).get_table_names(schema="public")
        before=snapshot(db,original_tables)
    migrate(engine,migrations,("029_hr_classification_corrections.sql","030_hr_reporting_assignments.sql"))
    # The versioned migration runner is one-shot; a duplicate application fails
    # and its transaction rolls back, preserving the already installed schema.
    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as connection:
        with pytest.raises(DBAPIError):
            connection.exec_driver_sql((migrations/"030_hr_reporting_assignments.sql").read_text(encoding="utf-8"),
                                       execution_options={"no_parameters":True})
        connection.exec_driver_sql("ROLLBACK")
    with Session(engine) as db:
        assert snapshot(db,original_tables)==before
        assert db.scalar(text("SELECT count(*) FROM hr_employment_reporting_assignments"))==0
        assert db.scalar(text("SELECT to_regclass('public.hr_reporting_manager_history') IS NOT NULL"))
        assert db.scalar(text("""
            SELECT count(*) FROM pg_constraint
            WHERE conrelid='public.hr_employment_reporting_assignments'::regclass AND convalidated
        """)) >= 8
    def sessions():
        with Session(engine) as db:
            yield db
    monkeypatch.setitem(app.dependency_overrides,get_db,sessions)
    a,b,c,subject,_,_=people
    with TestClient(app) as api:
        def race(pairs):
            barrier=Barrier(len(pairs))
            def run(pair):
                person,manager,version,actor_headers=pair
                barrier.wait(timeout=10)
                return api.post(endpoint(person),headers=actor_headers,json=body(person,manager,day,actor_headers,version)).status_code
            with ThreadPoolExecutor(len(pairs)) as pool:
                return sorted(pool.map(run,pairs))
        assert race([(subject,a,1,headers),(subject,b,1,second_headers)])==[201,409]
        assert race([(a,b,1,headers),(b,c,1,second_headers),(c,a,1,headers)])==[201,201,409]
    with Session(engine) as db:
        assert db.scalar(text("SELECT count(*) FROM hr_employment_reporting_assignments"))==3
        assert db.scalar(text("SELECT count(DISTINCT episode_id) FROM hr_employment_reporting_assignments"))==3


def test_concurrent_reporting_and_manager_separation(onboarding_database, monkeypatch):
    engine, source=onboarding_database
    migrate(engine,source.parent,tuple(file.name for file in sorted(source.parent.glob("*.sql"))
                                      if 18<=int(file.name[:3])<=30))
    with Session(engine) as db, db.begin():
        headers, people, day=graph(db)
        reviewer, second_headers=account(db,"hr")
        db.execute(text("""
            INSERT INTO hr_scope_grants SELECT :reviewer,department_id FROM hr_scope_grants
            WHERE actor_id=(SELECT actor_id FROM hr_employment_reconciliations LIMIT 1)
        """),{"reviewer":reviewer})
    def sessions():
        with Session(engine) as db:
            yield db
    monkeypatch.setitem(app.dependency_overrides,get_db,sessions)
    a,b,c,subject,_,_=people
    with TestClient(app) as api, ThreadPoolExecutor(2) as pool:
        barrier=Barrier(2)
        def report():
            barrier.wait(timeout=10)
            return api.post(endpoint(subject),headers=headers,
                            json=body(subject,a,day+timedelta(days=2),headers)).status_code
        def separate():
            barrier.wait(timeout=10)
            return api.post(endpoint(a).removesuffix("/reporting")+"/separate",headers=second_headers,json={
                "version":token(a[1],second_headers,1),"effective_on":(day+timedelta(days=1)).isoformat(),
                "category":"resignation","justification":"Fictional separation"}).status_code
        one,two=pool.submit(report),pool.submit(separate)
        # If separation wins, the manager may lack a visible effective placement
        # or fail the interval eligibility check. Neither ordering leaves an invalid edge.
        assert (one.result(),two.result()) in {(201,409),(422,201),(404,201)}
        reciprocal=Barrier(2)
        def reciprocal_report(person,manager,actor_headers):
            reciprocal.wait(timeout=10)
            return api.post(endpoint(person),headers=actor_headers,
                            json=body(person,manager,day,actor_headers)).status_code
        left=pool.submit(reciprocal_report,b,c,headers)
        right=pool.submit(reciprocal_report,c,b,second_headers)
        assert sorted([left.result(),right.result()])==[201,409]
    with Session(engine) as db:
        ended=db.scalar(text("SELECT ends_before FROM hr_employment_episodes WHERE id=:id"),{"id":a[2]})
        count=db.scalar(text("SELECT count(*) FROM hr_employment_reporting_assignments WHERE episode_id=:id"),{"id":subject[2]})
        assert (ended is None and count==1) or (ended is not None and count==0)
