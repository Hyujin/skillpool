"""Append-only seeder. Never creates tables, migrates, deletes, or updates rows."""

import argparse
import json
import os
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from random import Random

from pwdlib import PasswordHash
from sqlalchemy import MetaData, create_engine, func, inspect, select, text
from sqlalchemy.engine import Connection, URL
from sqlalchemy.exc import SQLAlchemyError

from dev_seed.dataset import (
    HOLIDAY, MANAGERS, MARKER, NAMESPACE, OFFICES, REFERENCE_DATE,
    SUSPENDED, attendance_days, plan, stamp, workdays,
)

REQUIRED_TABLES = (
    "employees", "employee_profiles", "employee_employment", "employee_availability",
    "app_roles", "employee_app_roles", "office_locations", "departments", "job_titles", "salary_grades",
    "skills", "employee_skills", "certifications", "projects", "manager_project_briefs", "employee_projects",
    "project_skill_requirements", "project_staffing_requirements", "project_critical_periods",
    "leave_types", "leave_balances", "leave_requests", "leave_approvals", "attendance_records",
)


class SeedError(RuntimeError):
    pass


@dataclass(frozen=True)
class Target:
    host: str
    port: int
    database: str
    user: str
    password: str = field(repr=False)

    def authorize(self, *, apply: bool, confirm_database: str, allow_development: bool = False):
        if not apply or confirm_database != self.database:
            raise SeedError("Writes require --apply and an exact --confirm-database match")
        if self.host != "127.0.0.1" or not self.user or not self.password:
            raise SeedError("An explicit loopback target, user, and database password are required")
        if self.database == "teyvatcore_test":
            raise SeedError("The seeder never writes to teyvatcore_test")
        if self.database == "teyvatcore":
            if not allow_development or self.port != 5433:
                raise SeedError("Development requires separate approval and --allow-development on port 5433")
        elif not re.fullmatch(r"teyvatcore_seed_verification(?:_[0-9a-f]{32})?", self.database):
            raise SeedError("Unexpected/production database name rejected")
        elif self.port in (5432, 5433) or not 1024 <= self.port <= 65535:
            raise SeedError("Verification must use a separate PostgreSQL port")

    def url(self):
        return URL.create("postgresql+psycopg", username=self.user, password=self.password,
                          host=self.host, port=self.port, database=self.database)


def same(actual, expected):
    if isinstance(actual, Decimal):
        return actual == Decimal(str(expected))
    return actual == expected


class Writer:
    def __init__(self, connection: Connection, tables):
        self.connection, self.tables = connection, tables
        self.inserted, self.reused = Counter(), Counter()

    def ensure(self, name, key, values=None, *, reference=False, factory=None):
        table = self.tables[name]
        expected = {**key, **(values or {})}
        rows = self.connection.execute(select(table).where(
            *(table.c[column] == value for column, value in key.items())
        )).mappings().all()
        if len(rows) > 1:
            raise SeedError(f"Duplicate namespace key in {name}; no records changed")
        if rows:
            row = dict(rows[0])
            if not reference and any(not same(row[column], value) for column, value in expected.items()):
                raise SeedError(f"Existing {name} differs from the immutable demo plan; refusing overwrite")
            if reference and row.get("is_active") is False:
                raise SeedError(f"Referenced {name} entry is inactive")
            self.reused[name] += 1
            return row
        if factory:
            expected.update(factory())
        row = dict(self.connection.execute(table.insert().values(**expected).returning(table)).mappings().one())
        self.inserted[name] += 1
        return row


def schema_preflight(connection):
    metadata = MetaData(schema="public")
    inspector = inspect(connection)
    missing = set(REQUIRED_TABLES) - set(inspector.get_table_names(schema="public"))
    if missing:
        raise SeedError("Missing extended-schema tables: " + ", ".join(sorted(missing)))
    metadata.reflect(bind=connection, only=REQUIRED_TABLES)
    tables = {table.name: table for table in metadata.tables.values()}
    if "version" not in tables["projects"].c:
        raise SeedError("projects.version is missing; obtain separate migration approval")
    checks = inspector.get_check_constraints("projects", schema="public")
    if not any(check["name"] == "ck_project_version_positive" for check in checks):
        raise SeedError("Positive project-version constraint is missing")
    # Reflection alone must never stand in for the audited extended columns.
    required = {
        "employee_projects": {"start_date", "end_date", "allocation_percent", "assignment_status"},
        "projects": {"manager_id", "office_location_id", "work_arrangement", "status"},
        "employee_employment": {"employee_number", "reporting_manager_id", "employment_status", "seniority"},
    }
    for name, columns in required.items():
        if not columns <= set(tables[name].c.keys()):
            raise SeedError(f"Missing audited columns in {name}")
    return tables


def namespace_preflight(connection, tables, dataset):
    employees, employment, projects = (tables[name] for name in ("employees", "employee_employment", "projects"))
    expected = {person["email"] for person in dataset["people"]}
    existing = connection.execute(select(employees.c.email).where(
        func.lower(employees.c.email).like("demo.employee%@example.com")
    )).scalars().all()
    if existing and (len(existing) != 100 or set(existing) != expected):
        raise SeedError("Reserved demo email namespace is occupied or incomplete")
    numbers = connection.execute(select(employment.c.employee_number).where(
        employment.c.employee_number.like("DEMO-%")
    )).scalars().all()
    reserved_projects = connection.execute(select(projects.c.id).where(projects.c.name.like(MARKER + "%"))).all()
    if not existing and (numbers or reserved_projects):
        raise SeedError("Demo numbers or projects exist without the complete owned account namespace")
    if existing and (set(numbers) != {f"DEMO-{i:03}" for i in range(1, 101)} or len(reserved_projects) != 112):
        raise SeedError("Existing demo namespace is incomplete; investigate before rerunning")


def populate(connection, tables, dataset, demo_password):
    writer, hasher = Writer(connection, tables), PasswordHash.recommended()
    people = dataset["people"]
    offices, roles, grades, departments, titles, skills = {}, {}, {}, {}, {}, {}
    for code, (name, city, _, _) in OFFICES.items():
        offices[code] = writer.ensure("office_locations", {"code": code}, {"name": name, "city": city, "is_active": True}, reference=True)
    for code in ("EMPLOYEE", "MANAGER", "HR", "ADMIN"):
        roles[code] = writer.ensure("app_roles", {"code": code}, reference=True)
    leave_types = {}
    for code, title in (("VL", "Vacation Leave"), ("SL", "Sick Leave"), ("EL", "Emergency Leave"), ("LWOP", "Leave Without Pay")):
        leave_types[code] = writer.ensure("leave_types", {"code": code}, {"name": title, "is_paid": code != "LWOP", "is_active": True}, reference=True)
        if leave_types[code]["is_paid"] != (code != "LWOP"):
            raise SeedError("Leave catalog paid/unpaid flags conflict with VL/SL/EL/LWOP; obtain separate approval to correct the catalog")
    for level in range(8, 16):
        row = writer.ensure("salary_grades", {"code": f"TC {level}"}, {"level_number": level}, reference=True)
        if row["level_number"] != level:
            raise SeedError("Salary grade code/level mismatch")
        grades[level] = row
    for name in sorted({person["department"] for person in people}):
        departments[name] = writer.ensure("departments", {"name": name}, {"is_active": True}, reference=True)
    for title in sorted({person["title"] for person in people}):
        titles[title] = writer.ensure("job_titles", {"title": title}, {"is_active": True}, reference=True)
    for name in sorted({skill["name"] for person in people for skill in person["skills"]} |
                       {skill["name"] for project in dataset["projects"] for skill in project["skills"]}):
        skills[name] = writer.ensure("skills", {"name": name}, {"category": "Professional" if name in {
            "HR operations", "Onboarding", "Leave administration", "Business analysis", "Project management",
            "Agile delivery", "Risk management", "Stakeholder communication", "Project planning",
            "Requirements analysis", "Process modeling", "Reporting"} else "Technical"}, reference=True)

    accounts = {}
    for person in people:
        row = writer.ensure("employees", {"email": person["email"]}, {
            "full_name": f'{person["name"]} {MARKER}', "role": person["role"],
            "is_active": person["status"] not in ("SUSPENDED", "SEPARATED"), "created_at": stamp(person["hire_date"]),
        }, factory=lambda: {"hashed_password": hasher.hash(demo_password)})
        try:
            credential_matches = hasher.verify(demo_password, row["hashed_password"])
        except Exception as exc:
            raise SeedError("Existing demo account has an invalid password hash; refusing ownership") from exc
        if not credential_matches:
            raise SeedError("Demo credential mismatch; refusing to claim or alter an existing account")
        accounts[person["number"]] = row

    for person in people:
        number, employee_id = person["number"], accounts[person["number"]]["id"]
        _, city, province, region = OFFICES[person["office"]]
        writer.ensure("employee_profiles", {"employee_id": employee_id}, {
            "preferred_name": person["name"].split()[0], "city_municipality": city, "province": province,
            "region": region, "country": "Philippines", "updated_at": stamp(REFERENCE_DATE),
        })
        grade = {"JUNIOR": 8, "MID": 10, "SENIOR": 12, "LEAD": 14, "PRINCIPAL": 15}[person["seniority"]]
        writer.ensure("employee_employment", {"employee_id": employee_id}, {
            "employee_number": person["employee_number"], "hire_date": person["hire_date"],
            "regularization_date": person["hire_date"] + timedelta(days=180) if person["employment_type"] == "REGULAR" else None,
            "separation_date": person["separation_date"], "employment_type": person["employment_type"],
            "employment_status": person["status"], "department_id": departments[person["department"]]["id"],
            "job_title_id": titles[person["title"]]["id"], "salary_grade_id": grades[grade]["id"],
            "office_location_id": offices[person["office"]]["id"],
            "reporting_manager_id": accounts[person["manager"]]["id"] if person["manager"] else None,
            "seniority": person["seniority"], "work_arrangement": person["work_arrangement"],
            "preferred_work_arrangement": person["work_arrangement"], "willing_to_relocate": number % 7 == 0,
            "preferred_office_location_id": offices[person["office"]]["id"], "updated_at": stamp(REFERENCE_DATE),
        })
        writer.ensure("employee_availability", {"employee_id": employee_id}, {
            "availability_status": person["availability"], "capacity_percent": person["capacity"],
            "earliest_available_date": REFERENCE_DATE if person["capacity"] else date(2027, 4, 1) if person["allocation"] else REFERENCE_DATE + timedelta(days=1) if person["status"] == "ON_LEAVE" else None,
            "updated_at": stamp(REFERENCE_DATE),
        })
        for role in sorted({"EMPLOYEE", person["role"].upper()}):
            writer.ensure("employee_app_roles", {"employee_id": employee_id, "role_id": roles[role]["id"]})
        for skill in person["skills"]:
            writer.ensure("employee_skills", {"employee_id": employee_id, "skill_id": skills[skill["name"]]["id"]}, {
                "proficiency": skill["proficiency"], "years_experience": skill["years_experience"], "updated_at": stamp(REFERENCE_DATE),
            })
        if number <= 50:
            # Fictional achievements, visibly marked; no invented verification URL.
            issuer, title = ("Amazon Web Services", "Cloud fundamentals") if person["department"] == "Platform Operations" else (
                "Microsoft", "Data fundamentals") if person["department"] == "Data and Analytics" else (
                "ISTQB", "Software testing foundations") if person["department"] == "Quality Engineering" else (
                "Scrum.org", "Agile delivery foundations") if person["role"] == "manager" else ("Linux Foundation", "Software development fundamentals")
            writer.ensure("certifications", {"employee_id": employee_id, "credential_id": f"DEMO-V1-CERT-{number:03}"}, {
                "title": f"DEMO - {title} (fictional, not verified)", "issuing_organization": issuer,
                "issue_date": date(2026, 8, 3) + timedelta(days=number % 7),
                "expiration_date": date(2028, 8, 3) if number % 2 else None,
                "credential_url": None, "created_at": stamp(REFERENCE_DATE),
            })

    project_rows = {}
    for project in dataset["projects"]:
        office = offices[project["office"]]
        row = writer.ensure("projects", {"name": project["name"]}, {
            "client_name": f"Fictional client {project['number'] + 1:02}", "description": f"{MARKER} Fictional delivery brief; no real client data.",
            "source": "manager", "created_by": accounts[project["owner"]]["id"], "manager_id": accounts[project["owner"]]["id"],
            "office_location_id": office["id"], "work_arrangement": project["work_arrangement"].upper(),
            "status": "ACTIVE" if project["status"] == "Active" else "INCOMING", "version": 1,
            "start_date": project["start_date"], "end_date": project["end_date"], "created_at": stamp(date(2026, 9, 1)),
        })
        project_rows[project["number"]] = row
        details = {"status": project["status"], "work_arrangement": project["work_arrangement"], "location": office["city"],
                   "skills": [], "staffing": project["staffing"], "critical_periods": []}
        for need in project["skills"]:
            skill_id = skills[need["name"]]["id"]
            writer.ensure("project_skill_requirements", {"project_id": row["id"], "skill_id": skill_id}, {
                "priority": "MANDATORY" if need["priority"] == "mandatory" else "PREFERRED",
                "min_proficiency": need["proficiency"], "min_years_experience": None,
            })
            details["skills"].append({"skill_id": skill_id, "priority": need["priority"], "proficiency": need["proficiency"]})
        for need in project["staffing"]:
            writer.ensure("project_staffing_requirements", {"project_id": row["id"], "role_name": need["role"]}, {
                "seniority": "MID" if need["seniority"] == "Mid-level" else None, "headcount": need["headcount"], "notes": MARKER,
            })
        for label, start, end, importance in (
            ("Onboarding", project["start_date"], project["start_date"] + timedelta(days=4), "important"),
            ("Delivery", project["end_date"] - timedelta(days=4), project["end_date"], "critical"),
        ):
            writer.ensure("project_critical_periods", {"project_id": row["id"], "label": label}, {
                "start_date": start, "end_date": end, "importance": importance.upper(),
            })
            details["critical_periods"].append({"name": label, "start_date": start.isoformat(), "end_date": end.isoformat(), "importance": importance})
        writer.ensure("manager_project_briefs", {"project_id": row["id"]}, {"details": details})

    for person in people:
        employee_id = accounts[person["number"]]["id"]
        historical = writer.ensure("projects", {"name": f"{MARKER} {person['employee_number']} historical portal"}, {
            "client_name": "Fictional training client", "description": f"{MARKER} Historical employee experience.",
            "source": "employee", "created_by": employee_id, "manager_id": None, "office_location_id": offices[person["office"]]["id"],
            "work_arrangement": person["work_arrangement"], "status": "COMPLETED", "version": 1,
            "start_date": date(2026, 8, 10), "end_date": date(2026, 9, 18), "created_at": stamp(date(2026, 9, 19)),
        })
        writer.ensure("employee_projects", {"employee_id": employee_id, "project_id": historical["id"]}, {
            "role": person["title"], "responsibilities": f"{MARKER} Delivered documented project tasks and handover.",
            "start_date": historical["start_date"], "end_date": historical["end_date"], "allocation_percent": 100,
            "assignment_status": "COMPLETED", "assigned_at": stamp(historical["start_date"]),
        })
        if person["project"] is not None:
            project = project_rows[person["project"]]
            writer.ensure("employee_projects", {"employee_id": employee_id, "project_id": project["id"]}, {
                "role": person["title"], "responsibilities": f"{MARKER} Current delivery and operational responsibilities.",
                "start_date": project["start_date"], "end_date": project["end_date"], "allocation_percent": person["allocation"],
                "assignment_status": "ACTIVE", "assigned_at": stamp(project["start_date"]),
            })

    used, approved = defaultdict(int), defaultdict(set)
    for leave in dataset["leaves"]:
        employee_id = accounts[leave["employee"]]["id"]
        created = stamp(leave["start_date"], 7) if leave["planning_status"] == "UNPLANNED" else stamp(date(2026, 10, 19) if leave["status"] == "APPROVED" else date(2026, 11, 10))
        row = writer.ensure("leave_requests", {"employee_id": employee_id, "employee_remarks": f"{MARKER} Request {leave['number']:03}; fictional scheduling scenario."}, {
            "leave_type_id": leave_types[leave["type"]]["id"], "start_date": leave["start_date"], "end_date": leave["end_date"],
            "requested_days": leave["days"], "planning_status": leave["planning_status"], "status": leave["status"], "created_at": created,
        })
        if leave["status"] == "APPROVED":
            if leave["type"] != "LWOP":
                used[(employee_id, leave["type"])] += leave["days"]
            approved[employee_id].update(workdays(leave["start_date"], leave["end_date"]))
        manager = next(person["manager"] for person in people if person["number"] == leave["employee"])
        hr = 98 if leave["employee"] == 97 else 97
        actions = []
        if leave["status"] in ("APPROVED", "PENDING_HR"):
            actions.append(("MANAGER", "ENDORSED", manager))
        if leave["status"] == "APPROVED":
            actions.append(("HR", "APPROVED", hr))
        if leave["status"] == "REJECTED":
            actions = [("MANAGER", "REJECTED", manager)] if leave["number"] % 2 else [("MANAGER", "ENDORSED", manager), ("HR", "REJECTED", hr)]
        for step, (stage, action, reviewer) in enumerate(actions, 1):
            writer.ensure("leave_approvals", {"leave_request_id": row["id"], "review_stage": stage, "action": action}, {
                "reviewer_id": accounts[reviewer]["id"], "remarks": f"{MARKER} Fictional review.",
                "reviewed_at": created + timedelta(hours=step),
            })

    rng = Random(20261118)
    for person in people:
        employee_id = accounts[person["number"]]["id"]
        for code, low, high in (("VL", 10, 15), ("SL", 8, 15), ("EL", 2, 5)):
            writer.ensure("leave_balances", {"employee_id": employee_id, "leave_type_id": leave_types[code]["id"], "leave_year": 2026}, {
                "opening_days": rng.randint(low, high), "earned_days": 0, "used_days": used[(employee_id, code)], "adjusted_days": 0,
            })
        for day in attendance_days(person):
            state = "HOLIDAY" if day == HOLIDAY else "REST_DAY" if day.weekday() >= 5 else "ON_LEAVE" if day in approved[employee_id] else "ABSENT" if person["number"] in SUSPENDED or (person["number"] + day.day) % 37 == 0 else "PRESENT"
            writer.ensure("attendance_records", {"employee_id": employee_id, "work_date": day}, {
                "attendance_status": state,
                "clock_in": stamp(day) + timedelta(minutes=person["number"] % 11) if state == "PRESENT" else None,
                "clock_out": stamp(day, 18) + timedelta(minutes=person["number"] % 11) if state == "PRESENT" else None,
                "notes": f"{MARKER} Simulation calendar; not company policy.",
            })
    return writer, accounts


def run_seed(target: Target, demo_password: str, *, apply=False, confirm_database="", allow_development=False):
    target.authorize(apply=apply, confirm_database=confirm_database, allow_development=allow_development)
    if len(demo_password) < 12 or len(demo_password) > 128 or demo_password == target.password:
        raise SeedError("Use a separate 12-128 character demonstration login password")
    engine = create_engine(target.url(), isolation_level="SERIALIZABLE", connect_args={"options": "-c statement_timeout=120000 -c lock_timeout=5000"})
    try:
        with engine.begin() as connection:
            actual = connection.scalar(text("SELECT current_database()"))
            if actual != target.database or actual == "teyvatcore_test":
                raise SeedError("Connected database identity differs from the authorized target")
            if int(connection.scalar(text("SHOW server_version_num"))) // 10000 != 17:
                raise SeedError("This dataset is verified only for PostgreSQL 17")
            if not connection.scalar(text("SELECT pg_try_advisory_xact_lock(hashtext(:namespace))"), {"namespace": NAMESPACE}):
                raise SeedError("Another demo seed transaction is already running")
            tables, dataset = schema_preflight(connection), plan()
            namespace_preflight(connection, tables, dataset)
            writer, accounts = populate(connection, tables, dataset, demo_password)
            from dev_seed.validation import validate_dataset
            counts = validate_dataset(connection, tables, {number: row["id"] for number, row in accounts.items()})
            result = {"namespace": NAMESPACE, "reference_date": REFERENCE_DATE.isoformat(),
                      "target": f"{target.host}:{target.port}/{actual}", "counts": counts,
                      "inserted": dict(sorted(writer.inserted.items())), "reused": dict(sorted(writer.reused.items()))}
        return result
    finally:
        engine.dispose()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("host", "database", "user", "confirm-database"):
        parser.add_argument("--" + name, required=True)
    parser.add_argument("--port", required=True, type=int)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--allow-development", action="store_true")
    args = parser.parse_args()
    try:
        target = Target(args.host, args.port, args.database, args.user, os.environ.get("TEYVATCORE_SEED_DB_PASSWORD", ""))
        result = run_seed(target, os.environ.get("TEYVATCORE_DEMO_PASSWORD", ""), apply=args.apply,
                          confirm_database=args.confirm_database, allow_development=args.allow_development)
    except (SeedError, ValueError) as exc:
        parser.exit(1, f"Seed refused/rolled back: {exc}\n")
    except SQLAlchemyError:
        parser.exit(1, "Database operation failed; the seed transaction was rolled back. No credentials are logged.\n")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
