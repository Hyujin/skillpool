"""Pure policy tests plus disposable-only PostgreSQL/API privacy verification."""
from copy import deepcopy
from datetime import date, datetime, timezone
import os
from pathlib import Path

import pytest
from fastapi import HTTPException
from sqlalchemy import event, text, update

from app.core.security import create_access_token
from app.modules.manager.recommendations import rank
from app.modules.manager.recommendation_schemas import RecommendationRequest, Refinement, RefinementSkill
from app.modules.manager.recommendation_repository import FACTS
from app.shared.models import Employee, EmployeeSkill, ManagerProjectBrief, Project, Skill

NOW = datetime(2026, 11, 17, tzinfo=timezone.utc)


@pytest.fixture
def facts():
    person = {'id':10,'name':'Fictional candidate','employment_status':'ACTIVE','hire_date':'2024-01-01',
        'separation_date':None,'seniority':'SENIOR','office_id':1,'arrangement':'HYBRID',
        'preferred_arrangement':'HYBRID','job_title':'Engineer','employment_updated_at':'2026-11-17T00:00:00Z',
        'availability':{'status':'BENCH','earliest':'2026-11-17','updated_at':'2026-11-17T00:00:00Z'},
        'skills':[{'id':1,'proficiency':'Advanced','years':5,'updated_at':'2026-11-17T00:00:00Z'}],
        'certifications':[],'assignments':[],'leave':[]}
    return {'project':{'id':1,'version':1,'name':'Test','client_name':None,'description':None,
        'start_date':'2026-12-07','end_date':'2026-12-11','minimum_experience':{},'details':{
            'status':'Planning','work_arrangement':'Hybrid','location':'Taguig',
            'skills':[{'skill_id':1,'priority':'mandatory','proficiency':'Intermediate'}],
            'staffing':[{'role':'Engineer','seniority':'Senior','headcount':1,
                         'skills':[{'skill_id':1,'priority':'mandatory','proficiency':'Intermediate'}]}],
            'critical_periods':[{'name':'Release','start_date':'2026-12-10','end_date':'2026-12-11','importance':'critical'}]}},
        'catalog':{'1':'Python'},'offices':[{'id':1,'city':'Taguig','code':'TAGUIG','name':'Taguig Office'}],
        'people':[person]}


def request(**kwargs):
    return RecommendationRequest(expected_version=1,staffing_index=0,**kwargs)


def test_policy_exact_match_and_stable_rank(facts):
    facts['people'].append({**deepcopy(facts['people'][0]),'id':9})
    result=rank(facts,request(),NOW)
    assert result.eligible_count==2 and result.near_match_count==0
    assert [c.employee_id for c in result.candidates]==[9,10]
    assert result.candidates[0].score==100
    assert result.effective_weights=={'skills':60/95,'experience':20/95,'seniority':15/95}
    assert rank(facts,request(),NOW)==result


def test_pool_explanation_separates_skill_gaps_and_skill_qualified_blockers(facts):
    from app.modules.manager.conversation import staffing_summary

    facts["catalog"]["2"] = "Java"
    facts["project"]["details"]["staffing"][0]["skills"].append(
        {"skill_id": 2, "priority": "mandatory", "proficiency": "Advanced"})
    original = facts["people"][0]
    capacity_blocked = {**deepcopy(original), "id": 11, "assignments": [{
        "project_id": 2, "status": "ACTIVE", "start": "2026-12-07", "end": "2026-12-11", "allocation": 40,
    }]}
    seniority_blocked = {**deepcopy(original), "id": 12, "seniority": "JUNIOR"}
    for person in (capacity_blocked, seniority_blocked):
        person["skills"].append({"id": 2, "proficiency": "Advanced", "years": 4})
    facts["people"] += [capacity_blocked, seniority_blocked]
    criteria = request(limit=1)
    result = rank(facts, criteria, NOW)
    assert result.eligible_count == 0 and len(result.near_matches) == 1
    evidence = result.eligibility_diagnostics
    assert evidence.mandatory_skill_gaps == [("Java", 1)]
    assert evidence.skills_met_but_blocked == 2
    assert evidence.blockers_when_skills_met == {"allocation capacity": 1, "minimum seniority": 1}
    assert evidence.capacity_only == evidence.skills_only == 1
    summary, details = staffing_summary(result, facts["project"], criteria)
    assert "skill gap was Java: 1 employee" in summary and "2 employees met every mandatory skill" in summary
    assert any("Allocation capacity: 1" in detail and "Minimum seniority: 1" in detail for detail in details)
    assert any("test a lower allocation" in detail for detail in details)
    assert any("training or pairing" in detail for detail in details)


def test_zero_capacity_does_not_trigger_lower_allocation_advice(facts):
    from app.modules.manager.conversation import staffing_summary

    facts["people"][0]["assignments"] = [{
        "project_id": 2, "status": "ACTIVE", "start": "2026-12-07", "end": "2026-12-11", "allocation": 100,
    }]
    criteria = request()
    result = rank(facts, criteria, NOW)
    summary, details = staffing_summary(result, facts["project"], criteria)
    assert result.eligibility_diagnostics.capacity_only == 1
    assert result.eligibility_diagnostics.lower_allocation_candidates == 0
    assert "testing a lower allocation" not in summary
    assert any("A lower allocation cannot help" in detail for detail in details)


def test_temporary_hard_and_soft_skills_preserve_baseline_scores_and_gates(facts):
    facts["catalog"]["2"] = "Java"
    facts["people"].append({**deepcopy(facts["people"][0]), "id": 9})
    facts["people"][0]["skills"].append({"id": 2, "proficiency": "Advanced", "years": 4})
    original = rank(facts, request(), NOW)
    java = RefinementSkill(skill_id=2, proficiency="Advanced")
    preferred = rank(facts, request(refinement=Refinement(preferred_skills=[java])), NOW)
    required = rank(facts, request(refinement=Refinement(required_skills=[java])), NOW)
    assert [candidate.employee_id for candidate in original.candidates] == [9, 10]
    assert [candidate.employee_id for candidate in preferred.candidates] == [10, 9]
    assert [candidate.score for candidate in preferred.candidates] == [100, 100]
    assert [candidate.employee_id for candidate in required.candidates] == [10]
    assert required.eligibility_blockers == {"mandatory skills": 1}
    facts["people"][0]["skills"] = facts["people"][0]["skills"][1:]
    still_required = rank(facts, request(refinement=Refinement(required_skills=[java])), NOW)
    assert not still_required.candidates
    assert any("Mandatory skill gap: Python" in gap for c in still_required.near_matches for gap in c.missing_requirements)


@pytest.mark.parametrize('field,value,reason',[
    ('hire_date',None,'Hire date'),('hire_date','2027-01-01','Employment starts'),
    ('separation_date','2026-12-09','Employment ends'),('employment_status',None,'Employment eligibility'),
    ('seniority','JUNIOR','seniority'),('office_id',None,'office/location'),
    ('preferred_arrangement','REMOTE','Work arrangement'),('availability',None,'Availability')])
def test_hard_eligibility_gaps(facts,field,value,reason):
    facts['people'][0][field]=value
    result=rank(facts,request(),NOW)
    assert result.eligible_count==0 and result.near_match_count==1
    assert any(reason in gap for gap in result.near_matches[0].missing_requirements)


@pytest.mark.parametrize('skills',[[],[{'id':1,'proficiency':'Beginner','years':5}]])
def test_mandatory_skill_and_proficiency(facts,skills):
    facts['people'][0]['skills']=skills
    result=rank(facts,request(),NOW)
    assert result.eligible_count==0
    assert not result.near_matches[0].matched_skills[0].meets_requirement


def test_secondary_skill_is_soft_and_explicit_minimum_experience_is_hard(facts):
    role_skill = facts['project']['details']['staffing'][0]['skills'][0]
    role_skill['priority']='secondary'
    facts['people'][0]['skills']=[]
    assert rank(facts,request(),NOW).eligible_count==1
    role_skill['priority']='mandatory'
    facts['people'][0]['skills']=[{'id':1,'proficiency':'Expert','years':2}]
    role_skill['minimum_years']=3
    assert rank(facts,request(),NOW).eligible_count==0


def test_frontend_and_backend_have_independent_skill_requirements(facts):
    details = facts['project']['details']
    details['staffing'][0]['role'] = 'Backend Engineer'
    details['staffing'].append({
        'role': 'Frontend Engineer', 'seniority': 'Senior', 'headcount': 2,
        'skills': [
            {'skill_id': 2, 'priority': 'mandatory', 'proficiency': 'Intermediate'},
            {'skill_id': 3, 'priority': 'secondary', 'proficiency': 'Advanced'},
        ],
    })
    facts['catalog'].update({'2': 'Vue.js', '3': 'Pinia'})
    facts['people'].append({**deepcopy(facts['people'][0]), 'id': 11,
                            'skills': [{'id': 2, 'proficiency': 'Advanced', 'years': 4}]})
    facts['project']['minimum_experience'] = {'1': 20}
    backend = rank(facts, request(), NOW)
    frontend = rank(facts, RecommendationRequest(expected_version=1, staffing_index=1), NOW)
    assert [person.employee_id for person in backend.candidates] == [10]
    assert [person.employee_id for person in frontend.candidates] == [11]
    assert [skill.name for skill in frontend.candidates[0].matched_skills] == ['Vue.js', 'Pinia']
    assert not frontend.candidates[0].matched_skills[1].meets_requirement
    assert frontend.near_matches[0].missing_requirements == ['Mandatory skill gap: Vue.js (Intermediate)']
    details['skills'].append({'skill_id': 2, 'priority': 'secondary', 'proficiency': 'Intermediate'})
    revised = rank(facts, RecommendationRequest(expected_version=1, staffing_index=1), NOW)
    assert revised.candidates == frontend.candidates
    assert revised.near_matches == frontend.near_matches
    assert revised.effective_weights == frontend.effective_weights


def test_legacy_project_skills_require_role_review(facts):
    role = facts['project']['details']['staffing'][0]
    del role['skills']
    with pytest.raises(HTTPException, match="Review and save skills") as error:
        rank(facts, request(), NOW)
    assert error.value.status_code == 422
    role['skills'] = []
    role['seniority'] = 'Any'
    result = rank(facts, request(), NOW)
    assert result.eligible_count == 1
    assert result.candidates[0].matched_skills == []
    assert result.effective_weights == {}


def assignment(start,end,allocation,status='ACTIVE',project_id=2):
    return {'start':start,'end':end,'allocation':allocation,'status':status,'project_id':project_id}


def test_assignment_interval_capacity_not_current_snapshot(facts):
    facts['people'][0]['assignments']=[assignment('2026-12-07','2026-12-08',50),assignment('2026-12-09','2026-12-11',50)]
    result=rank(facts,request(required_allocation=50),NOW)
    assert result.eligible_count==1
    assert result.candidates[0].availability.minimum_percent==50
    assert result.candidates[0].availability.average_percent==50
    facts['people'][0]['assignments'].append(assignment('2026-12-08','2026-12-10',25))
    result=rank(facts,request(required_allocation=50),NOW)
    assert result.eligible_count==0 and result.near_matches[0].availability.minimum_percent==25


def test_leave_union_no_double_count_and_pending_warning(facts):
    facts['people'][0]['assignments']=[assignment('2026-12-07','2026-12-11',50)]
    facts['people'][0]['leave']=[{'start':'2026-12-10','end':'2026-12-11','status':'APPROVED'}]*2+[
        {'start':'2026-12-09','end':'2026-12-09','status':'PENDING_MANAGER'}]
    candidate=rank(facts,request(required_allocation=50),NOW).near_matches[0]
    assert candidate.availability.approved_leave_days==2 and candidate.availability.pending_leave_days==1
    assert candidate.availability.minimum_percent==0 and candidate.availability.average_percent==30
    assert candidate.availability.critical_conflict_days==2
    facts['people'][0]['leave']=[{'start':'2026-12-10','end':'2026-12-11','status':'PENDING_HR'}]
    result=rank(facts,request(required_allocation=50),NOW)
    assert result.eligible_count==1 and result.candidates[0].scheduling_warnings


@pytest.mark.parametrize('row',[assignment(None,None,None,'UNKNOWN'),assignment('2026-12-07',None,50),
    assignment('2026-12-07','2026-12-11',-5),assignment('2026-12-07','2026-12-11',150)])
def test_unknown_or_invalid_overlap_never_assumed_free(facts,row):
    facts['people'][0]['assignments']=[row]
    result=rank(facts,request(),NOW)
    assert result.eligible_count==0 and result.near_matches[0].data_quality_flags
    assert result.near_matches[0].availability.minimum_percent==0


def test_outside_dates_and_existing_project_assignments(facts):
    facts['people'][0]['assignments']=[assignment('2026-11-01','2026-11-30',100)]
    assert rank(facts,request(),NOW).eligible_count==1
    facts['people'][0]['assignments']=[assignment('2026-12-07','2026-12-11',50,project_id=1)]
    assert rank(facts,request(),NOW).evaluated_count==0


def test_certification_exact_issuer_and_validity(facts):
    req=request(required_certifications=[{'title':'Test certificate','issuer':'Test issuer'}])
    assert rank(facts,req,NOW).eligible_count==0
    facts['people'][0]['certifications']=[{'title':'TEST CERTIFICATE','issuer':'Test issuer','issued':'2025-01-01','expires':None}]
    result=rank(facts,req,NOW)
    assert result.eligible_count==1 and result.effective_weights['certifications']==.05
    assert 'Certification has no recorded expiry' in result.candidates[0].data_quality_flags
    facts['people'][0]['certifications'][0]['expires']='2026-12-09'
    assert rank(facts,req,NOW).eligible_count==0


def test_missing_ppr_is_neutral_and_configurable_weights(facts,monkeypatch):
    baseline=rank(facts,request(),NOW)
    facts['people'][0]['ppr_score']=None
    assert rank(facts,request(),NOW).candidates[0].score==baseline.candidates[0].score
    monkeypatch.setenv('MATCH_WEIGHT_SKILLS','0')
    assert 'skills' in rank(facts,request(),NOW).effective_weights
    monkeypatch.setenv('MATCH_WEIGHT_SKILLS','NaN')
    with pytest.raises(HTTPException) as exc:rank(facts,request(),NOW)
    assert exc.value.status_code==503


def test_limit_stale_and_missing_role(facts):
    facts['people']*=3
    assert len(rank(facts,request(limit=1),NOW).candidates)==1
    facts['project']['version']=2
    with pytest.raises(HTTPException) as exc:rank(facts,request(),NOW)
    assert exc.value.status_code==409


def test_repository_never_selects_private_columns():
    sql=str(FACTS).lower()
    for forbidden in ('hashed_password','email','birth_date','salary','compensation','address','mobile','employee_profiles','remarks','ppr_notes','credential_id','credential_url'):
        assert forbidden not in sql


@pytest.fixture(scope='module')
def extended_schema(test_database):
    url=test_database.url
    if os.environ.get('TEST_DISPOSABLE_POSTGRES')!='1':pytest.skip('Extended API tests require disposable PostgreSQL')
    assert url.database=='teyvatcore_test' and url.port not in (5432,5433)
    with test_database.begin() as c:
        c.exec_driver_sql((Path(__file__).resolve().parents[1]/'dev_seed'/'verification_schema.sql').read_text())
    return test_database


@pytest.fixture
def api_project(extended_schema,db_session):
    owner=Employee(email='recommend-owner@example.com',full_name='Manager',hashed_password='unused',role='manager')
    other=Employee(email='recommend-other@example.com',full_name='Other manager',hashed_password='unused',role='manager')
    employee=Employee(email='recommend-staff@example.com',full_name='Staff',hashed_password='unused',role='employee')
    db_session.add_all([owner,other,employee]);db_session.flush()
    project=Project(name='Recommendation test',created_by=owner.id,source='manager',start_date=date(2026,12,7),end_date=date(2026,12,11))
    db_session.add(project);db_session.flush()
    db_session.add(ManagerProjectBrief(project_id=project.id,details={'status':'Planning','work_arrangement':'Remote','skills':[],
        'staffing':[{'role':'Engineer','seniority':'Senior','headcount':1}],'critical_periods':[]}));db_session.flush()
    return project,owner,other,employee


def test_api_authorization_versions_privacy_and_no_writes(client,db_session,api_project):
    project,owner,other,employee=api_project
    db_session.execute(text("""INSERT INTO employee_employment(employee_id,hire_date,employment_status,seniority,work_arrangement)
        VALUES(:id,'2020-01-01','ACTIVE','SENIOR','REMOTE')"""),{'id':employee.id})
    db_session.execute(text("""INSERT INTO employee_availability(employee_id,availability_status,earliest_available_date)
        VALUES(:id,'BENCH','2026-11-01')"""),{'id':employee.id})
    db_session.execute(text("""INSERT INTO employee_profiles(employee_id,personal_email,birth_date,mobile_number)
        VALUES(:id,'private-contact@example.com','1990-01-01','PRIVATE-CONTACT')"""),{'id':employee.id})
    path=f'/manager/projects/{project.id}/recommendations'
    body={'expected_version':1,'staffing_index':0,'required_allocation':50,'limit':5}
    def headers(person):return {'Authorization':'Bearer '+create_access_token(person.id)}
    assert client.post(path,json=body).status_code==401
    assert client.post(path,headers=headers(employee),json=body).status_code==403
    assert client.post(path,headers=headers(other),json=body).status_code==404
    assert client.post(path,headers=headers(owner),json={**body,'expected_version':2}).status_code==409
    statements=[]
    conn=db_session.connection()
    def capture(conn,cursor,statement,parameters,context,executemany):statements.append(statement)
    event.listen(conn,'before_cursor_execute',capture)
    try:
        response=client.post(path,headers=headers(owner),json=body)
    finally:event.remove(conn,'before_cursor_execute',capture)
    assert response.status_code==200,response.text
    assert response.json()['eligible_count']==1
    assert response.json()['candidates'][0]['employee_id']==employee.id
    assert not any(s.lstrip().upper().startswith(('INSERT','UPDATE','DELETE','ALTER','CREATE','DROP')) for s in statements)
    assert db_session.get(Project,project.id).version==1
    serialized=response.text.lower()
    for forbidden in ('hashed_password','salary','birth_date','email','credential_url','leave_type','remarks'):
        assert forbidden not in serialized
    assert 'private-contact' not in serialized and '1990-01-01' not in serialized
    fingerprint=response.json()['workforce_fingerprint']
    db_session.execute(text("UPDATE employee_profiles SET mobile_number='CHANGED-PRIVATE' WHERE employee_id=:id"),{'id':employee.id})
    assert client.post(path,headers=headers(owner),json=body).json()['workforce_fingerprint']==fingerprint
    owner.role='admin';db_session.flush()
    assert client.post(path,headers=headers(owner),json=body).status_code==403


def test_api_saves_role_skills_and_matches_each_role(client, db_session, api_project):
    _, owner, _, employee = api_project
    python, vue, pinia = [Skill(name=name, category="Testing") for name in ("Python role", "Vue.js role", "Pinia role")]
    db_session.add_all([python, vue, pinia])
    db_session.flush()
    db_session.add(EmployeeSkill(employee_id=employee.id, skill_id=vue.id,
                                 proficiency="Advanced", years_experience=3))
    db_session.execute(text("""INSERT INTO employee_employment(employee_id,hire_date,seniority,work_arrangement)
        VALUES(:id,'2020-01-01','SENIOR','REMOTE')"""), {'id': employee.id})
    db_session.execute(text("""INSERT INTO employee_availability(employee_id,availability_status,earliest_available_date)
        VALUES(:id,'BENCH','2026-11-01')"""), {'id': employee.id})
    headers = {'Authorization': 'Bearer ' + create_access_token(owner.id)}
    payload = {
        'name': 'Multi-role project', 'start_date': '2026-12-07', 'end_date': '2026-12-11',
        'skills': [{'skill_id': python.id}],
        'staffing': [{'role': role, 'headcount': 1, 'seniority': 'Senior'} for role in ('Frontend', 'Backend')],
    }
    created = client.post('/manager/projects', headers=headers, json=payload)
    assert created.status_code == 201, created.text
    project_path = f'/manager/projects/{created.json()["id"]}'

    def recommend_role(index, version):
        return client.post(project_path + '/recommendations', headers=headers,
                           json={'expected_version': version, 'staffing_index': index})

    assert recommend_role(0, 1).status_code == 422
    payload['staffing'][0]['skills'] = [{'skill_id': vue.id}, {'skill_id': pinia.id, 'priority': 'secondary'}]
    payload['staffing'][1]['skills'] = [{'skill_id': python.id}]
    saved = client.put(project_path, headers=headers, json={**payload, 'version': 1})
    assert saved.status_code == 200, saved.text
    frontend = recommend_role(0, 2)
    backend = recommend_role(1, 2)
    assert frontend.status_code == backend.status_code == 200
    candidate = frontend.json()['candidates'][0]
    assert candidate['employee_id'] == employee.id
    assert [skill['meets_requirement'] for skill in candidate['matched_skills']] == [True, False]
    assert not backend.json()['candidates']
    assert any('Mandatory skill gap: Python role' in gap for person in backend.json()['near_matches']
               if person['employee_id'] == employee.id for gap in person['missing_requirements'])


@pytest.mark.parametrize('patch',[{'expected_version':True},{'expected_version':'1'},{'staffing_index':-1},
    {'staffing_index':50},{'required_allocation':0},{'required_allocation':101},{'limit':51},{'limit':False},{'salary':1}])
def test_api_strict_validation(client,api_project,patch):
    project,owner,*_=api_project
    response=client.post(f'/manager/projects/{project.id}/recommendations',headers={'Authorization':'Bearer '+create_access_token(owner.id)},
        json={'expected_version':1,'staffing_index':0,**patch})
    assert response.status_code==422


def test_api_rejects_version_changed_during_ranking(client,db_session,api_project,monkeypatch):
    import app.modules.manager.recommendations as module
    project,owner,*_=api_project
    original=module.rank
    def concurrent_change(*args,**kwargs):
        result=original(*args,**kwargs)
        # Simulates an independent writer's commit between the facts snapshot
        # and final revision check, confined to the disposable test transaction.
        db_session.execute(update(Project).where(Project.id==project.id).values(version=2))
        return result
    monkeypatch.setattr(module,'rank',concurrent_change)
    response=client.post(f'/manager/projects/{project.id}/recommendations',
        headers={'Authorization':'Bearer '+create_access_token(owner.id)},json={'expected_version':1,'staffing_index':0})
    assert response.status_code==409


def test_unknown_skills_role_and_empty_criteria_fail_clearly(facts):
    facts['project']['details']['staffing']=[]
    with pytest.raises(HTTPException) as exc:rank(facts,request(),NOW)
    assert exc.value.status_code==422
    facts['project']['details']['staffing']=[{'role':'Engineer','seniority':'Any','headcount':1}]
    facts['project']['details']['skills']=[]
    with pytest.raises(HTTPException) as exc:rank(facts,request(),NOW)
    assert exc.value.status_code==422
