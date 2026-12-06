import os
from concurrent.futures import ThreadPoolExecutor
from contextvars import ContextVar
from datetime import date
from decimal import Decimal
from importlib import import_module
from json import dumps
from pathlib import Path
from threading import Barrier
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.core.security import create_access_token
from app.main import app
from app.modules.performance import eligibility, fiscal as calendar_rules, workflow
from app.modules.auth.router import get_db
from app.shared.models import Base, Employee, EmployeeProject, Project


def set_business_clock(monkeypatch, clock):
    # Cover each runtime consumer of the Manila date, including HTTP administration.
    routes = import_module("app.modules.performance.router")
    for module in (routes, eligibility, workflow):
        monkeypatch.setattr(module, "today_in_manila", clock)


def headers(person):
    return {"Authorization": f"Bearer {create_access_token(person.id)}"}


def checked(response, status=200):
    assert response.status_code == status, response.text
    return response.json() if response.content else None


@pytest.fixture
def review_people(db_session, monkeypatch):
    set_business_clock(monkeypatch, lambda: date(2027, 1, 5))
    people = [Employee(email=f"stage10-{label}@example.com", full_name=label, role=role,
                       hashed_password="unused", is_active=True)
              for label, role in (("Employee", "employee"), ("Other", "employee"), ("Manager", "manager"),
                                  ("Line manager", "manager"), ("Area head", "manager"), ("Admin", "admin"))]
    db_session.add_all(people)
    db_session.flush()
    employee, other, manager, line, area, admin = people
    for author, assigned in ((employee, manager), (other, manager), (manager, line)):
        db_session.execute(text("""
            INSERT INTO employee_employment(employee_id,hire_date,reporting_manager_id)
            VALUES (:id,'2023-01-01',:reviewer)
        """), {"id": author.id, "reviewer": assigned.id})
    db_session.execute(text("""
        INSERT INTO ppr_individual_reviewers(subject_id,reviewer_id,designated_by) VALUES (:id,:reviewer,:admin)
    """), {"id": manager.id, "reviewer": line.id, "admin": admin.id})
    project = Project(name="Evaluation fixture", created_by=manager.id, source="manager", status="COMPLETED",
                      start_date=date(2026, 5, 1), end_date=date(2026, 12, 15))
    db_session.add(project)
    db_session.flush()
    assignment = EmployeeProject(employee_id=employee.id, project_id=project.id, role="Engineer",
                                 start_date=date(2026, 5, 1), end_date=date(2026, 12, 15),
                                 assignment_status="COMPLETED")
    db_session.add(assignment)
    db_session.flush()
    db_session.execute(text("UPDATE employee_projects SET effective_end_date='2026-12-14' WHERE id=:id"),
                       {"id": assignment.id})
    for key in ("2026-Q1", "2026-Q2", "2026-Q3", "2026-Q4", f"project-{project.id}"):
        db_session.execute(text("INSERT INTO ppr_review_cycles VALUES (:key,true)"), {"key": key})
    return employee, other, manager, line, area, admin, project, assignment


def evaluation(client, author, track, **period):
    return checked(client.post("/performance", headers=headers(author), json={"track": track, **period}), 201)["id"]


def test_reconciled_ppr_uses_hr_periods_without_rewriting_existing_evaluations(client, db_session, review_people):
    employee, _, _, _, _, _, _, _ = review_people
    department = db_session.scalar(text("INSERT INTO departments(name) VALUES ('PPR reconciliation') RETURNING id"))
    person = db_session.scalar(text("""
        INSERT INTO hr_personnel(department_id, intake_reference, employee_id)
        VALUES (:department,'PPR-CUTOVER',:employee) RETURNING id
    """), {"department": department, "employee": employee.id})
    old = evaluation(client, employee, "employee", year=2026, quarter=1)
    episode = db_session.scalar(text("""
        INSERT INTO hr_employment_episodes(personnel_id, starts_on, ends_before, classification)
        VALUES (:person,'2026-04-01','2026-07-01','REGULAR') RETURNING id
    """), {"person": person})
    admin_id = review_people[5].id
    db_session.execute(text("""
        INSERT INTO hr_employment_reconciliations(personnel_id,episode_id,actor_id,employment_version)
        VALUES (:person,:episode,:admin,1)
    """), {"person": person, "episode": episode, "admin": admin_id})
    result = client.get("/performance/options", headers=headers(employee))
    keys = {period["key"] for period in checked(result)["periods"]}
    assert "2026-Q2" in keys and "2026-Q3" not in keys
    evaluation(client, employee, "employee", year=2026, quarter=2)
    result = client.post("/performance", headers=headers(employee),
                         json={"track": "employee", "year": 2026, "quarter": 3})
    assert result.status_code == 422
    existing = checked(client.get(f"/performance/{old}", headers=headers(employee)))
    assert existing["status"] == "DRAFT" and existing["employment_review_required"] is True


def record(client, author, item):
    return checked(client.get(f"/performance/{item}", headers=headers(author)))


def action(client, actor, item, version, name, status=200, **payload):
    return checked(client.post(f"/performance/{item}/actions", headers=headers(actor),
                               json={"action": name, "version": version, **payload}), status)


def assessment(detail, rating=3):
    return {"criteria": {item["key"]: {"rating": rating, "evidence": "Recorded contribution"}
                         for item in detail["criteria"]}, "comments": "Review-period evidence"}


def reviewer_terms(detail, rating=3):
    return {"ratings": {item["key"]: rating for item in detail["criteria"]}, "comments": "Reviewer feedback"}


def test_discard_retains_evidence_and_releases_exact_and_equivalent_periods(client, db_session, review_people, monkeypatch):
    employee, other, manager, _, _, admin, _, _ = review_people
    legacy = evaluation(client, employee, "employee", year=2026, quarter=3)
    fiscal_terms = {"calendar": "fiscal", "year": 2026, "quarter": 3}
    set_business_clock(monkeypatch, lambda: date(2026, 12, 10))
    fiscal = evaluation(client, employee, "employee", **fiscal_terms)
    action(client, employee, fiscal, 1, "save", assessment={"criteria": {}, "comments": "Preserved draft evidence"})
    summaries = checked(client.get("/performance", headers=headers(employee)))
    assert [(item["period_key"], item["version"], item["discardable"]) for item in summaries] == [
        ("FY2026-Q3", 2, True), ("2026-Q3", 1, True)]
    for outsider in (other, manager, admin):
        action(client, outsider, fiscal, 2, "discard", 404)
    action(client, employee, fiscal, 1, "discard", 409)
    action(client, employee, fiscal, 2, "discard")
    action(client, employee, fiscal, 2, "discard", 409)
    for person in (employee, manager):
        checked(client.get(f"/performance/{fiscal}", headers=headers(person)), 404)
    assert [item["id"] for item in checked(client.get("/performance", headers=headers(employee)))] == [legacy]
    assert db_session.execute(text("""
        SELECT status,version,self_assessment->>'comments',final_score FROM ppr_evaluations WHERE id=:id
    """), {"id": fiscal}).one() == ("DISCARDED", 3, "Preserved draft evidence", None)
    assert db_session.execute(text("""
        SELECT action,actor_id,from_status,to_status FROM ppr_audit_events WHERE evaluation_id=:id ORDER BY id
    """), {"id": fiscal}).all() == [("created", employee.id, None, "DRAFT"), ("discard", employee.id, "DRAFT", "DISCARDED")]
    with pytest.raises(DBAPIError, match="immutable"), db_session.begin_nested():
        db_session.execute(text("DELETE FROM ppr_evaluations WHERE id=:id"), {"id": fiscal})
    # Existing options still suppress the discarded period even though direct creation succeeds.
    options = checked(client.get("/performance/options", headers=headers(employee)))
    assert all(period["key"] != "FY2026-Q3" or "employee" not in period["individual_tracks"]
               for period in options["periods"])
    assert evaluation(client, employee, "employee", **fiscal_terms) != fiscal
    action(client, employee, legacy, 1, "discard")
    set_business_clock(monkeypatch, lambda: date(2026, 9, 30))
    assert evaluation(client, employee, "employee", calendar="fiscal", year=2026, quarter=2) != legacy


def test_submitted_and_returned_drafts_cannot_be_discarded(client, review_people):
    employee, _, manager, _, _, _, _, _ = review_people
    item = evaluation(client, employee, "employee", year=2026, quarter=3)
    action(client, employee, item, 1, "submit", assessment=assessment(record(client, employee, item)))
    action(client, employee, item, 2, "discard", 409)
    action(client, manager, item, 2, "discard", 404)
    action(client, manager, item, 2, "return", note="Please clarify the evidence.")
    assert not checked(client.get("/performance", headers=headers(employee)))[0]["discardable"]
    action(client, employee, item, 3, "discard", 409)
    assert record(client, employee, item)["status"] == "DRAFT"


def test_periods_and_weight_normalization():
    assert calendar_rules.period(2024, 1) == (date(2024, 1, 1), date(2024, 3, 31))
    assert calendar_rules.period(2026, 2) == (date(2026, 4, 1), date(2026, 6, 30))
    assert calendar_rules.period(2026, 4) == (date(2026, 1, 1), date(2026, 12, 31))
    assert workflow.score([{"key": "a", "weight": 40}, {"key": "b", "weight": 10}, {"key": "c", "weight": 50}],
                             {"a": 4, "b": 2, "c": None}) == Decimal("3.60")


def test_employee_workflow_enforces_rebuttal_discussion_privacy_and_locked_amendments(client, db_session, review_people):
    employee, other, manager, line, _, _, _, assignment = review_people
    item = evaluation(client, employee, "employee", year=2026, quarter=4)
    draft = record(client, employee, item)
    assert (draft["period_start"], draft["period_end"]) == ("2026-01-01", "2026-12-31")
    assert draft["status"] == "DRAFT"
    assert draft["reviewer_authority"] == "reporting_manager"
    assert draft["audit"][0]["details"] == {"reviewer_id": manager.id, "authority": "reporting_manager"}
    assert client.get(f"/performance/{item}", headers=headers(manager)).status_code == 404
    assert client.get(f"/performance/{item}", headers=headers(other)).status_code == 404
    assert checked(client.get("/performance", headers=headers(other))) == []
    assert client.post("/performance", headers=headers(employee),
                       json={"track": "employee", "year": 2026, "quarter": 4}).status_code == 409
    action(client, employee, item, 1, "save", assessment={"criteria": {"quality": {"evidence": "Draft evidence"}}})
    assert record(client, employee, item)["self_assessment"]["criteria"]["quality"] == {"evidence": "Draft evidence"}
    action(client, employee, item, 1, "submit", 409, assessment=assessment(draft))
    action(client, employee, item, 2, "submit", 422, assessment=assessment(draft, None))
    action(client, employee, item, 2, "submit", assessment=assessment(draft))
    action(client, line, item, 3, "begin_review", 404)
    action(client, employee, item, 3, "begin_review", 403)
    action(client, manager, item, 3, "begin_review")
    terms = reviewer_terms(draft)
    terms["ratings"]["quality"] = 5
    action(client, manager, item, 4, "review", 422, review=terms)
    terms["reasons"] = {"quality": "Verified attribution and severity."}
    action(client, manager, item, 4, "review", review=terms)
    action(client, manager, item, 5, "finalize", 409, note="Too early")
    action(client, manager, item, 5, "respond", 403, note="Impersonation attempt")
    action(client, employee, item, 5, "respond", note="Evidence reviewed with no further objections.")
    action(client, manager, item, 6, "finalize", 409, note="Discussion missing")
    action(client, manager, item, 6, "discussion", 422, discussion={
        "kind": "in_person", "scheduled_at": "2200-01-01T10:00:00+08:00",
        "completed": True, "notes": "A scheduled future meeting is not complete."})
    action(client, manager, item, 6, "discussion", discussion={
        "kind": "in_person", "completed": True, "notes": "Discussed the adjustment with the employee."})
    action(client, manager, item, 7, "finalize", note="Final decision takes the response into account.")
    final = record(client, employee, item)
    assert final["status"] == "FINALIZED_LOCKED" and float(final["final_score"]) == 3.5
    assert [event["action"] for event in final["audit"]][-4:] == ["review", "respond", "discussion", "finalize"]
    action(client, employee, item, 8, "save", 409, assessment=assessment(draft))
    with pytest.raises(DBAPIError, match="immutable"), db_session.begin_nested():
        db_session.execute(text("UPDATE ppr_evaluations SET final_score=1 WHERE id=:id"), {"id": item})
    amended = action(client, manager, item, 8, "amend", note="Correct an evidence citation.")["id"]
    assert record(client, employee, amended)["supersedes_id"] == item
    action(client, employee, item, 8, "discard", 409)
    action(client, employee, amended, 1, "discard", 409)
    assert record(client, employee, item)["final_score"] == final["final_score"]
    post = evaluation(client, employee, "employee", assignment_id=assignment.id, post_project=True)
    post_record = record(client, employee, post)
    assert post_record["period_end"] == "2026-12-14"
    assert post_record["reviewer_authority"] == "project_manager"
    assert client.post("/performance", headers=headers(other), json={
        "track": "employee", "post_project": True, "assignment_id": assignment.id}).status_code == 404


def test_assigned_reviewer_can_waive_discussion_and_preserve_waiver_history(client, review_people):
    employee, other, manager, _, _, _, _, _ = review_people
    item = evaluation(client, employee, "employee", year=2026, quarter=3)
    draft = record(client, employee, item)
    action(client, employee, item, 1, "submit", assessment=assessment(draft))
    action(client, manager, item, 2, "begin_review")
    waiver = {"kind": "exception", "notes": "The employee and reviewer discussed the evidence in writing."}
    action(client, employee, item, 3, "discussion", 403, discussion=waiver)
    action(client, other, item, 3, "discussion", 404, discussion=waiver)
    for notes in ("   ", "..."):
        action(client, manager, item, 3, "discussion", 422, discussion={**waiver, "notes": notes})
    action(client, manager, item, 3, "discussion", 422, discussion={**waiver, "completed": True})
    action(client, manager, item, 3, "discussion", discussion=waiver)
    terms = reviewer_terms(draft)
    terms["ratings"]["quality"] = 4
    action(client, manager, item, 4, "review", 422, review=terms)
    terms["reasons"] = {"quality": "Verified quality evidence."}
    action(client, manager, item, 4, "review", review=terms)
    action(client, manager, item, 5, "finalize", 409, note="Author response still required.")
    action(client, employee, item, 5, "respond", note="I reviewed the adjustment.")
    new_reason = "The reviewer received a written response covering all outstanding points."
    action(client, manager, item, 6, "discussion", discussion={**waiver, "notes": new_reason})
    action(client, manager, item, 7, "discussion", discussion={
        "kind": "in_person", "scheduled_at": "2199-01-01T09:00:00+08:00", "notes": "Meeting now required."})
    action(client, manager, item, 8, "finalize", 409, note="Withdrawal requires a completed meeting or new waiver.")
    action(client, manager, item, 8, "discussion", discussion=waiver)
    action(client, manager, item, 9, "finalize", note="Final after reading the employee response.")
    action(client, manager, item, 10, "discussion", 409, discussion=waiver)
    final = record(client, employee, item)
    assert final["status"] == "FINALIZED_LOCKED"
    assert final["discussion"]["notes"] == waiver["notes"]
    events = [entry for entry in final["audit"] if entry["action"] == "discussion"]
    assert [entry["details"]["discussion"]["notes"] for entry in events] == [
        waiver["notes"], new_reason, "Meeting now required.", waiver["notes"]]
    assert events[1]["details"]["previous_waiver_reason"] == waiver["notes"]
    assert events[2]["details"]["previous_waiver_reason"] == new_reason
    assert all(entry["actor_id"] == manager.id and entry["occurred_at"] for entry in events)


def test_manager_and_project_review_authority_templates_and_distinct_scores(client, review_people):
    employee, _, manager, line, area, admin, project, _ = review_people
    manager_review = evaluation(client, manager, "manager", year=2026, quarter=2)
    manage = record(client, manager, manager_review)
    assert manage["reviewer_authority"] == "line_manager"
    action(client, manager, manager_review, 1, "submit", assessment=assessment(manage, 4))
    action(client, manager, manager_review, 2, "finalize", 403, note="Self approval")
    action(client, line, manager_review, 2, "begin_review")
    action(client, line, manager_review, 3, "review", review=reviewer_terms(manage, 4))
    action(client, line, manager_review, 4, "finalize", note="Approved as submitted.")
    assert record(client, manager, manager_review)["final_score"] == 4

    path = f"/performance/administration/projects/{project.id}/reviewer"
    checked(client.put(path, headers=headers(line), json={"reviewer_id": area.id}), 403)
    checked(client.put(path, headers=headers(admin), json={"reviewer_id": manager.id}), 422)
    checked(client.put(path, headers=headers(admin), json={"reviewer_id": area.id}), 204)
    project_review = evaluation(client, manager, "project", project_id=project.id, year=2026, quarter=4)
    project_draft = record(client, manager, project_review)
    assert project_draft["reviewer_authority"] == "area_head"
    assert (project_draft["period_start"], project_draft["period_end"]) == ("2026-05-01", "2026-12-15")
    checked(client.get(f"/performance/{project_review}", headers=headers(admin)), 404)
    action(client, manager, project_review, 1, "submit", assessment=assessment(project_draft, 2))
    action(client, line, project_review, 2, "begin_review", 404)
    action(client, area, project_review, 2, "begin_review")
    action(client, area, project_review, 3, "discussion", discussion={
        "kind": "consultation", "completed": True, "notes": "Consulted the relevant line manager."})
    proposal = reviewer_terms(project_draft, 2)
    proposal["ratings"]["timeline"] = 3
    proposal["reasons"] = {"timeline": "Milestones were met."}
    action(client, area, project_review, 4, "review", review=proposal)
    action(client, manager, project_review, 5, "respond", note="A milestone was revised during the year.")
    action(client, area, project_review, 6, "review", review=proposal)
    action(client, area, project_review, 7, "finalize", 409, note="A new response is still required.")
    action(client, manager, project_review, 7, "respond", note="Timing documentation is on file.")
    action(client, area, project_review, 8, "review", review=reviewer_terms(project_draft, 2))
    action(client, area, project_review, 9, "finalize", note="This evaluates the project only.")
    assert record(client, manager, project_review)["final_score"] == 2
    assert record(client, manager, manager_review)["final_score"] == 4
    checked(client.get(f"/performance/{project_review}", headers=headers(employee)), 404)
    assert evaluation(client, manager, "project", project_id=project.id, post_project=True) != project_review

    template = "/performance/administration/templates/manager"
    new = {"criteria": [{"key": "delivery", "label": "Delivery", "weight": 100}]}
    checked(client.post(template, headers=headers(manager), json=new), 403)
    checked(client.post(template, headers=headers(admin), json={"criteria": [
        {"key": "delivery", "label": "Delivery", "weight": 99}]}), 422)
    assert checked(client.post(template, headers=headers(admin), json=new), 201) == {"version": 2}
    updated = evaluation(client, manager, "manager", year=2026, quarter=3)
    assert record(client, manager, updated)["criteria"] == new["criteria"]
    assert record(client, manager, manager_review)["criteria"] == manage["criteria"]


def test_reassignment_requires_admin_and_revokes_the_previous_reviewer(client, review_people):
    employee, _, manager, line, area, admin, _, _ = review_people
    designation = f"/performance/administration/individuals/{employee.id}/reviewer"
    checked(client.put(designation, headers=headers(admin), json={"reviewer_id": line.id}), 204)
    item = evaluation(client, employee, "employee", year=2026, quarter=1)
    entry = record(client, employee, item)
    assert entry["reviewer_id"] == line.id
    assert entry["reviewer_authority"] == "designated_reviewer"
    action(client, employee, item, 1, "submit", assessment=assessment(entry))
    checked(client.get(f"/performance/administration/evaluations/{item}/metadata", headers=headers(line)), 403)
    assert checked(client.get(f"/performance/administration/evaluations/{item}/metadata", headers=headers(admin))) == {
        "version": 2, "status": "SUBMITTED"}
    action(client, manager, item, 2, "reassign", 403, reviewer_id=area.id, note="Not permitted.")
    action(client, admin, item, 2, "reassign", 422, reviewer_id=employee.id, note="Self-assignment.")
    action(client, admin, item, 2, "reassign", reviewer_id=area.id, note="Reviewer unavailable.")
    checked(client.get(f"/performance/{item}", headers=headers(line)), 404)
    new = record(client, area, item)
    assert new["version"] == 3 and new["status"] == "SUBMITTED"
    assert new["audit"][-1]["details"]["previous_reviewer"] == line.id
    assert new["audit"][-1]["details"]["previous_authority"] == "designated_reviewer"
    checked(client.get(f"/performance/{item}", headers=headers(admin)), 404)


def test_recurring_employee_reviewer_does_not_depend_on_assignments(client, db_session, review_people):
    employee, other, manager, line, area, admin, _, _ = review_people
    no_projects = evaluation(client, other, "employee", year=2026, quarter=1)
    assert record(client, other, no_projects)["reviewer_id"] == manager.id
    second = Project(name="Second project", created_by=area.id, source="manager",
                     start_date=date(2026, 1, 1), end_date=date(2026, 12, 31))
    db_session.add(second)
    db_session.flush()
    db_session.add(EmployeeProject(employee_id=employee.id, project_id=second.id, role="Engineer"))
    db_session.flush()
    recurring = evaluation(client, employee, "employee", year=2026, quarter=1)
    recurring_record = record(client, employee, recurring)
    assert (recurring_record["reviewer_id"], recurring_record["reviewer_authority"],
            recurring_record["project_id"]) == (manager.id, "reporting_manager", None)
    action(client, admin, recurring, 1, "reassign", reviewer_id=area.id, note="Evaluation-specific designation.")
    reassigned = record(client, employee, recurring)
    assert (reassigned["reviewer_id"], reassigned["reviewer_authority"]) == (area.id, "designated_reviewer")
    assert reassigned["audit"][0]["details"]["authority"] == "reporting_manager"
    assert reassigned["audit"][-1]["details"]["previous_authority"] == "reporting_manager"
    path = f"/performance/administration/individuals/{employee.id}/reviewer"
    checked(client.put(path, headers=headers(admin), json={"reviewer_id": employee.id}), 422)
    checked(client.put(path, headers=headers(admin), json={"reviewer_id": line.id}), 204)
    db_session.execute(text("UPDATE employees SET is_active=false WHERE id=:id"), {"id": line.id})
    assert checked(client.get("/performance/options", headers=headers(employee)))["periods"] == []
    checked(client.post("/performance", headers=headers(employee),
                        json={"track": "employee", "year": 2026, "quarter": 2}), 409)
    checked(client.put(path, headers=headers(admin), json={"reviewer_id": line.id}), 409)


def test_role_bound_reassignment_requires_current_designation(client, db_session, review_people):
    employee, _, manager, line, area, admin, project, assignment = review_people
    post = evaluation(client, employee, "employee", post_project=True, assignment_id=assignment.id)
    action(client, admin, post, 1, "reassign", 422, reviewer_id=area.id, note="Not the project owner.")
    assert record(client, employee, post)["reviewer_id"] == manager.id
    db_session.execute(text("DELETE FROM ppr_individual_reviewers WHERE subject_id=:id"), {"id": manager.id})
    checked(client.post("/performance", headers=headers(manager),
                        json={"track": "manager", "year": 2026, "quarter": 1}), 409)
    individual = f"/performance/administration/individuals/{manager.id}/reviewer"
    checked(client.put(individual, headers=headers(admin), json={"reviewer_id": line.id}), 204)
    manager_review = evaluation(client, manager, "manager", year=2026, quarter=1)
    action(client, admin, manager_review, 1, "reassign", 422, reviewer_id=area.id, note="Designation required.")
    checked(client.put(individual, headers=headers(admin), json={"reviewer_id": area.id}), 204)
    action(client, admin, manager_review, 1, "reassign", reviewer_id=area.id, note="New Line Manager.")
    assert record(client, manager, manager_review)["reviewer_authority"] == "line_manager"
    project_path = f"/performance/administration/projects/{project.id}/reviewer"
    checked(client.put(project_path, headers=headers(admin), json={"reviewer_id": area.id}), 204)
    project_review = evaluation(client, manager, "project", project_id=project.id, year=2026, quarter=2)
    action(client, admin, project_review, 1, "reassign", 422, reviewer_id=line.id, note="Designation required.")
    checked(client.put(project_path, headers=headers(admin), json={"reviewer_id": line.id}), 204)
    action(client, admin, project_review, 1, "reassign", reviewer_id=line.id, note="New Area Head.")
    detail = record(client, manager, project_review)
    assert (detail["reviewer_id"], detail["reviewer_authority"]) == (line.id, "area_head")


def test_cycle_authorization_and_missing_employment_are_distinct(client, db_session, review_people):
    employee, other, manager, _, _, admin, project, assignment = review_people
    db_session.execute(text("DELETE FROM ppr_review_cycles"))
    cycle = "/performance/administration/cycles"
    options = "/performance/options"
    payload = {"year": 2026, "quarter": 3, "is_open": True, "reason": "Historical catch-up window."}
    start = {"track": "employee", "year": 2026, "quarter": 3}
    post = {"track": "employee", "post_project": True, "assignment_id": assignment.id}
    def legacy_periods(person):
        return [item["key"] for item in checked(client.get(options, headers=headers(person)))["periods"]
                if item.get("calendar") != "fiscal"]

    assert legacy_periods(employee) == []
    checked(client.post("/performance", headers=headers(employee), json=start), 409)
    checked(client.post("/performance", headers=headers(employee), json=post), 409)
    checked(client.get(cycle, headers=headers(manager)), 403)
    checked(client.put(cycle, headers=headers(manager), json=payload), 403)
    checked(client.put(cycle, headers=headers(admin), json={**payload, "year": 2027, "quarter": 4}), 422)
    checked(client.put(cycle, headers=headers(admin), json={**payload, "reason": "   "}), 422)
    checked(client.put(cycle, headers=headers(admin), json=payload), 204)
    checked(client.put(cycle, headers=headers(admin), json=payload), 409)
    assert legacy_periods(employee) == ["2026-Q3"]
    db_session.execute(text("UPDATE employee_employment SET hire_date=NULL WHERE employee_id=:id"), {"id": other.id})
    assert legacy_periods(other) == []
    assert "missing a hire date" in checked(client.post("/performance", headers=headers(other), json=start), 422)["detail"]
    db_session.execute(text("DELETE FROM employee_employment WHERE employee_id=:id"), {"id": other.id})
    assert "No employment record" in checked(client.post("/performance", headers=headers(other), json=start), 422)["detail"]
    db_session.execute(text("""
        INSERT INTO employee_employment(employee_id,hire_date,reporting_manager_id)
        VALUES (:id,'2026-10-01',:reviewer)
    """), {"id": other.id, "reviewer": manager.id})
    assert legacy_periods(other) == []
    assert "must overlap" in checked(client.post("/performance", headers=headers(other), json=start), 422)["detail"]
    item = evaluation(client, employee, **start)
    assert legacy_periods(employee) == []
    checked(client.post("/performance", headers=headers(employee), json=start), 409)
    checked(client.put(cycle, headers=headers(admin), json={**payload, "is_open": False}), 204)
    checked(client.post("/performance", headers=headers(other), json=start), 409)
    assert record(client, employee, item)["status"] == "DRAFT"
    action(client, employee, item, 1, "save", assessment={"criteria": {}, "comments": "Saved after cycle closure."})
    assert checked(client.get(cycle, headers=headers(admin)))[0]["is_open"] is False
    checked(client.put(cycle, headers=headers(admin), json={**payload, "reason": "Approved second catch-up window."}), 204)
    checked(client.post("/performance", headers=headers(employee), json=start), 409)
    checked(client.put(cycle, headers=headers(admin), json={
        "project_id": project.id, "is_open": True, "reason": "Open post-project reviews."}), 204)
    assert checked(client.get(options, headers=headers(employee)))["assignments"][0]["id"] == assignment.id
    assert evaluation(client, employee, **post) != item
    assert db_session.scalar(text("SELECT count(*) FROM ppr_review_cycle_events WHERE cycle_key='2026-Q3'")) == 3
    with pytest.raises(DBAPIError, match="immutable"), db_session.begin_nested():
        db_session.execute(text("UPDATE ppr_review_cycle_events SET reason='Changed' WHERE cycle_key='2026-Q3'"))


def test_annual_exception_and_end_of_year_guard(client, db_session, review_people, monkeypatch):
    _, _, manager, line, area, admin, project, _ = review_people
    checked(client.put(f"/performance/administration/projects/{project.id}/reviewer", headers=headers(admin),
                       json={"reviewer_id": area.id}), 204)
    set_business_clock(monkeypatch, lambda: date(2026, 9, 30))
    checked(client.post("/performance", headers=headers(manager), json={
        "track": "manager", "year": 2026, "quarter": 4}), 422)
    set_business_clock(monkeypatch, lambda: date(2026, 12, 31))
    item = evaluation(client, manager, "project", project_id=project.id, year=2026, quarter=4)
    draft = record(client, manager, item)
    assert draft["annual_wait_until"] == "2026-12-31"
    action(client, manager, item, 1, "submit", 409, assessment=assessment(draft))
    # A legacy annual review can have progressed after a project-specific end date.
    db_session.execute(text("UPDATE ppr_evaluations SET status='FINAL_REVIEW', review=CAST(:review AS jsonb) WHERE id=:id"),
                       {"id": item, "review": dumps(reviewer_terms(draft))})
    action(client, area, item, 1, "finalize", 409, note="Annual period has not ended.")
    path = f"/performance/administration/evaluations/{item}/early-annual-approval"
    checked(client.post(path, headers=headers(line), json={"reason": "Not authorized."}), 403)
    checked(client.post(path, headers=headers(admin), json={"reason": "  "}), 422)
    checked(client.post(path, headers=headers(admin), json={"reason": "Documented exceptional circumstances."}), 204)
    checked(client.post(path, headers=headers(admin), json={"reason": "Duplicate approval."}), 409)
    assert record(client, manager, item)["annual_wait_until"] is None
    action(client, area, item, 1, "finalize", note="Final decision after authorized exception.")
    assert record(client, manager, item)["audit"][-2]["action"] == "early_annual_approval"


@pytest.fixture
def disposable_review_database(test_database):
    if os.environ.get("TEST_DISPOSABLE_POSTGRES") != "1":
        pytest.skip("Requires TEST_DISPOSABLE_POSTGRES=1 on a disposable server.")
    assert test_database.url.host == "127.0.0.1" and test_database.url.port not in (5432, 5433)
    name = "teyvatcore_ppr_" + uuid4().hex
    with test_database.connect().execution_options(isolation_level="AUTOCOMMIT") as db:
        db.exec_driver_sql(f'CREATE DATABASE "{name}"')
    engine = create_engine(test_database.url.set(database=name))
    migration_dir = Path(__file__).resolve().parents[1] / "migrations"
    try:
        Base.metadata.create_all(engine)
        with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as db:
            for migration in sorted(migration_dir.glob("00[2-9]_*.sql")):
                db.exec_driver_sql(migration.read_text(encoding="utf-8"), execution_options={"no_parameters": True})
        yield engine, (migration_dir / "010_performance_evaluations.sql").read_text(encoding="utf-8")
    finally:
        engine.dispose()
        with test_database.connect().execution_options(isolation_level="AUTOCOMMIT") as db:
            db.exec_driver_sql(f'DROP DATABASE "{name}" WITH (FORCE)')


def test_ppr_migration_upgrade_retry_and_transaction_rollback(disposable_review_database):
    engine, migration = disposable_review_database
    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as db:
        db.exec_driver_sql("""
            INSERT INTO employees(id,email,full_name,hashed_password,role,is_active)
            VALUES (99,'keep@example.com','Preserved fixture','unused','employee',true)
        """)
        with pytest.raises(DBAPIError, match="ppr_missing_table"):
            db.exec_driver_sql(migration.rstrip().removesuffix("COMMIT;") +
                               "SELECT * FROM ppr_missing_table; COMMIT;", execution_options={"no_parameters": True})
        db.exec_driver_sql("ROLLBACK")
        assert db.scalar(text("SELECT to_regclass('public.ppr_evaluations')")) is None
        for _ in range(2):
            db.exec_driver_sql(migration, execution_options={"no_parameters": True})
        assert db.scalar(text("SELECT count(*) FROM ppr_templates")) == 3
        assert db.scalar(text("SELECT full_name FROM employees WHERE id=99")) == "Preserved fixture"


def test_two_connections_cannot_finalize_the_same_evaluation_twice(disposable_review_database, monkeypatch):
    engine, migration = disposable_review_database
    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as db:
        db.exec_driver_sql(migration, execution_options={"no_parameters": True})
        db.exec_driver_sql((Path(__file__).resolve().parents[1] / "migrations" /
                            "011_ppr_review_cycles.sql").read_text(encoding="utf-8"),
                           execution_options={"no_parameters": True})
        db.exec_driver_sql((Path(__file__).resolve().parents[1] / "migrations" /
                            "012_ppr_reviewer_authority.sql").read_text(encoding="utf-8"),
                           execution_options={"no_parameters": True})
    set_business_clock(monkeypatch, lambda: date(2027, 1, 5))
    with Session(engine, expire_on_commit=False) as db:
        author, assigned = [Employee(email=f"{name}@example.com", full_name=name, role="manager",
                                     hashed_password="unused", is_active=True) for name in ("author", "reviewer")]
        db.add_all([author, assigned])
        db.flush()
        db.execute(text("""
            INSERT INTO employee_employment(employee_id,hire_date,reporting_manager_id)
            VALUES (:id,'2020-01-01',:reviewer)
        """), {"id": author.id, "reviewer": assigned.id})
        db.execute(text("INSERT INTO ppr_review_cycles VALUES ('2026-Q4',true)"))
        db.execute(text("""
            INSERT INTO ppr_individual_reviewers(subject_id,reviewer_id,designated_by)
            VALUES (:id,:reviewer,:reviewer)
        """), {"id": author.id, "reviewer": assigned.id})
        db.commit()

    def isolated():
        with Session(engine) as db:
            yield db

    monkeypatch.setitem(app.dependency_overrides, get_db, isolated)
    with TestClient(app) as api:
        item = evaluation(api, author, "manager", year=2026, quarter=4)
        draft = record(api, author, item)
        action(api, author, item, 1, "submit", assessment=assessment(draft))
        action(api, assigned, item, 2, "begin_review")
        action(api, assigned, item, 3, "review", review=reviewer_terms(draft))
        barrier = Barrier(2)

        def finalize():
            barrier.wait(timeout=10)
            return api.post(f"/performance/{item}/actions", headers=headers(assigned),
                            json={"action": "finalize", "version": 4, "note": "Final review."}).status_code

        with ThreadPoolExecutor(max_workers=2) as pool:
            pending = [pool.submit(finalize) for _ in range(2)]
            assert sorted(result.result(timeout=20) for result in pending) == [200, 409]
        final = record(api, author, item)
        assert final["status"] == "FINALIZED_LOCKED"
        assert [event["action"] for event in final["audit"]].count("finalize") == 1


def test_cycle_migration_preserves_finalized_reviews(disposable_review_database):
    engine, migration = disposable_review_database
    cycle_migration = (Path(__file__).resolve().parents[1] / "migrations" /
                       "011_ppr_review_cycles.sql").read_text(encoding="utf-8")
    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as db:
        db.exec_driver_sql(migration, execution_options={"no_parameters": True})
        db.exec_driver_sql("""
            INSERT INTO employees(id,email,full_name,hashed_password,role,is_active) VALUES
            (90,'subject@example.com','Subject','unused','employee',true),
            (91,'reviewer@example.com','Reviewer','unused','manager',true);
            INSERT INTO ppr_evaluations(track,subject_id,subject_name,reviewer_id,reviewer_authority,
                period_key,period_start,period_end,template_version,status,final_score,final_decision,finalized_at)
            VALUES ('employee',90,'Subject',91,'project_manager','2026-Q4','2026-01-01','2026-12-31',
                1,'FINALIZED_LOCKED',4,'Existing final review',now());
        """, execution_options={"no_parameters": True})
        before = db.scalar(text("SELECT to_jsonb(e) FROM ppr_evaluations e"))
        for _ in range(2):
            db.exec_driver_sql(cycle_migration, execution_options={"no_parameters": True})
        authority_migration = (Path(__file__).resolve().parents[1] / "migrations" /
                               "012_ppr_reviewer_authority.sql").read_text(encoding="utf-8")
        for _ in range(2):
            db.exec_driver_sql(authority_migration, execution_options={"no_parameters": True})
        assert db.scalar(text("SELECT to_jsonb(e) FROM ppr_evaluations e")) == before
        assert db.scalar(text("SELECT count(*) FROM ppr_review_cycles")) == 0
        assert db.scalar(text("SELECT count(*) FROM ppr_review_cycle_events")) == 0
        with pytest.raises(DBAPIError, match="immutable"):
            db.exec_driver_sql("UPDATE ppr_evaluations SET final_score=5")


def test_missing_cycle_migration_returns_readable_error(disposable_review_database, monkeypatch):
    engine, migration = disposable_review_database
    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as db:
        db.exec_driver_sql(migration, execution_options={"no_parameters": True})
    with Session(engine, expire_on_commit=False) as db:
        employee = Employee(email="schema-probe@example.com", full_name="Schema probe",
                            role="employee", hashed_password="unused", is_active=True)
        db.add(employee)
        db.commit()

    def isolated():
        with Session(engine) as db:
            yield db

    monkeypatch.setitem(app.dependency_overrides, get_db, isolated)
    origin = "http://localhost:5173"
    browser_headers = {**headers(employee), "Origin": origin}
    with TestClient(app) as api:
        response = api.get("/performance/options", headers=browser_headers)
        assert "migration 011" in checked(response, 503)["detail"]
        assert response.headers["access-control-allow-origin"] == origin
        checked(api.post("/performance", headers=browser_headers,
                         json={"track": "employee", "year": 2026, "quarter": 4}), 503)
        assert checked(api.get("/performance", headers=browser_headers)) == []
        checked(api.get("/performance/options"), 401)


def legacy_authority_draft(db, subject, assigned, quarter=3):
    item = db.scalar(text("""
        INSERT INTO ppr_evaluations(track,subject_id,subject_name,reviewer_id,reviewer_authority,
            period_key,period_start,period_end,template_version,self_assessment)
        VALUES ('employee',:subject,'Subject',:reviewer,'project_manager',:period,'2026-01-01','2026-12-31',
                1,'{"comments":"Draft content to preserve"}')
        RETURNING id
    """), {"subject": subject.id, "reviewer": assigned.id, "period": f"2026-Q{quarter}"})
    workflow.audit(db, item, subject.id, "created", None, "DRAFT",
                      {"authority": "project_manager", "reviewer_id": assigned.id})
    return item


def test_authority_correction_rejects_unauthorized_stale_or_unverified_requests(client, db_session, review_people):
    employee, other, manager, line, _, admin, _, _ = review_people
    item = legacy_authority_draft(db_session, employee, manager)
    path = f"/performance/administration/evaluations/{item}/correct-reviewer-authority"
    body = {"version": 1, "subject_id": employee.id, "reviewer_id": manager.id, "reason": "Correct legacy label."}
    for actor in (employee, manager):
        checked(client.post(path, headers=headers(actor), json=body), 403)
    for changes, code in (({"version": 2}, 409), ({"subject_id": other.id}, 409),
                          ({"reviewer_id": line.id}, 409), ({"reason": "   "}, 422),
                          ({"reviewer_authority": "line_manager"}, 422)):
        checked(client.post(path, headers=headers(admin), json={**body, **changes}), code)
    db_session.execute(text("""
        INSERT INTO ppr_individual_reviewers(subject_id,reviewer_id,designated_by) VALUES (:id,:reviewer,:admin)
    """), {"id": employee.id, "reviewer": manager.id, "admin": admin.id})
    checked(client.post(path, headers=headers(admin), json=body), 409)
    db_session.execute(text("DELETE FROM ppr_individual_reviewers WHERE subject_id=:id"), {"id": employee.id})
    db_session.execute(text("UPDATE ppr_evaluations SET status='SUBMITTED' WHERE id=:id"), {"id": item})
    checked(client.post(path, headers=headers(admin), json=body), 409)
    db_session.execute(text("""
        UPDATE ppr_evaluations SET status='FINALIZED_LOCKED',final_score=4,final_decision='Final',finalized_at=now()
        WHERE id=:id
    """), {"id": item})
    checked(client.post(path, headers=headers(admin), json=body), 409)
    assert [event["action"] for event in record(client, employee, item)["audit"]] == ["created"]


def test_authority_correction_rolls_back_and_serializes(disposable_review_database, monkeypatch):
    engine, migration = disposable_review_database
    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as db:
        db.exec_driver_sql(migration, execution_options={"no_parameters": True})
        migrations = Path(__file__).resolve().parents[1] / "migrations"
        for file in sorted(migrations.glob("01[12]_*.sql")):
            db.exec_driver_sql(file.read_text(encoding="utf-8"), execution_options={"no_parameters": True})
    with Session(engine, expire_on_commit=False) as db:
        author, assigned, admin = [Employee(email=f"{role}@example.com", full_name=role, role=role,
                                             hashed_password="unused", is_active=True)
                                   for role in ("employee", "manager", "admin")]
        db.add_all([author, assigned, admin])
        db.flush()
        db.execute(text("""
            INSERT INTO employee_employment(employee_id,hire_date,reporting_manager_id)
            VALUES (:id,'2023-01-01',:reviewer)
        """), {"id": author.id, "reviewer": assigned.id})
        item = legacy_authority_draft(db, author, assigned)
        db.execute(text("ALTER TABLE ppr_audit_events ADD CHECK (action<>'reviewer_authority_corrected')"))
        db.commit()

    def isolated():
        with Session(engine) as db:
            yield db

    monkeypatch.setitem(app.dependency_overrides, get_db, isolated)
    path = f"/performance/administration/evaluations/{item}/correct-reviewer-authority"
    payload = {"version": 1, "subject_id": author.id, "reviewer_id": assigned.id, "reason": "Correct legacy label."}
    with TestClient(app, raise_server_exceptions=False) as api:
        before = record(api, author, item)
        assert api.post(path, headers=headers(admin), json=payload).status_code == 500
        assert record(api, author, item) == before
        with engine.begin() as db:
            db.execute(text("ALTER TABLE ppr_audit_events DROP CONSTRAINT ppr_audit_events_action_check"))
        barrier = Barrier(2)

        def send():
            barrier.wait(timeout=10)
            return api.post(path, headers=headers(admin), json=payload).status_code

        with ThreadPoolExecutor(max_workers=2) as pool:
            requests = [pool.submit(send) for _ in range(2)]
            assert sorted(call.result(timeout=20) for call in requests) == [200, 409]
        after = record(api, author, item)
        correction = after.pop("audit")[-1]
        original = before.pop("audit")
        assert record(api, author, item)["audit"][:-1] == original
        assert after == {**before, "version": 2, "reviewer_authority": "reporting_manager"}
        assert correction["action"] == "reviewer_authority_corrected"
        assert correction["actor_id"] == admin.id
        assert correction["from_status"] == correction["to_status"] == "DRAFT"
        assert correction["details"] == {"previous_authority": "project_manager",
                                         "corrected_authority": "reporting_manager",
                                         "reviewer_id": assigned.id, "reason": payload["reason"]}


@pytest.mark.parametrize(("quarter", "start", "deadline", "discuss", "counter"), [
    (3, date(2026, 10, 1), date(2026, 12, 1), date(2026, 12, 2), date(2026, 12, 16)),
    (4, date(2027, 1, 1), date(2027, 3, 1), date(2027, 3, 2), date(2027, 3, 16)),
])
def test_admin_personal_fiscal_review_and_separate_exception_authority(
        client, db_session, review_people, monkeypatch, quarter, start, deadline, discuss, counter):
    _, other, manager, _, _, admin, _, _ = review_people
    db_session.execute(text("""
        INSERT INTO employee_employment(employee_id,hire_date,reporting_manager_id)
        VALUES (:id,'2023-01-01',:reviewer)
    """), {"id": admin.id, "reviewer": manager.id})
    set_business_clock(monkeypatch, lambda: start)
    assert checked(client.get("/performance/options", headers=headers(admin)))["tracks"] == ["employee"]
    checked(client.get("/performance/administration/cycles", headers=headers(admin)))
    checked(client.get("/performance/administration/cycles", headers=headers(manager)), 403)
    item = evaluation(client, admin, "employee", year=2026, quarter=quarter, calendar="fiscal")
    draft = record(client, admin, item)
    assert draft["reviewer_id"] == manager.id
    assert draft["period_key"] == f"FY2026-Q{quarter}"
    checked(client.get(f"/performance/{item}", headers=headers(other)), 404)
    set_business_clock(monkeypatch, lambda: deadline)
    action(client, admin, item, 1, "submit", assessment=assessment(draft))
    action(client, manager, item, 2, "begin_review", 409)
    set_business_clock(monkeypatch, lambda: discuss)
    action(client, manager, item, 2, "begin_review")
    action(client, manager, item, 3, "discussion", discussion={"kind": "exception", "notes": "Written feedback agreed."})
    action(client, manager, item, 4, "review", review=reviewer_terms(draft))
    action(client, manager, item, 5, "finalize", 409, note="Not yet in final approval window.")
    set_business_clock(monkeypatch, lambda: counter)
    action(client, manager, item, 5, "finalize", note="Reviewed the evidence and confirmed the final rating.")
    assert record(client, admin, item)["status"] == "FINALIZED_LOCKED"


def test_fiscal_assignment_and_personal_reviews_are_separate_and_late_actions_are_audited(
        client, review_people, monkeypatch):
    employee, _, manager, _, _, admin, project, assignment = review_people
    set_business_clock(monkeypatch, lambda: date(2026, 10, 1))
    options = checked(client.get("/performance/options", headers=headers(employee)))
    assert options["quarterly_assignments"] == [{"id": assignment.id, "name": project.name}]
    payload = {"year": 2026, "quarter": 3, "calendar": "fiscal"}
    personal = evaluation(client, employee, "employee", **payload)
    project_contribution = evaluation(client, employee, "employee", assignment_id=assignment.id, **payload)
    assert record(client, employee, personal)["assignment_id"] is None
    assert record(client, employee, project_contribution)["assignment_id"] == assignment.id
    checked(client.get(f"/performance/{personal}", headers=headers(admin)), 404)
    checked(client.put(f"/performance/administration/individuals/{employee.id}/reviewer",
                       headers=headers(admin), json={"reviewer_id": admin.id}), 403)
    checked(client.put(f"/performance/administration/projects/{project.id}/reviewer",
                       headers=headers(admin), json={"reviewer_id": admin.id}), 403)
    action(client, admin, personal, 1, "reassign", 403, reviewer_id=admin.id, note="Self-assignment attempt.")

    set_business_clock(monkeypatch, lambda: date(2027, 1, 2))
    draft = record(client, employee, personal)
    assert draft["status"] == "DRAFT" and draft["in_window_actions"] == []
    action(client, employee, personal, 1, "submit", 409, assessment=assessment(draft))
    endpoint = f"/performance/administration/evaluations/{personal}/fiscal-deadline-exception"
    exception = {"phase": "self_evaluation", "until": "2027-01-04", "reason": "Documented service outage."}
    checked(client.post(endpoint, json=exception, headers=headers(manager)), 403)
    checked(client.post(endpoint, json=exception, headers=headers(admin)), 204)
    action(client, employee, project_contribution, 1, "submit", 409, assessment=assessment(draft))
    action(client, employee, personal, 1, "submit", assessment=assessment(draft))
    events = record(client, employee, personal)["audit"]
    assert events[1]["actor_id"] == admin.id
    assert events[1]["details"] == {**exception, "original_deadline": "2026-12-01", "previous_deadline": "2026-12-01"}
    post = evaluation(client, employee, "employee", post_project=True, assignment_id=assignment.id)
    assert record(client, employee, post)["period_key"] == f"assignment-{assignment.id}"


def test_fiscal_calendar_covers_leap_days_and_has_no_phase_overlap():
    from datetime import timedelta

    assert calendar_rules.fiscal_quarter(2023, 4) == (date(2024, 1, 1), date(2024, 3, 31))
    assert calendar_rules.current_fiscal_quarter(date(2024, 3, 31)) == (2023, 4)
    assert calendar_rules.current_fiscal_quarter(date(2024, 4, 1)) == (2024, 1)
    phases = list(calendar_rules.fiscal_schedule(2023, 4).values())
    assert all(a[1] + timedelta(days=1) == b[0] for a, b in zip(phases, phases[1:]))
    assert [(end - start).days + 1 for start, end in phases[1:]] == [14, 14, 2]


def test_fiscal_project_review_preserves_area_head_and_discussion_requirement(client, db_session, review_people, monkeypatch):
    _, _, manager, _, area, admin, project, _ = review_people
    checked(client.put(f"/performance/administration/projects/{project.id}/reviewer",
                       headers=headers(admin), json={"reviewer_id": area.id}), 204)
    set_business_clock(monkeypatch, lambda: date(2026, 10, 1))
    options = checked(client.get("/performance/options", headers=headers(manager)))
    assert "employee" in options["tracks"]
    assert project.id in options["periods"][0]["project_ids"]
    unstaffed = Project(name="Unstaffed fiscal project", created_by=manager.id, source="manager",
                        status="ACTIVE", start_date=date(2026, 9, 1), end_date=date(2026, 12, 20))
    db_session.add(unstaffed)
    db_session.flush()
    checked(client.put(f"/performance/administration/projects/{unstaffed.id}/reviewer",
                       headers=headers(admin), json={"reviewer_id": area.id}), 204)
    checked(client.post("/performance", headers=headers(manager), json={
        "track": "project", "year": 2026, "quarter": 3, "calendar": "fiscal", "project_id": unstaffed.id,
    }), 422)
    item = evaluation(client, manager, "project", year=2026, quarter=3, calendar="fiscal", project_id=project.id)
    draft = record(client, manager, item)
    assert draft["reviewer_authority"] == "area_head"
    checked(client.get(f"/performance/{item}", headers=headers(admin)), 404)
    action(client, manager, item, 1, "submit", assessment=assessment(draft))
    set_business_clock(monkeypatch, lambda: date(2026, 12, 2))
    action(client, area, item, 2, "begin_review")
    action(client, area, item, 3, "discussion", discussion={
        "kind": "consultation", "completed": True, "notes": "Reviewed project delivery evidence."})
    action(client, area, item, 4, "review", review=reviewer_terms(draft))
    set_business_clock(monkeypatch, lambda: date(2026, 12, 16))
    action(client, area, item, 5, "finalize", note="Confirmed delivery and project outcomes.")
    assert record(client, manager, item)["status"] == "FINALIZED_LOCKED"


@pytest.mark.parametrize("quarter,track,assignment_review", [
    (3, "employee", False), (4, "employee", False),
    (3, "employee", True), (4, "employee", True),
    (3, "project", False), (4, "project", False),
])
def test_late_fiscal_review_fast_tracks_without_skipping_safeguards(
        client, db_session, review_people, monkeypatch, quarter, track, assignment_review):
    employee, outsider, owner, _, area, admin, project, assignment = review_people
    checked(client.put(f"/performance/administration/projects/{project.id}/reviewer",
                       headers=headers(admin), json={"reviewer_id": area.id}), 204)
    if quarter == 4:
        project.status = "ACTIVE"
        project.end_date = date(2027, 3, 31)
        db_session.flush()
        db_session.execute(text("""
            UPDATE employee_projects SET end_date='2027-03-31', assignment_status='ACTIVE', effective_end_date=NULL
            WHERE id=:id
        """), {"id": assignment.id})
    business_day = date(2026, 12, 10) if quarter == 3 else date(2027, 3, 20)
    set_business_clock(monkeypatch, lambda: business_day)
    author, reviewer = (owner, area) if track == "project" else (employee, owner)
    source = {"project_id": project.id} if track == "project" else (
        {"assignment_id": assignment.id} if assignment_review else {})
    choices = checked(client.get("/performance/options", headers=headers(author)))
    fiscal = next(period for period in choices["periods"] if period.get("calendar") == "fiscal")
    assert fiscal["submission_deadline"] == ("2026-12-01" if quarter == 3 else "2027-03-01")
    item = evaluation(client, author, track, calendar="fiscal", year=2026, quarter=quarter, **source)
    draft = record(client, author, item)
    assert draft["reviewer_id"] == reviewer.id and draft["submission"] is None
    checked(client.get(f"/performance/{item}", headers=headers(reviewer)), 404)
    action(client, author, item, 1, "save", assessment=assessment(draft))
    action(client, author, item, 2, "submit", assessment=assessment(draft))
    submitted = record(client, author, item)
    assert not submitted["overdue"]
    assert submitted["submission"] == {
        "late": True, "original_deadline": fiscal["submission_deadline"],
        "submitted_at": submitted["audit"][-1]["occurred_at"],
    }
    assert next(row for row in checked(client.get("/performance", headers=headers(reviewer))) if row["id"] == item)["late"]
    action(client, outsider, item, 3, "begin_review", 404)
    action(client, reviewer, item, 3, "begin_review")
    terms = reviewer_terms(draft)
    if quarter == 4:
        adjusted = next(iter(terms["ratings"]))
        terms["ratings"][adjusted] = 4
        terms["reasons"] = {adjusted: "Documented reviewer evidence."}
    action(client, reviewer, item, 4, "review", review=terms)
    action(client, author, item, 5, "respond", 409, note="No discussion yet.")
    discussion = ({"kind": "consultation" if track == "project" else "in_person", "completed": True,
                   "notes": "Discussed the evidence and recorded the author's questions."}
                  if quarter == 4 else {"kind": "exception",
                                        "notes": "The author and reviewer agreed to discuss the evidence in writing."})
    action(client, reviewer, item, 5, "discussion", discussion=discussion)
    action(client, reviewer, item, 6, "finalize", 409, note="Counterremarks are outstanding.")
    action(client, author, item, 6, "respond", note="Reviewed the decision and supporting evidence.")
    action(client, reviewer, item, 7, "finalize", note="Final decision considers the author's response.")
    locked = record(client, author, item)
    assert locked["status"] == "FINALIZED_LOCKED"
    assert locked["submission"] == submitted["submission"]
    assert not any(event["action"] == "fiscal_deadline_exception" for event in locked["audit"])
    action(client, reviewer, item, 8, "discussion", 409, discussion={
        "kind": "exception", "notes": "Attempt to revise a finalized review."})


def test_fiscal_last_day_allows_late_creation_but_rejects_new_drafts_after_closure(
        client, review_people, monkeypatch):
    employee, other, reviewer, _, _, _, _, _ = review_people
    payload = {"calendar": "fiscal", "year": 2026, "quarter": 3}
    set_business_clock(monkeypatch, lambda: date(2026, 12, 31))
    item = evaluation(client, employee, "employee", **payload)
    draft = record(client, employee, item)
    action(client, employee, item, 1, "submit", assessment=assessment(draft))
    set_business_clock(monkeypatch, lambda: date(2027, 1, 1))
    checked(client.post("/performance", headers=headers(other), json={"track": "employee", **payload}), 409)
    action(client, reviewer, item, 2, "begin_review", 409)
    overdue = record(client, employee, item)
    assert overdue["status"] == "SUBMITTED" and overdue["overdue"]
    assert overdue["in_window_actions"] == []


def test_administrator_cannot_change_own_reviewer_via_any_individual_endpoint(client, db_session, review_people):
    _, _, manager, line, area, admin, _, _ = review_people
    db_session.execute(text("""
        INSERT INTO employee_employment(employee_id,hire_date,reporting_manager_id)
        VALUES (:id,'2023-01-01',:reviewer)
    """), {"id": admin.id, "reviewer": manager.id})
    peer = Employee(email="ppr-peer-admin@example.invalid", full_name="Independent Admin",
                    role="admin", hashed_password="unused", is_active=True)
    db_session.add(peer)
    db_session.flush()
    item = evaluation(client, admin, "employee", year=2026, quarter=3)
    initial = record(client, admin, item)
    designation = f"/performance/administration/individuals/{admin.id}/reviewer"
    checked(client.put(designation, headers=headers(admin), json={"reviewer_id": line.id}), 403)
    action(client, admin, item, 1, "reassign", 403, reviewer_id=line.id, note="Conflicted action")
    correction = f"/performance/administration/evaluations/{item}/correct-reviewer-authority"
    checked(client.post(correction, headers=headers(admin), json={
        "version": 1, "subject_id": admin.id, "reviewer_id": manager.id, "reason": "Conflicted action",
    }), 403)
    assert record(client, admin, item) == initial
    assert db_session.scalar(text("SELECT count(*) FROM ppr_individual_reviewers WHERE subject_id=:id"), {"id": admin.id}) == 0
    checked(client.put(designation, headers=headers(peer), json={"reviewer_id": line.id}), 204)
    assert record(client, admin, item)["reviewer_id"] == manager.id
    action(client, peer, item, 1, "reassign", reviewer_id=area.id, note="Independent reviewer change.")
    changed = record(client, admin, item)
    assert changed["reviewer_id"] == area.id and changed["version"] == 2
    assert [event["action"] for event in changed["audit"]] == ["created", "reassign"]
    assert changed["audit"][-1]["actor_id"] == peer.id


@pytest.mark.parametrize("track", ["employee", "manager", "project"])
def test_equivalent_quarters_cannot_create_duplicate_reviews(client, db_session, review_people, monkeypatch, track):
    employee, _, owner, _, area, admin, project, _ = review_people
    actor = employee if track == "employee" else owner
    source = {"project_id": project.id} if track == "project" else {}
    if track == "project":
        checked(client.put(f"/performance/administration/projects/{project.id}/reviewer", headers=headers(admin),
                           json={"reviewer_id": area.id}), 204)
    item = evaluation(client, actor, track, year=2026, quarter=3, **source)
    original = record(client, actor, item)
    set_business_clock(monkeypatch, lambda: date(2026, 9, 10))
    fiscal = {"track": track, "year": 2026, "quarter": 2, "calendar": "fiscal", **source}
    checked(client.post("/performance", headers=headers(actor), json=fiscal), 409)
    assert not any(p["key"] in {"2026-Q3", "FY2026-Q2"} for p in
                   checked(client.get("/performance/options", headers=headers(actor)))["periods"]
                   if (project.id in p["project_ids"] if track == "project" else track in p["individual_tracks"]))
    assert record(client, actor, item) == {**original, "today": "2026-09-10"}

    db_session.execute(text("INSERT INTO ppr_review_cycles VALUES ('2027-Q3',true)"))
    if track == "project":
        project.end_date = date(2027, 12, 15)
        db_session.execute(text("""
            UPDATE employee_projects SET assignment_status='ACTIVE',effective_end_date=NULL,end_date='2027-12-15'
            WHERE project_id=:id
        """), {"id": project.id})
        db_session.flush()
    set_business_clock(monkeypatch, lambda: date(2027, 9, 10))
    legacy = {"track": track, "year": 2027, "quarter": 3, **source}
    assert "active fiscal" in checked(client.post("/performance", headers=headers(actor), json=legacy), 409)["detail"]
    evaluation(client, actor, track, year=2027, quarter=2, calendar="fiscal", **source)
    set_business_clock(monkeypatch, lambda: date(2027, 10, 1))
    assert "equivalent" in checked(client.post("/performance", headers=headers(actor), json=legacy), 409)["detail"]


def test_project_owner_with_admin_role_cannot_change_project_reviewers(client, db_session, review_people):
    employee, _, owner, _, area, admin, project, assignment = review_people
    endpoint = f"/performance/administration/projects/{project.id}/reviewer"
    checked(client.put(endpoint, headers=headers(admin), json={"reviewer_id": area.id}), 204)
    overall = evaluation(client, owner, "project", year=2026, quarter=3, project_id=project.id)
    leadership = evaluation(client, owner, "manager", year=2026, quarter=3)
    contribution = evaluation(client, employee, "employee", post_project=True, assignment_id=assignment.id)
    owner.role = "admin"
    db_session.flush()
    checked(client.put(endpoint, headers=headers(owner), json={"reviewer_id": admin.id}), 403)
    action(client, owner, overall, 1, "reassign", 403, reviewer_id=area.id, note="Conflicted owner")
    action(client, owner, leadership, 1, "reassign", 403, reviewer_id=area.id, note="Conflicted subject")
    action(client, owner, contribution, 1, "reassign", 403, reviewer_id=area.id, note="Conflicted owner")
    assert db_session.scalar(text("SELECT count(*) FROM ppr_audit_events WHERE action='reassign' AND evaluation_id IN (:a,:b,:c)"),
                             {"a": overall, "b": contribution, "c": leadership}) == 0



def test_equivalent_period_creations_serialize_across_fiscal_close(disposable_review_database, monkeypatch):
    engine, migration = disposable_review_database
    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as db:
        db.exec_driver_sql(migration, execution_options={"no_parameters": True})
        for file in sorted((Path(__file__).resolve().parents[1] / "migrations").glob("01[12]_*.sql")):
            db.exec_driver_sql(file.read_text(encoding="utf-8"), execution_options={"no_parameters": True})
    with Session(engine, expire_on_commit=False) as db, db.begin():
        employee, _, _, _, _, _, _, _ = review_people.__wrapped__(db, monkeypatch)

    barrier = Barrier(2)

    def isolated():
        with Session(engine) as db:
            barrier.wait(timeout=10)
            yield db

    business_date = ContextVar("business_date")
    resolve = workflow.resolve_context

    def resolve_on_either_side_of_close(db, actor, payload, **kwargs):
        token = business_date.set(date(2026, 9, 30) if payload.calendar == "fiscal" else date(2026, 10, 1))
        try:
            return resolve(db, actor, payload, **kwargs)
        finally:
            business_date.reset(token)

    set_business_clock(monkeypatch, business_date.get)
    monkeypatch.setattr(workflow, "resolve_context", resolve_on_either_side_of_close)
    monkeypatch.setitem(app.dependency_overrides, get_db, isolated)
    with TestClient(app) as api, ThreadPoolExecutor(max_workers=2) as pool:
        def create(calendar, quarter):
            return api.post("/performance", headers=headers(employee),
                            json={"track": "employee", "calendar": calendar, "year": 2026, "quarter": quarter})

        pending = [pool.submit(create, calendar, quarter) for calendar, quarter in [("fiscal", 2), ("legacy", 3)]]
        responses = [call.result(timeout=20) for call in pending]
        assert sorted(response.status_code for response in responses) == [201, 409]
        assert "equivalent" in next(response for response in responses if response.status_code == 409).json()["detail"]
    with engine.connect() as db:
        assert db.scalar(text("SELECT count(*) FROM ppr_evaluations")) == 1
        assert db.scalar(text("SELECT count(*) FROM ppr_audit_events WHERE action='created'")) == 1


def test_discard_upgrade_atomicity_and_concurrent_requests(disposable_review_database, monkeypatch):
    engine, migration = disposable_review_database
    migrations = Path(__file__).resolve().parents[1] / "migrations"
    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as db:
        db.exec_driver_sql(migration, execution_options={"no_parameters": True})
        for file in sorted(migrations.glob("01[1-5]_*.sql")):
            db.exec_driver_sql(file.read_text(encoding="utf-8"), execution_options={"no_parameters": True})
    with Session(engine, expire_on_commit=False) as db, db.begin():
        employee, *_ = review_people.__wrapped__(db, monkeypatch)

    def isolated():
        with Session(engine) as db:
            yield db

    monkeypatch.setitem(app.dependency_overrides, get_db, isolated)
    with TestClient(app, raise_server_exceptions=False) as api, ThreadPoolExecutor(max_workers=2) as pool:
        terms = {"year": 2026, "quarter": 3}
        original = evaluation(api, employee, "employee", **terms)
        assert not checked(api.get("/performance", headers=headers(employee)))[0]["discardable"]
        action(api, employee, original, 1, "discard", 503)
        with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as db:
            file = migrations / "016_ppr_draft_discard.sql"
            db.exec_driver_sql(file.read_text(encoding="utf-8"), execution_options={"no_parameters": True})
            db.exec_driver_sql("ALTER TABLE ppr_audit_events ADD CONSTRAINT reject_discard_audit CHECK (action <> 'discard')")
        def discard():
            return api.post(f"/performance/{original}/actions", headers=headers(employee),
                            json={"action": "discard", "version": 1})

        assert discard().status_code == 500
        assert (record(api, employee, original)["status"], record(api, employee, original)["version"]) == ("DRAFT", 1)
        with engine.begin() as db:
            db.exec_driver_sql("ALTER TABLE ppr_audit_events DROP CONSTRAINT reject_discard_audit")

        def race(request):
            barrier = Barrier(2)

            def send():
                barrier.wait(timeout=10)
                return request()

            pending = [pool.submit(send) for _ in range(2)]
            return sorted(call.result(timeout=20).status_code for call in pending)

        assert race(discard) == [200, 409]
        assert race(lambda: api.post("/performance", headers=headers(employee),
                                     json={"track": "employee", **terms})) == [201, 409]
    with engine.connect() as db:
        assert db.execute(text("SELECT status,version FROM ppr_evaluations ORDER BY id")).all() == [
            ("DISCARDED", 2), ("DRAFT", 1)]
        assert db.scalar(text("SELECT count(*) FROM ppr_audit_events WHERE action='discard'")) == 1


@pytest.mark.parametrize("scope", ["individuals", "projects"])
def test_designation_history_records_initial_and_ordered_replacements(client, db_session, review_people, scope):
    employee, _, owner, line, area, admin, project, _ = review_people
    target = employee.id if scope == "individuals" else project.id
    route = f"/performance/administration/{scope}/{target}/reviewer"
    history = route + "-history"
    checked(client.get(history), 401)
    checked(client.get(history, headers=headers(line)), 403)
    checked(client.put(route, headers=headers(line), json={"reviewer_id": area.id}), 403)
    checked(client.put(route, headers=headers(admin), json={"reviewer_id": employee.id}), 422 if scope == "individuals" else 409)
    checked(client.put(route, headers=headers(admin), json={"reviewer_id": admin.id}), 403)
    conflict_route = f"/performance/administration/individuals/{admin.id}/reviewer"
    if scope == "projects":
        owner.role = "admin"
        db_session.flush()
        conflict_route = route
    checked(client.put(conflict_route, headers=headers(owner if scope == "projects" else admin),
                       json={"reviewer_id": line.id}), 403)
    assert checked(client.get(history, headers=headers(admin)))["events"] == []

    for person in (line, area, line, line):
        checked(client.put(route, headers=headers(admin), json={"reviewer_id": person.id}), 204)

    first_page = checked(client.get(history, headers=headers(admin), params={"limit": 2}))
    second_page = checked(client.get(history, headers=headers(admin), params={"limit": 2, "before_id": first_page["next_before_id"]}))
    assert second_page["next_before_id"] is None
    events = list(reversed(first_page["events"] + second_page["events"]))
    assert [(event["action"], event["previous_reviewer_id"], event["new_reviewer_id"]) for event in events] == [
        ("initial_designation", None, line.id), ("replacement", line.id, area.id), ("replacement", area.id, line.id),
    ]
    for event in events:
        assert set(event) == {"id", "designation_type", "subject_id", "project_id", "evaluation_period", "review_types",
                              "previous_reviewer_id", "new_reviewer_id", "actor_id", "occurred_at", "action"}
        assert event["actor_id"] == admin.id and event["occurred_at"]
        assert event["evaluation_period"] == "all_periods"
        if scope == "individuals":
            assert (event["designation_type"], event["subject_id"], event["project_id"]) == ("individual", target, None)
            assert event["review_types"] == ["employee_recurring", "manager_recurring"]
        else:
            assert (event["designation_type"], event["subject_id"], event["project_id"]) == ("project", None, target)
            assert event["review_types"] == ["overall_project_recurring", "overall_project_post_completion"]


@pytest.mark.parametrize("scope", ["individuals", "projects"])
def test_designation_history_upgrade_rollback_and_concurrent_replacements(
        disposable_review_database, monkeypatch, scope):
    engine, migration = disposable_review_database
    migration_dir = Path(__file__).resolve().parents[1] / "migrations"
    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as db:
        db.exec_driver_sql(migration, execution_options={"no_parameters": True})
        db.exec_driver_sql((migration_dir / "011_ppr_review_cycles.sql").read_text(encoding="utf-8"),
                           execution_options={"no_parameters": True})

    with Session(engine, expire_on_commit=False) as db, db.begin():
        employee, _, _, line, area, admin, project, _ = review_people.__wrapped__(db, monkeypatch)
        other_admin = Employee(email="peer-admin@example.test", full_name="Peer Admin",
                               hashed_password="unused", role="admin", is_active=True)
        next_reviewer = Employee(email="next-reviewer@example.test", full_name="Next Reviewer",
                                 hashed_password="unused", role="manager", is_active=True)
        db.add_all([other_admin, next_reviewer])
        if scope == "individuals":
            table, key, target = "ppr_individual_reviewers", "subject_id", employee.id
        else:
            table, key, target = "ppr_project_reviewers", "project_id", project.id
        db.execute(text(f"INSERT INTO {table}({key},reviewer_id,designated_by) VALUES(:id,:reviewer,:actor)"),
                   {"id": target, "reviewer": line.id, "actor": admin.id})

    def isolated():
        with Session(engine) as db:
            yield db

    monkeypatch.setitem(app.dependency_overrides, get_db, isolated)
    base = f"/performance/administration/{scope}/{target}/reviewer"
    active_sql = text(f"SELECT reviewer_id,designated_by,designated_at FROM {table} WHERE {key}=:id")
    with TestClient(app, raise_server_exceptions=False) as api:
        checked(api.put(base, headers=headers(admin), json={"reviewer_id": area.id}), 503)
        checked(api.get(base + "-history", headers=headers(admin)), 503)
        with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as db:
            baseline = db.execute(active_sql, {"id": target}).one()
            history_sql = (migration_dir / "014_ppr_reviewer_designation_history.sql").read_text(encoding="utf-8")
            for _ in range(2):
                db.exec_driver_sql(history_sql, execution_options={"no_parameters": True})
            assert db.execute(active_sql, {"id": target}).one() == baseline
        assert checked(api.get(base + "-history", headers=headers(admin)))["events"] == []
        with engine.begin() as db:
            db.execute(text("ALTER TABLE ppr_reviewer_designation_history ADD CONSTRAINT reject_test_history CHECK (false)"))
        assert api.put(base, headers=headers(admin), json={"reviewer_id": area.id}).status_code == 500
        with engine.begin() as db:
            assert db.execute(active_sql, {"id": target}).one() == baseline
            db.execute(text("ALTER TABLE ppr_reviewer_designation_history DROP CONSTRAINT reject_test_history"))
        assert checked(api.get(base + "-history", headers=headers(admin)))["events"] == []

        barrier = Barrier(2)

        def replace(actor, assigned):
            barrier.wait(timeout=10)
            return api.put(base, headers=headers(actor), json={"reviewer_id": assigned.id})

        with ThreadPoolExecutor(max_workers=2) as pool:
            requests = [pool.submit(replace, actor, assigned) for actor, assigned in ((admin, area), (other_admin, next_reviewer))]
            assert [request.result(timeout=20).status_code for request in requests] == [204, 204]
        events = checked(api.get(base + "-history", headers=headers(admin)))["events"]
        latest, earlier = events
        assert {event["actor_id"] for event in events} == {admin.id, other_admin.id}
        assert {event["new_reviewer_id"] for event in events} == {next_reviewer.id, area.id}
        assert latest["action"] == earlier["action"] == "replacement"
        assert earlier["previous_reviewer_id"] == line.id
        assert latest["previous_reviewer_id"] == earlier["new_reviewer_id"]
        with engine.connect() as db:
            active = db.execute(active_sql, {"id": target}).one()
            assert (active.reviewer_id, active.designated_by) == (latest["new_reviewer_id"], latest["actor_id"])
            for statement in ("UPDATE ppr_reviewer_designation_history SET action=action",
                              "DELETE FROM ppr_reviewer_designation_history", "TRUNCATE ppr_reviewer_designation_history"):
                with pytest.raises(DBAPIError, match="immutable"), db.begin_nested():
                    db.execute(text(statement))
