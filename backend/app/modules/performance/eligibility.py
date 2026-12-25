"""Resolve review eligibility, options, and reviewer context."""

from fastapi import HTTPException

from app.core.authorization import Permission, enforce_permission, has_permission, privileged_roles_for
from app.modules.employment_authority import EmploymentAuthority, workforce_access
from app.modules.manager.assignment_lifecycle import today_in_manila
from app.modules.manager.assignments import rows

from .fiscal import (current_fiscal_quarter, cycle_start, equivalent_review_keys,
                     fiscal_governs_legacy_period, fiscal_quarter, fiscal_schedule, period)


REVIEWER_ROLES = list(privileged_roles_for(Permission.PERFORMANCE_REVIEW))
ASSIGNMENT_REVIEWER_ROLES = [role for role in REVIEWER_ROLES
                            if role in privileged_roles_for(Permission.PERFORMANCE_TRACK_MANAGE)]


def fail(code, message):
    raise HTTPException(code, message)


def require_open_cycle(db, key):
    if not select_one(db, """
        SELECT cycle_key FROM ppr_review_cycles WHERE cycle_key=:key AND is_open FOR SHARE
    """, key=key):
        fail(409, "This review cycle is closed. Contact a performance administrator.")


def require_authority_schema(db):
    if not select_one(db, """
        SELECT 1 FROM pg_constraint WHERE conrelid=to_regclass('public.ppr_evaluations')
          AND conname='ppr_evaluations_reviewer_authority_values' AND convalidated
    """):
        fail(503, "Reviewer authority requires database migration 012. Contact your administrator.")


def employment_record(db, actor, *, reconciled=False):
    return select_one(db, """
        SELECT e.id AS subject_id,h.hire_date,h.separation_date,h.reporting_manager_id,d.reviewer_id AS designated_reviewer_id
        FROM employees e LEFT JOIN employee_employment h ON h.employee_id=e.id
        LEFT JOIN ppr_individual_reviewers d ON d.subject_id=e.id
        WHERE e.id=:actor AND (h.employee_id IS NOT NULL OR :reconciled)
    """, actor=actor, reconciled=reconciled)


def individual_authority(db, employment, track, period_end):
    designated = employment.designated_reviewer_id
    designation_authority = "line_manager" if track == "manager" else "designated_reviewer"
    if designated is not None and designated != employment.subject_id:
        authorized = select_one(db, """
            SELECT id FROM employees WHERE id=:id AND is_active
            AND lower(role)=ANY(CAST(:roles AS text[]))
        """, id=designated, roles=REVIEWER_ROLES)
        authority = EmploymentAuthority(db, designated)
        if authorized and workforce_access(db,designated) and workforce_access(db,designated,period_end) and (not authority.reconciled or authority.covers(period_end, period_end)):
            return designated, designation_authority
    subject_authority = EmploymentAuthority(db, employment.subject_id)
    official = subject_authority.reporting_manager(period_end)
    if official is not None:
        manager = select_one(db, "SELECT id FROM employees WHERE id=:id AND is_active AND lower(role)='manager'", id=official)
        if manager and official != employment.subject_id and workforce_access(db,official) and workforce_access(db,official,period_end) and EmploymentAuthority(db, official).reporting_manager_eligible_on(period_end):
            return official, "reporting_manager"
        return None, "reporting_manager"
    if subject_authority.official_reporting_defined(period_end):
        return None, "reporting_manager"
    # Preserve the existing designated-only manager track and fail-closed
    # legacy behavior when an explicit designation has become invalid.
    if designated is not None or track == "manager":
        return None, designation_authority
    fallback=employment.reporting_manager_id
    return (fallback if fallback is not None and workforce_access(db,fallback) and workforce_access(db,fallback,period_end) else None), "reporting_manager"


def overlaps(employment, start, end):
    return bool(employment and employment.hire_date and employment.hire_date <= end and
                (employment.separation_date is None or employment.separation_date >= start))


def select_one(db, sql, **params):
    return rows(db, sql, **params).first()


def require_admin(actor):
    enforce_permission(actor, Permission.PERFORMANCE_ADMINISTER,
                       detail="Performance administration requires an administrator.")


def performance_admin(actor):
    return has_permission(actor.role, Permission.PERFORMANCE_ADMINISTER, active=actor.is_active)


def require_independent_reviewer_change(db, actor_id, subject_id, project_id=None, reviewer_id=None):
    if actor_id in (subject_id, reviewer_id) or (project_id is not None and select_one(db, """
        SELECT 1 FROM projects WHERE id=:project AND created_by=:actor FOR SHARE
    """, project=project_id, actor=actor_id)):
        fail(403, "A different administrator must handle this reviewer change.")


def manager_account(actor):
    return has_permission(actor.role, Permission.PERFORMANCE_TRACK_MANAGE, active=actor.is_active)


def reviewer_account(actor):
    return has_permission(actor.role, Permission.PERFORMANCE_REVIEW, active=actor.is_active)


def reviewer(db, employee_id, subject_id, authority=None):
    if employee_id == subject_id:
        fail(422, "The reviewer must be different from the assessment author.")
    result = select_one(db, """
        SELECT id FROM employees WHERE id=:id AND is_active AND lower(role)=ANY(CAST(:reviewer_roles AS text[]))
    """, id=employee_id, reviewer_roles=ASSIGNMENT_REVIEWER_ROLES if authority == "project_manager" else REVIEWER_ROLES)
    if result is None or not workforce_access(db,employee_id):
        fail(409, "An active and authorized reviewer must be designated before continuing.")
    return result.id


ASSIGNMENTS = """
SELECT x.id,x.start_date,
       CASE WHEN x.assignment_status='COMPLETED' THEN x.effective_end_date ELSE x.end_date END AS end_date,
       p.id AS project_id,p.name,p.created_by
FROM employee_projects x JOIN projects p ON p.id=x.project_id
WHERE x.employee_id=:actor AND p.source='manager' AND x.start_date IS NOT NULL
  AND ((x.assignment_status='COMPLETED' AND x.effective_end_date BETWEEN x.start_date AND :today)
    OR (p.status='COMPLETED' AND x.assignment_status='ACTIVE' AND x.source_invitation_id IS NOT NULL
        AND x.end_date BETWEEN x.start_date AND :today))
"""

QUARTER_ASSIGNMENT_INTERVAL = """(x.assignment_status='ACTIVE' OR (x.assignment_status='COMPLETED' AND x.effective_end_date IS NOT NULL))
  AND x.start_date <= :end AND COALESCE(x.effective_end_date,x.end_date) >= :start
  AND x.start_date <= COALESCE(x.effective_end_date,x.end_date)
"""


QUARTER_ASSIGNMENTS = """
SELECT x.id,x.start_date,COALESCE(x.effective_end_date,x.end_date) AS end_date,
       p.id AS project_id,p.name,p.created_by
FROM employee_projects x JOIN projects p ON p.id=x.project_id
JOIN employees owner ON owner.id=p.created_by AND owner.is_active
    AND lower(owner.role)=ANY(CAST(:reviewer_roles AS text[]))
WHERE x.employee_id=:actor AND p.source='manager'
  AND """ + QUARTER_ASSIGNMENT_INTERVAL

def staffed_project_ids(db, actor_id, start, end):
    return {row.project_id for row in rows(db, """
        SELECT DISTINCT x.project_id FROM employee_projects x JOIN projects p ON p.id=x.project_id
        WHERE p.created_by=:actor AND p.source='manager' AND
    """ + QUARTER_ASSIGNMENT_INTERVAL, actor=actor_id, start=start, end=end)}


PROJECTS = """
SELECT p.id,p.name,p.start_date,p.end_date,p.status,p.created_by,g.reviewer_id
FROM projects p LEFT JOIN ppr_project_reviewers g ON g.project_id=p.id
WHERE p.created_by=:actor AND p.source='manager'
"""


def available_options(db, actor):
    today = today_in_manila()
    individual_tracks = ["employee", "manager"] if manager_account(actor) else ["employee"]
    projects = rows(db, PROJECTS, actor=actor.id).all() if manager_account(actor) else []
    authority = EmploymentAuthority(db, actor.id)
    employment = employment_record(db, actor.id, reconciled=authority.reconciled)
    eligible_period = authority.covers if authority.reconciled else lambda start, end: overlaps(employment, start, end)
    reviewer_roles = {row.id: row.role for row in rows(db, """
        SELECT id,lower(role) AS role FROM employees
        WHERE is_active AND lower(role)=ANY(CAST(:reviewer_roles AS text[])) AND id<>:actor
    """, actor=actor.id, reviewer_roles=REVIEWER_ROLES) if workforce_access(db,row.id)}
    reviewer_ids = reviewer_roles.keys()
    def eligible_tracks(end):
        return [track for track in individual_tracks if employment and
                individual_authority(db, employment, track, end)[0] in reviewer_ids]
    existing = {(row.track, row.project_id, row.period_key) for row in rows(db, """
        SELECT track,project_id,period_key FROM ppr_evaluations WHERE subject_id=:actor
        OR (:manager AND track='project' AND project_id IN (SELECT id FROM projects WHERE created_by=:actor AND source='manager'))
    """, actor=actor.id, manager=manager_account(actor))}
    open_keys = {row.cycle_key for row in rows(db, "SELECT cycle_key FROM ppr_review_cycles WHERE is_open")}
    periods = []
    for key in sorted(open_keys, reverse=True):
        if "-Q" not in key:
            continue
        year, quarter = int(key[:4]), int(key[-1])
        if cycle_start(year, quarter) > today or fiscal_governs_legacy_period(year, quarter, today):
            continue
        start, end = period(year, quarter)
        equivalents = equivalent_review_keys(key)
        available_tracks = [track for track in eligible_tracks(end) if eligible_period(start, end)
                            and all((track, None, alias) not in existing for alias in equivalents)]
        eligible_projects = [p.id for p in projects if p.start_date and p.start_date <= min(end, today)
                             and (p.end_date is None or p.end_date >= max(start, p.start_date))
                             and p.reviewer_id in reviewer_ids
                             and (not authority.reconciled or authority.covers(
                                 max(start, p.start_date), min(end, p.end_date or end)))
                             and all(("project", p.id, alias) not in existing for alias in equivalents)]
        if available_tracks or eligible_projects:
            periods.append({"key": key, "year": year, "quarter": quarter,
                            "individual": bool(available_tracks), "individual_tracks": available_tracks, "project_ids": eligible_projects})
    year, quarter = current_fiscal_quarter(today)
    start, end = fiscal_quarter(year, quarter)
    key = f"FY{year}-Q{quarter}"
    quarterly_assignments = []
    if today <= end:
        equivalents = equivalent_review_keys(key)
        personal_start = fiscal_quarter(year, 1)[0] if authority.reconciled and quarter == 4 else start
        available_tracks = [track for track in eligible_tracks(end) if eligible_period(personal_start, end)
                            and all((track, None, alias) not in existing for alias in equivalents)]
        staffed = staffed_project_ids(db, actor.id, start, today) if projects else set()
        eligible_projects = [p.id for p in projects if p.id in staffed and p.start_date and p.start_date <= today
                             and (p.end_date is None or p.end_date >= max(start, p.start_date))
                             and p.reviewer_id in reviewer_ids
                             and (not authority.reconciled or authority.covers(
                                 max(personal_start, p.start_date), min(end, p.end_date or end)))
                             and all(("project", p.id, alias) not in existing for alias in equivalents)]
        quarterly_assignments = [
            {"id": a.id, "name": a.name} for a in rows(
                db, QUARTER_ASSIGNMENTS, actor=actor.id, start=start, end=today, reviewer_roles=ASSIGNMENT_REVIEWER_ROLES)
            if ("employee", a.project_id, f"{key}-assignment-{a.id}") not in existing
            and (not authority.reconciled or authority.covers(max(start, a.start_date), min(end, a.end_date)))
        ]
        if available_tracks or eligible_projects or quarterly_assignments:
            periods.insert(0, {"key": key, "calendar": "fiscal", "year": year, "quarter": quarter,
                               "individual": bool(available_tracks), "individual_tracks": available_tracks,
                               "project_ids": eligible_projects, "closes_on": end,
                               "submission_deadline": fiscal_schedule(year, quarter)["self_evaluation"][1]})
    return {
        "today": today, "tracks": [*individual_tracks, "project"] if manager_account(actor) else individual_tracks,
        "projects": [{"id": p.id, "name": p.name, "post_project": p.status == "COMPLETED"
                     and p.start_date is not None and p.end_date is not None and p.start_date <= p.end_date <= today
                     and p.reviewer_id in reviewer_ids
                     and (not authority.reconciled or authority.covers(p.start_date, p.end_date))
                     and f"project-{p.id}" in open_keys and ("project", p.id, "post-project") not in existing}
                     for p in projects],
        "assignments": [{"id": row.id, "name": row.name}
                        for row in rows(db, ASSIGNMENTS, actor=actor.id, today=today)
                        if f"project-{row.project_id}" in open_keys and
                        reviewer_roles.get(row.created_by) in ASSIGNMENT_REVIEWER_ROLES and
                        (not authority.reconciled or authority.covers(row.start_date, row.end_date)) and
                        ("employee", row.project_id, f"assignment-{row.id}") not in existing],
        "periods": periods, "quarterly_assignments": quarterly_assignments,
        "employment_warning": ("No employment record is linked to your account." if employment is None else
                               "Your employment record is missing a hire date." if not authority.reconciled and employment.hire_date is None else
                               "No active reviewer is linked to your individual reviews."
                               if not eligible_tracks(today) and not any(p["individual"] for p in periods) else None),
        "admin": performance_admin(actor),
    }


def resolve_context(db, actor, payload, *, reconciled=False):
    today = today_in_manila()
    track = payload.track
    if track != "employee" and not manager_account(actor):
        fail(403, "This evaluation track is unavailable to your account.")
    if payload.post_project:
        if payload.year or payload.quarter or track == "manager":
            fail(422, "Post-project reviews use the recorded project period.")
    elif not payload.year or not payload.quarter:
        fail(422, "Select a review year and quarter.")
    if payload.post_project and payload.calendar != "legacy":
        fail(422, "Post-project reviews use the recorded project period.")
    fiscal = not payload.post_project and payload.calendar == "fiscal"
    if fiscal:
        year, quarter = payload.year, payload.quarter
        start, end = fiscal_quarter(year, quarter)
        if not start <= today <= end:
            fail(409, "The fiscal evaluation cycle is closed or has not started.")
        key = f"FY{year}-Q{quarter}"
    elif not payload.post_project:
        start, end = period(payload.year, payload.quarter)
        key = f"{payload.year}-Q{payload.quarter}"
        if cycle_start(payload.year, payload.quarter) > today:
            fail(422, "This review period has not opened.")
        if fiscal_governs_legacy_period(payload.year, payload.quarter, today):
            fail(409, "Use the active fiscal cycle for this review period.")
        require_open_cycle(db, key)
    if track == "project":
        if payload.project_id is None or payload.assignment_id is not None:
            fail(422, "Select an owned project.")
        project = select_one(db, PROJECTS + " AND p.id=:project", actor=actor.id, project=payload.project_id)
        if not project:
            fail(404, "Project not found.")
        if payload.post_project:
            if (project.status != "COMPLETED" or not project.start_date or not project.end_date
                    or not project.start_date <= project.end_date <= today):
                fail(422, "A completed project with recorded dates is required.")
            require_open_cycle(db, f"project-{project.id}")
            start, end, key = project.start_date, project.end_date, "post-project"
        else:
            if not project.start_date:
                fail(422, "A recorded project start date is required.")
            start, end = max(start, project.start_date), min(end, project.end_date or end)
        if end < start or start > today:
            fail(422, "The project does not overlap this review period.")
        if fiscal:
            if project.id not in staffed_project_ids(db, actor.id, start, min(end, today)):
                fail(422, "An overlapping recorded assignment is required for a fiscal project review.")
            if payload.quarter == 4:
                start = max(fiscal_quarter(payload.year, 1)[0], project.start_date)
        return project.reviewer_id, "area_head", project.id, project.name, None, key, start, end
    if payload.post_project:
        if not payload.assignment_id or payload.project_id:
            fail(422, "Select an eligible completed assignment.")
        assignment = select_one(db, ASSIGNMENTS + " AND x.id=:assignment", actor=actor.id,
                                today=today, assignment=payload.assignment_id)
        if not assignment:
            fail(404, "Eligible assignment not found.")
        require_open_cycle(db, f"project-{assignment.project_id}")
        return (assignment.created_by, "project_manager", assignment.project_id, assignment.name,
                assignment.id, f"assignment-{assignment.id}", assignment.start_date, assignment.end_date)
    if fiscal and track == "employee" and payload.assignment_id and not payload.project_id:
        assignment = select_one(db, QUARTER_ASSIGNMENTS + " AND x.id=:assignment", actor=actor.id,
                                start=start, end=min(end, today), assignment=payload.assignment_id,
                                reviewer_roles=ASSIGNMENT_REVIEWER_ROLES)
        if not assignment:
            fail(404, "Eligible assignment not found.")
        return (assignment.created_by, "project_manager", assignment.project_id, assignment.name,
                assignment.id, f"{key}-assignment-{assignment.id}", max(start, assignment.start_date),
                min(end, assignment.end_date))
    if payload.project_id or payload.assignment_id:
        fail(422, "Quarterly individual evaluations are separate from projects.")
    employment = employment_record(db, actor.id, reconciled=reconciled)
    if not employment:
        fail(422, "No employment record is linked to your account. Contact your administrator.")
    if not reconciled and employment.hire_date is None:
        fail(422, "Your employment record is missing a hire date. Contact your administrator.")
    if not reconciled and not overlaps(employment, start, end):
        fail(422, "Recorded employment must overlap this review period.")
    if fiscal and payload.quarter == 4:
        start = fiscal_quarter(payload.year, 1)[0]
    reviewer_id, authority = individual_authority(db, employment, track, end)
    return reviewer_id, authority, None, None, None, key, start, end
