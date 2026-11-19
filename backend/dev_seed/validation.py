"""Database-level verification, run before the seed transaction commits."""

from collections import Counter, defaultdict
from decimal import Decimal

from sqlalchemy import select

from dev_seed.dataset import HOLIDAY, MARKER, REFERENCE_DATE, stamp, workdays


def validate_dataset(connection, tables, accounts):
    from dev_seed.seeder import SeedError

    def check(condition, message):
        if not condition:
            raise SeedError("Dataset validation failed: " + message)

    ids = set(accounts.values())

    def fetch(name, column=None, values=None):
        table = tables[name]
        statement = select(table)
        if column:
            statement = statement.where(table.c[column].in_(values))
        return [dict(row) for row in connection.execute(statement).mappings()]

    people = fetch("employees", "id", ids)
    profiles = fetch("employee_profiles", "employee_id", ids)
    employment = fetch("employee_employment", "employee_id", ids)
    availability = fetch("employee_availability", "employee_id", ids)
    memberships = fetch("employee_app_roles", "employee_id", ids)
    skills = fetch("employee_skills", "employee_id", ids)
    certs = fetch("certifications", "employee_id", ids)
    projects = [p for p in fetch("projects", "created_by", ids) if p["name"].startswith(MARKER)]
    project_ids = {p["id"] for p in projects}
    briefs = fetch("manager_project_briefs", "project_id", project_ids)
    assignments = fetch("employee_projects", "employee_id", ids)
    requirements = fetch("project_skill_requirements", "project_id", project_ids)
    staffing = fetch("project_staffing_requirements", "project_id", project_ids)
    periods = fetch("project_critical_periods", "project_id", project_ids)
    balances = fetch("leave_balances", "employee_id", ids)
    requests = fetch("leave_requests", "employee_id", ids)
    approvals = fetch("leave_approvals", "leave_request_id", {r["id"] for r in requests})
    attendance = fetch("attendance_records", "employee_id", ids)
    counts = {
        "employees": len(people), "employee_profiles": len(profiles), "employee_employment": len(employment),
        "employee_availability": len(availability), "employee_app_roles": len(memberships),
        "employee_skills": len(skills), "certifications": len(certs), "projects": len(projects),
        "manager_project_briefs": len(briefs), "employee_projects": len(assignments),
        "project_skill_requirements": len(requirements), "project_staffing_requirements": len(staffing),
        "project_critical_periods": len(periods), "leave_balances": len(balances),
        "leave_requests": len(requests), "leave_approvals": len(approvals), "attendance_records": len(attendance),
    }
    expected = {"employees": 100, "employee_profiles": 100, "employee_employment": 100,
                "employee_availability": 100, "employee_app_roles": 112, "employee_skills": 500,
                "certifications": 50, "projects": 112, "manager_project_briefs": 12,
                "employee_projects": 170, "project_skill_requirements": 36, "project_critical_periods": 24,
                "leave_balances": 300, "leave_requests": 60, "leave_approvals": 80, "attendance_records": 2000}
    for name, count in expected.items():
        check(counts[name] == count, f"{name}: expected {count}, found {counts[name]}")
    check(len(set(accounts)) == 100 and len(ids) == 100, "duplicate employee identities")
    people_by_id = {p["id"]: p for p in people}
    profile_map = {p["employee_id"]: p for p in profiles}
    jobs = {p["employee_id"]: p for p in employment}
    capacity = {p["employee_id"]: p for p in availability}
    offices = {p["id"]: p for p in fetch("office_locations")}
    roles = {p["id"]: p["code"] for p in fetch("app_roles")}
    types = {p["id"]: p["code"] for p in fetch("leave_types")}
    check(Counter(p["role"] for p in people) == {"employee": 88, "manager": 8, "hr": 3, "admin": 1}, "role distribution")
    check(Counter(p["employment_status"] for p in employment) == {"ACTIVE": 88, "ON_LEAVE": 6, "SUSPENDED": 2, "SEPARATED": 4}, "employment statuses")
    check(Counter(offices[p["office_location_id"]]["code"] for p in employment) == {"TAGUIG": 50, "CEBU": 30, "DAVAO": 20}, "office distribution")
    check(Counter(p["availability_status"] for p in availability) == {"FULLY_ALLOCATED": 45, "PARTIALLY_ALLOCATED": 25, "BENCH": 18, "UNAVAILABLE": 12}, "availability distribution")
    check({p["employee_number"] for p in employment} == {f"DEMO-{i:03}" for i in range(1, 101)}, "employee numbers")
    membership_map = defaultdict(set)
    for row in memberships:
        membership_map[row["employee_id"]].add(roles[row["role_id"]])
    for employee in people:
        employee_id = employee["id"]
        check(employee["email"].endswith("@example.com") and employee["full_name"].endswith(MARKER), "demo identity marker")
        check(employee["hashed_password"].startswith("$argon2"), "password is not an Argon2 hash")
        check(employee["is_active"] == (jobs[employee_id]["employment_status"] not in ("SUSPENDED", "SEPARATED")), "login/employment status mismatch")
        check(membership_map[employee_id] == {"EMPLOYEE", employee["role"].upper()}, "role membership mismatch")
        check(profile_map[employee_id]["city_municipality"] == offices[jobs[employee_id]["office_location_id"]]["city"], "profile/office geography mismatch")
        visited, current = set(), employee_id
        while current is not None:
            check(current not in visited, "reporting hierarchy cycle")
            visited.add(current)
            current = jobs[current]["reporting_manager_id"]
            if current is not None:
                check(current in ids and people_by_id[current]["role"] in ("manager", "admin"), "invalid reporting manager")
    check(all(c["credential_url"] is None and "fictional" in c["title"] for c in certs), "fictional certification labeling")
    for row in skills:
        check(row["proficiency"] in ("Beginner", "Intermediate", "Advanced", "Expert") and 0 <= row["years_experience"] <= 60, "skill validation")
    check(Counter(row["employee_id"] for row in skills) == {i: 5 for i in ids}, "five skills per employee")

    project_map = {p["id"]: p for p in projects}
    check(sum(p["source"] == "manager" for p in projects) == 12, "manager project count")
    check(all(p["version"] == 1 for p in projects), "demo project version differs from initial seed")
    current_allocations, project_roles = defaultdict(Decimal), defaultdict(Counter)
    for row in assignments:
        project, job = project_map[row["project_id"]], jobs[row["employee_id"]]
        check(project["start_date"] <= row["start_date"] <= row["end_date"] <= project["end_date"], "assignment outside project dates")
        check(row["start_date"] >= job["hire_date"] and (job["separation_date"] is None or row["end_date"] <= job["separation_date"]), "assignment outside employment dates")
        check(0 < row["allocation_percent"] <= 100, "invalid assignment allocation")
        if row["assignment_status"] == "ACTIVE":
            check(project["source"] == "manager" and job["employment_status"] == "ACTIVE", "ineligible current assignment")
            current_allocations[row["employee_id"]] += row["allocation_percent"]
            project_roles[row["project_id"]][row["role"]] += 1
    for employee_id, row in capacity.items():
        expected_capacity = 0 if jobs[employee_id]["employment_status"] != "ACTIVE" else 100 - current_allocations[employee_id]
        check(row["capacity_percent"] == expected_capacity and current_allocations[employee_id] <= 100, "remaining capacity mismatch")
    for brief in briefs:
        project, details = project_map[brief["project_id"]], brief["details"]
        check(project["created_by"] == project["manager_id"] and people_by_id[project["manager_id"]]["role"] == "manager", "manager ownership mismatch")
        check(project["work_arrangement"] == details["work_arrangement"].upper(), "work arrangement disagreement")
        check(project["status"] == {"Active": "ACTIVE", "Planning": "INCOMING"}[details["status"]], "project status disagreement")
        check(details["location"] == offices[project["office_location_id"]]["city"], "project office disagreement")
        normalized = {(r["skill_id"], {"MANDATORY": "mandatory", "PREFERRED": "secondary"}[r["priority"]], r["min_proficiency"]) for r in requirements if r["project_id"] == project["id"]}
        check(normalized == {(r["skill_id"], r["priority"], r["proficiency"]) for r in details["skills"]}, "skill representations disagree")
        normalized_staff = {(r["role_name"], "Mid-level" if r["seniority"] == "MID" else "Any", r["headcount"]) for r in staffing if r["project_id"] == project["id"]}
        check(normalized_staff == {(r["role"], r["seniority"], r["headcount"]) for r in details["staffing"]}, "staffing representations disagree")
        if project["status"] == "ACTIVE":
            check({r["role"]: r["headcount"] for r in details["staffing"]} == dict(project_roles[project["id"]]), "staffing headcount differs from assignments")
        normalized_periods = {(r["label"], r["start_date"].isoformat(), r["end_date"].isoformat(), r["importance"].lower()) for r in periods if r["project_id"] == project["id"]}
        check(normalized_periods == {(r["name"], r["start_date"], r["end_date"], r["importance"]) for r in details["critical_periods"]}, "critical period representations disagree")
        check(all(project["start_date"] <= r["start_date"] <= r["end_date"] <= project["end_date"] for r in periods if r["project_id"] == project["id"]), "critical period dates")

    used, approved_days, intervals = defaultdict(Decimal), defaultdict(set), defaultdict(list)
    review_map = defaultdict(list)
    for row in approvals:
        review_map[row["leave_request_id"]].append(row)
    for row in requests:
        employee_id, code = row["employee_id"], types[row["leave_type_id"]]
        check(jobs[employee_id]["hire_date"] <= row["start_date"] <= row["end_date"], "leave before hire/invalid dates")
        check(jobs[employee_id]["separation_date"] is None or row["end_date"] <= jobs[employee_id]["separation_date"], "leave after separation")
        intervals[employee_id].append((row["start_date"], row["end_date"]))
        days = workdays(row["start_date"], row["end_date"])
        check(row["requested_days"] == len(days), "leave day accounting")
        reviews = sorted(review_map[row["id"]], key=lambda r: r["reviewed_at"])
        for index, review in enumerate(reviews):
            check(review["reviewer_id"] != employee_id, "self-approval")
            check(row["created_at"] <= review["reviewed_at"] <= stamp(REFERENCE_DATE, 23), "review outside chronological bounds")
            if index:
                check(reviews[index - 1]["reviewed_at"] < review["reviewed_at"], "review ordering")
            if review["review_stage"] == "MANAGER":
                check(review["reviewer_id"] == jobs[employee_id]["reporting_manager_id"], "reviewer is not reporting manager")
            else:
                check(people_by_id[review["reviewer_id"]]["role"] == "hr" and index > 0 and reviews[index - 1]["action"] == "ENDORSED", "HR approval without manager endorsement")
        actions = [(r["review_stage"], r["action"]) for r in reviews]
        if row["status"] == "APPROVED":
            check(actions == [("MANAGER", "ENDORSED"), ("HR", "APPROVED")], "approved leave history")
            approved_days[employee_id].update(days)
            if code != "LWOP":
                used[(employee_id, row["leave_type_id"])] += row["requested_days"]
        elif row["status"] == "PENDING_HR":
            check(actions == [("MANAGER", "ENDORSED")], "pending HR history")
        elif row["status"] == "REJECTED":
            check(actions in ([("MANAGER", "REJECTED")], [("MANAGER", "ENDORSED"), ("HR", "REJECTED")]), "rejected leave history")
        else:
            check(not actions, "unexpected approval history")
    for values in intervals.values():
        ordered = sorted(values)
        check(all(left[1] < right[0] for left, right in zip(ordered, ordered[1:])), "overlapping leave requests")
    for employee_id, job in jobs.items():
        if job["employment_status"] == "ON_LEAVE":
            check(REFERENCE_DATE in approved_days[employee_id], "on-leave employment status lacks current approved leave")
    for row in balances:
        check(types[row["leave_type_id"]] in ("VL", "SL", "EL") and row["leave_year"] == 2026, "unexpected leave balance type/year")
        check(row["used_days"] == used[(row["employee_id"], row["leave_type_id"])], "approved leave not reflected exactly in balance")
        check(row["opening_days"] + row["earned_days"] + row["adjusted_days"] - row["used_days"] >= 0, "negative remaining leave")
    check(Counter(r["employee_id"] for r in balances) == {i: 3 for i in ids}, "three balances per employee")
    check(Counter(r["employee_id"] for r in attendance) == {i: 20 for i in ids}, "attendance row count per employee")
    check(len({(r["employee_id"], r["work_date"]) for r in attendance}) == 2000, "duplicate attendance date")
    for row in attendance:
        employee_id, day = row["employee_id"], row["work_date"]
        job, status = jobs[employee_id], row["attendance_status"]
        check(job["hire_date"] <= day <= REFERENCE_DATE and (job["separation_date"] is None or day <= job["separation_date"]), "attendance outside employment/reference dates")
        if day in approved_days[employee_id]:
            check(status == "ON_LEAVE", "approved leave incorrectly marked in attendance")
        if status == "ON_LEAVE":
            check(day in approved_days[employee_id], "attendance leave without approval")
        if status == "PRESENT":
            check(job["employment_status"] != "SUSPENDED", "present during simulated suspension window")
            check(day.weekday() < 5 and day != HOLIDAY and day not in approved_days[employee_id], "invalid present day")
            check(row["clock_in"] is not None and row["clock_out"] > row["clock_in"], "invalid attendance clocks")
        else:
            check(row["clock_in"] is None and row["clock_out"] is None, "non-present day has clock times")
        if status == "REST_DAY":
            check(day.weekday() >= 5, "rest day on a weekday")
        if status == "HOLIDAY":
            check(day == HOLIDAY, "unexpected simulation holiday")
    return counts
