"""Seed the reviewed staffing50 namespace in the configured local development database."""
import argparse
import json
import os
from collections import Counter
from datetime import date, timedelta
from secrets import token_urlsafe

from fastapi import HTTPException
from pwdlib import PasswordHash
from sqlalchemy import Table, select, text

from app.core.database import DATABASE_URL, engine
from app.modules.manager.recommendation_repository import load_facts
from app.modules.manager.recommendation_schemas import RecommendationRequest
from app.modules.manager.recommendations import rank
from dev_seed.dataset import OFFICES, stamp, workdays
from dev_seed.seeder import SeedError, Writer, schema_preflight
from dev_seed.staffing50_dataset import FAMILIES, MARKER, NAMESPACE, REFERENCE_DATE, workforce

ASSIGNMENT_END = date(2027, 6, 30)
LEAVE_END = date(2026, 12, 4)
PROJECT_NAME = f"{MARKER} Field Service Platform"
SUPPORT_NAME = f"{MARKER} Service Desk Modernization"
OFFICE_DETAILS = {
    "TAGUIG": ("Harbor Garden", "1630"),
    "CEBU": ("Cedar Quay", "6000"),
    "DAVAO": ("Vista Grove", "8000"),
}


def identity(person):
    return f"staffing50.{person['number']:03}@example.com"


def populate(connection, tables, people, password):
    writer = Writer(connection, tables)
    ref = lambda name, key, values=None: writer.ensure(name, key, values, reference=True)
    offices = {code: ref("office_locations", {"code": code})["id"] for code in OFFICES}
    roles = {code: ref("app_roles", {"code": code})["id"] for code in ("EMPLOYEE", "MANAGER", "HR")}
    leave_type = ref("leave_types", {"code": "VL"})
    leave_types = {"VL": leave_type, **{code: ref("leave_types", {"code": code}) for code in ("SL", "EL")}}
    if not all(row["is_paid"] for row in leave_types.values()):
        raise SeedError("The existing leave types must be paid")
    skills = {name: ref("skills", {"name": name}, {"category": "Technical"})["id"]
              for name in sorted({skill for p in people for skill in p["skills"]})}
    account_ids = {}
    hasher = PasswordHash.recommended()
    for person in people:
        number = person["number"]
        account_ids[number] = writer.ensure("employees", {"email": identity(person)}, {
            "full_name": f"{person['name']} {MARKER}", "role": "manager" if number == 1 else "hr" if number == 46 else "employee",
            "is_active": True, "created_at": stamp(person["hire"]),
        }, factory=lambda: {"hashed_password": hasher.hash(password or token_urlsafe(32))})["id"]

    manager_id, hr_id = account_ids[1], account_ids[46]
    project_start = date(2027, 1, 4)
    staff = []
    shared_fields = {"client_name": "Fictional Northport Services", "created_by": manager_id,
                     "manager_id": manager_id, "office_location_id": offices["TAGUIG"],
                     "work_arrangement": "REMOTE", "version": 1, "created_at": stamp(REFERENCE_DATE)}
    future = writer.ensure("projects", {"name": PROJECT_NAME}, {
        **shared_fields, "description": f"{MARKER} Dispatch, mobile forms, and reporting for field technicians.",
        "source": "manager", "status": "INCOMING", "start_date": project_start, "end_date": ASSIGNMENT_END,
    })
    support = writer.ensure("projects", {"name": SUPPORT_NAME}, {
        **shared_fields, "description": f"{MARKER} Maintenance and service workflow improvements.",
        "source": "manager", "status": "ACTIVE", "start_date": date(2026, 11, 2), "end_date": ASSIGNMENT_END,
        "created_at": stamp(date(2026, 10, 26)),
    })
    for _, _, title, _, stack, _ in FAMILIES:
        skill_id = skills[stack[0]]
        staff.append({"role": title, "seniority": "Mid-level", "headcount": 1,
                      "skills": [{"skill_id": skill_id, "priority": "mandatory",
                                  "proficiency": "Intermediate", "minimum_years": 2}]})
        writer.ensure("project_staffing_requirements", {"project_id": future["id"], "role_name": title},
                      {"seniority": "MID", "headcount": 1, "notes": MARKER})
    writer.ensure("project_critical_periods", {"project_id": future["id"], "label": "Pilot rollout"},
                  {"start_date": project_start, "end_date": date(2027, 1, 8), "importance": "IMPORTANT"})
    writer.ensure("manager_project_briefs", {"project_id": future["id"]}, {"details": {
        "status": "Planning", "work_arrangement": "Remote", "location": None,
        "staffing": staff, "skills": [], "critical_periods": [{
            "name": "Pilot rollout", "start_date": project_start.isoformat(),
            "end_date": "2027-01-08", "importance": "important",
        }],
    }})
    writer.ensure("manager_project_briefs", {"project_id": support["id"]}, {"details": {
        "status": "Active", "work_arrangement": "Remote", "location": None,
        "staffing": [], "skills": [], "critical_periods": [],
    }})

    for p in people:
        number = p["number"]
        employee_id = account_ids[number]
        _, city, province, region = OFFICES[p["office"]]
        district, postal = OFFICE_DETAILS[p["office"]]
        profile = {"employee_id": employee_id}
        writer.ensure("employee_profiles", profile, {
            "preferred_name": p["name"].split()[0], "birth_date": p["birth"],
            "personal_email": f"contact.staffing50.{number:03}@example.invalid",
            "mobile_number": f"+63 000 000 {number:04}",
            "emergency_contact_name": f"{p['name'].split()[-1]} Household Contact {MARKER}",
            "emergency_contact_phone": f"+63 000 001 {number:04}",
            "address_line1": f"{20 + number} {district} Lane {MARKER}",
            "address_line2": f"Unit {100 + number}, Fieldstone Residences",
            "barangay": district, "city_municipality": city, "province": province,
            "region": region, "postal_code": postal, "country": "Philippines", "updated_at": stamp(REFERENCE_DATE),
        })
        grade = ref("salary_grades", {"code": f"TC {p['grade']}"}, {"level_number": p["grade"]})
        department = ref("departments", {"name": p["department"]}, {"is_active": True})
        title = ref("job_titles", {"title": p["title"]}, {"is_active": True})
        office_id = offices[p["office"]]
        employment_type = "PROJECT_BASED" if number % 11 == 0 else "REGULAR"
        writer.ensure("employee_employment", profile, {
            "employee_number": f"STAFF50-{number:03}", "hire_date": p["hire"],
            "regularization_date": p["hire"] + timedelta(days=180) if employment_type == "REGULAR" else None,
            "separation_date": None, "employment_type": employment_type, "employment_status": p["status"],
            "department_id": department["id"], "job_title_id": title["id"], "salary_grade_id": grade["id"],
            "office_location_id": office_id, "reporting_manager_id": manager_id if number != 1 else None,
            "seniority": p["seniority"], "work_arrangement": "HYBRID", "preferred_work_arrangement": "HYBRID",
            "willing_to_relocate": number % 5 == 0, "preferred_office_location_id": office_id,
            "updated_at": stamp(REFERENCE_DATE),
        })
        writer.ensure("employee_compensation", {**profile, "effective_from": p["hire"]}, {
            "monthly_base_salary": p["salary"], "currency": "PHP", "effective_to": None,
            "created_at": stamp(p["hire"]),
        })
        availability, earliest = ("UNAVAILABLE", LEAVE_END + timedelta(days=3)) if p["status"] == "ON_LEAVE" else (
            ("FULLY_ALLOCATED", ASSIGNMENT_END + timedelta(days=1)) if p["allocation"] == 100 else
            ("PARTIALLY_ALLOCATED" if p["allocation"] else "BENCH", p["hire"]))
        writer.ensure("employee_availability", profile, {"availability_status": availability,
                      "capacity_percent": p["capacity"], "earliest_available_date": earliest,
                      "updated_at": stamp(REFERENCE_DATE)})
        memberships = ["EMPLOYEE"] + (["MANAGER"] if number == 1 else ["HR"] if number == 46 else [])
        for role in memberships:
            writer.ensure("employee_app_roles", {**profile, "role_id": roles[role]})
        for name, (proficiency, years) in p["skills"].items():
            writer.ensure("employee_skills", {**profile, "skill_id": skills[name]}, {
                "proficiency": proficiency, "years_experience": years, "updated_at": stamp(REFERENCE_DATE),
            })
        issued = date(2025, 3, 1) + timedelta(days=number)
        writer.ensure("certifications", {**profile, "credential_id": f"STAFF50-CERT-{number:03}"}, {
            "title": f"{p['credential']} {MARKER}", "issuing_organization": "Fieldstone Technical Academy (fictional)",
            "issue_date": issued, "expiration_date": date(2028, 3, 1) + timedelta(days=number),
            "credential_url": f"https://credentials.example.invalid/staffing50/{number:03}",
            "created_at": stamp(issued),
        })
        start, end = date(2025, 8, 4), date(2026, 2, 27)
        history = writer.ensure("projects", {"name": f"{MARKER} Fieldstone Portal {number:03}"}, {
            "client_name": "Fictional Fieldstone Cooperative", "description": f"{MARKER} Member services portal delivery.",
            "source": "employee", "created_by": employee_id, "manager_id": None, "office_location_id": office_id,
            "work_arrangement": "HYBRID", "status": "COMPLETED", "version": 1,
            "start_date": start, "end_date": end, "created_at": stamp(start),
        })
        for project, allocation, status in [(history, 100, "COMPLETED"),
                                             (support, p["allocation"], "ACTIVE")]:
            if allocation:
                writer.ensure("employee_projects", {**profile, "project_id": project["id"]}, {
                    "role": p["title"], "responsibilities": f"{MARKER} Led or contributed to {p['credential'].lower()} using {', '.join(list(p['skills'])[:3])}.",
                    "start_date": project["start_date"], "end_date": project["end_date"], "allocation_percent": allocation,
                    "assignment_status": status, "assigned_at": stamp(project["start_date"]),
                })
        on_leave = p["status"] == "ON_LEAVE"
        pending = number in (6, 25, 32, 42, 47)
        leave_days = 0
        if on_leave or pending:
            start, end = (REFERENCE_DATE, LEAVE_END) if on_leave else (date(2027, 1, 11), date(2027, 1, 12))
            days = len(workdays(start, end))
            leave_days = days if on_leave else 0
            created = stamp(REFERENCE_DATE - timedelta(days=7))
            request = writer.ensure("leave_requests", {**profile, "employee_remarks": f"{MARKER} Planned vacation request."}, {
                "leave_type_id": leave_type["id"], "start_date": start, "end_date": end,
                "requested_days": days, "planning_status": "PLANNED",
                "status": "APPROVED" if on_leave else "PENDING_MANAGER", "created_at": created,
            })
            if on_leave:
                for step, (stage, action, reviewer) in enumerate((("MANAGER", "ENDORSED", manager_id),
                                                                 ("HR", "APPROVED", hr_id)), 1):
                    writer.ensure("leave_approvals", {"leave_request_id": request["id"], "review_stage": stage, "action": action},
                                  {"reviewer_id": reviewer, "remarks": f"{MARKER} Planned coverage confirmed.",
                                   "reviewed_at": created + timedelta(hours=step)})
        for code, opening in (("VL", 15), ("SL", 12), ("EL", 3)):
            writer.ensure("leave_balances", {**profile, "leave_type_id": leave_types[code]["id"], "leave_year": 2026},
                          {"opening_days": opening, "earned_days": 0, "used_days": leave_days if code == "VL" else 0, "adjusted_days": 0})
        for day in workdays(date(2026, 11, 16), REFERENCE_DATE):
            attendance = "ON_LEAVE" if on_leave and day == REFERENCE_DATE else "PRESENT"
            writer.ensure("attendance_records", {**profile, "work_date": day}, {
                "attendance_status": attendance, "clock_in": stamp(day) if attendance == "PRESENT" else None,
                "clock_out": stamp(day, 18) if attendance == "PRESENT" else None,
                "notes": f"{MARKER} Fictional attendance.",
            })
    return writer, set(account_ids.values())


def verify(connection, tables, ids, people):
    expected = {"employee_profiles": 50, "employee_employment": 50, "employee_availability": 50,
                "employee_compensation": 50, "certifications": 50, "employee_projects": 68,
                "leave_requests": 12, "leave_balances": 150, "attendance_records": 350,
                "employee_skills": sum(len(person["skills"]) for person in people)}
    counts = {}
    for name, count in expected.items():
        table = tables[name]
        rows = connection.execute(select(table).where(table.c.employee_id.in_(ids))).mappings().all()
        counts[name] = len(rows)
        if len(rows) != count:
            raise SeedError(f"Unexpected {name} coverage")
        if {row["employee_id"] for row in rows} != ids and name != "leave_requests":
            raise SeedError(f"Missing employee evidence in {name}")
        if name == "employee_profiles" and any(
            value is None or isinstance(value, str) and not value.strip()
            for row in rows for value in row.values()
        ):
            raise SeedError("Incomplete employee profile")
        if name == "employee_availability" and Counter(row["capacity_percent"] for row in rows) != Counter(
            person["capacity"] for person in people
        ):
            raise SeedError("Unexpected capacity distribution")
    return counts


def recommendations(connection, ids):
    results = []
    projects = connection.execute(text("""
        SELECT p.id, p.name, p.created_by, p.version, b.details->'staffing' AS staffing
        FROM projects p JOIN manager_project_briefs b ON b.project_id=p.id
        WHERE p.source='manager' ORDER BY p.id
    """)).mappings()
    for project in projects:
        facts = load_facts(connection, project["id"], project["created_by"])
        for index, role in enumerate(project["staffing"] or []):
            for allocation in (100, 50):
                entry = {"project": project["id"], "name": project["name"], "role": role["role"], "allocation": allocation}
                try:
                    result = rank(facts, RecommendationRequest(expected_version=project["version"],
                                  staffing_index=index, required_allocation=allocation, limit=50), include_evaluated=True)
                except HTTPException as exc:
                    results.append({**entry, "blocked": exc.detail})
                    break
                eligible = [row.model_dump() for row in result.candidates]
                near = [row.model_dump() for row in result.near_matches]
                for row in result._omitted.values():
                    (near if row["missing_requirements"] else eligible).append(row)
                unavailable = [row for row in near if row["missing_requirements"] and all(
                    reason.startswith(("Insufficient capacity", "Declared availability", "Availability", "Scheduling"))
                    for reason in row["missing_requirements"])]
                results.append({**entry, "eligible": result.eligible_count, "near": result.near_match_count,
                                "unavailable": len(unavailable),
                                "seed_eligible": sum(row["employee_id"] in ids for row in eligible),
                                "seed_near": sum(row["employee_id"] in ids for row in near),
                                "seed_unavailable": sum(row["employee_id"] in ids for row in unavailable)})
    return results


def run(*, apply=False):
    if (DATABASE_URL.host, DATABASE_URL.port, DATABASE_URL.database) != ("127.0.0.1", 5433, "teyvatcore"):
        raise SeedError("Configured database does not match the authorized Compose development endpoint")
    with engine.connect().execution_options(isolation_level="SERIALIZABLE") as connection, connection.begin():
        if not apply:
            connection.execute(text("SET TRANSACTION READ ONLY"))
        if connection.scalar(text("SELECT current_database()")) != "teyvatcore":
            raise SeedError("Connected database is not teyvatcore")
        if apply and not connection.scalar(text("SELECT pg_try_advisory_xact_lock(hashtext(:name))"), {"name": NAMESPACE}):
            raise SeedError("Another staffing50 seed run is active")
        tables = schema_preflight(connection)
        tables["employee_compensation"] = Table("employee_compensation", tables["employees"].metadata,
                                                 schema="public", autoload_with=connection)
        people = workforce()
        expected = {identity(p) for p in people}
        email = tables["employees"].c.email
        # Include legacy identities so a rerun cannot silently duplicate the workforce.
        existing = set(connection.execute(select(email).where(
            email.like("staffing50.%@example.invalid") | email.like("staffing50.%@example.com"))).scalars())
        if existing and existing != expected:
            raise SeedError("The staffing50 identity namespace is partially occupied or contains unexpected rows")
        if not apply and existing != expected:
            raise SeedError("No complete staffing50 dataset exists to verify")
        if apply:
            password = os.environ.get("SKILLPOOL_STAFFING50_PASSWORD")
            if password is not None and (not 12 <= len(password) <= 128 or password == DATABASE_URL.password):
                raise SeedError("Set a separate 12-128 character fictional login password")
            writer, ids = populate(connection, tables, people, password)
        else:
            ids = set(connection.execute(select(tables["employees"].c.id).where(
                tables["employees"].c.email.in_(expected))).scalars())
        counts = verify(connection, tables, ids, people)
        results = recommendations(connection, ids)
        if any(row.get("seed_eligible", 0) < 3 for row in results
               if row["name"] == PROJECT_NAME and row["allocation"] == 50):
            raise SeedError("New sample project needs at least three eligible seed employees per role at 50%")
        return {"namespace": NAMESPACE, "employees": len(ids), "counts": counts,
                "composition": Counter(p["family"] for p in people), "capacity": Counter(p["capacity"] for p in people),
                "inserted": dict(writer.inserted) if apply else {}, "reused": dict(writer.reused) if apply else {},
                "recommendations": results}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="Insert the fictional staffing50 dataset")
    args = parser.parse_args()
    try:
        print(json.dumps(run(apply=args.apply), indent=2))
    except SeedError as exc:
        parser.exit(1, f"Seed refused: {exc}\n")


if __name__ == "__main__":
    main()
