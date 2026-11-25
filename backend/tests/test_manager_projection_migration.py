"""Schema migration verification only on explicitly disposable PostgreSQL."""

from datetime import date
from pathlib import Path
from uuid import uuid4
import os

import pytest
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import DBAPIError

from app.modules.manager.recommendation_repository import FACTS
from app.modules.manager.recommendations import capacity
from app.shared.models import Base

@pytest.fixture
def disposable_server(test_database):
    if os.environ.get('TEST_DISPOSABLE_POSTGRES') != '1':
        pytest.skip('Requires TEST_DISPOSABLE_POSTGRES=1 on a disposable PostgreSQL server')
    url = test_database.url
    if url.database != 'teyvatcore_test' or url.host != '127.0.0.1' or url.port in (5432, 5433):
        pytest.fail('Migration tests require a separate loopback port and teyvatcore_test')
    return test_database


@pytest.mark.parametrize('schema', ['core', 'populated', 'incompatible'])
def test_projection_migration_preserves_records_and_is_repeatable(disposable_server, schema):
    server = disposable_server
    database = 'teyvatcore_projection_' + uuid4().hex
    with server.connect().execution_options(isolation_level='AUTOCOMMIT') as c:
        c.exec_driver_sql(f'CREATE DATABASE "{database}"')
    engine = create_engine(server.url.set(database=database))
    try:
        with engine.begin() as c:
            c.exec_driver_sql("""
                CREATE TABLE employees (id integer PRIMARY KEY);
                CREATE TABLE skills (id integer PRIMARY KEY);
                CREATE TABLE projects (
                  id integer PRIMARY KEY, created_by integer REFERENCES employees(id),
                  name varchar(200), source varchar(30), version integer NOT NULL DEFAULT 1 CHECK(version>=1));
                CREATE TABLE manager_project_briefs (
                  project_id integer PRIMARY KEY REFERENCES projects(id), details json NOT NULL);
                INSERT INTO employees VALUES(1);
                INSERT INTO skills VALUES(1);
                INSERT INTO projects VALUES(1,1,'Preserve this project','manager',7);
                INSERT INTO manager_project_briefs VALUES(1,'{"status":"Active","skills":[]}');
            """)
        migration = (Path(__file__).resolve().parents[1] / 'migrations' /
                     '002_manager_requirement_projections.sql').read_text(encoding='utf-8')
        if schema == 'populated':
            with engine.connect().execution_options(isolation_level='AUTOCOMMIT') as c:
                c.exec_driver_sql(migration)
            with engine.begin() as c:
                c.exec_driver_sql("""
                    ALTER TABLE project_staffing_requirements ALTER COLUMN role_name TYPE varchar(120);
                    ALTER TABLE project_critical_periods ALTER COLUMN label TYPE varchar(120);
                    INSERT INTO project_skill_requirements(project_id,skill_id,priority,min_proficiency,min_years_experience)
                      VALUES(1,1,'REQUIRED','Advanced',4.5);
                    INSERT INTO project_staffing_requirements(project_id,role_name,seniority,headcount,notes)
                      VALUES(1,'Engineer','SENIOR',2,'Keep this note');
                    INSERT INTO project_critical_periods(project_id,label,start_date,end_date,importance)
                      VALUES(1,'Release','2026-12-01','2026-12-02','NORMAL');
                """)
        elif schema == 'incompatible':
            with engine.begin() as c:
                c.exec_driver_sql('CREATE TABLE project_staffing_requirements(id bigint PRIMARY KEY, notes integer)')

        def snapshot():
            with engine.connect() as c:
                return {name: [dict(r) for r in c.execute(text(f'SELECT * FROM "{name}" ORDER BY 1')).mappings()]
                        for name in inspect(c).get_table_names()}

        before = snapshot()
        if schema == 'incompatible':
            with pytest.raises(DBAPIError) as error:
                with engine.connect().execution_options(isolation_level='AUTOCOMMIT') as c:
                    c.exec_driver_sql(migration)
            assert 'Unexpected schema' in str(error.value.orig)
            assert snapshot() == before
            return
        for _ in range(2):
            with engine.connect().execution_options(isolation_level='AUTOCOMMIT') as c:
                c.exec_driver_sql(migration)
        after = snapshot()
        for name, rows in before.items():
            if name == 'projects':
                assert [{k:r[k] for k in rows[0]} for r in after[name]] == rows
            else:
                assert after[name] == rows
        if schema == 'core':
            assert after['project_skill_requirements'] == after['project_staffing_requirements'] == after['project_critical_periods'] == []
            assert after['projects'][0]['manager_id'] is None  # no automatic legacy reconciliation
        for table, column in [('project_staffing_requirements','role_name'),('project_critical_periods','label')]:
            assert next(x for x in inspect(engine).get_columns(table) if x['name']==column)['type'].length == 150
        assert after['projects'][0]['version'] == 7
    finally:
        engine.dispose()  # New databases disappear with their disposable container.

@pytest.fixture
def workforce_database(disposable_server):
    database = "teyvatcore_workforce_" + uuid4().hex
    with disposable_server.connect().execution_options(isolation_level="AUTOCOMMIT") as connection:
        connection.exec_driver_sql(f'CREATE DATABASE "{database}"')
    engine = create_engine(disposable_server.url.set(database=database))
    try:
        with engine.begin() as connection:
            Base.metadata.create_all(connection)
            # These tests exercise migration 004 against a pre-004 assignment
            # table. The current ORM already defines its scheduling columns.
            connection.exec_driver_sql("""
                ALTER TABLE employee_projects
                  DROP COLUMN start_date,
                  DROP COLUMN end_date,
                  DROP COLUMN allocation_percent,
                  DROP COLUMN assignment_status
            """)
        yield engine
    finally:
        engine.dispose()


def apply_sql(connection, path):
    connection.exec_driver_sql(path.read_text(encoding="utf-8"), execution_options={"no_parameters": True})


@pytest.mark.parametrize("legacy", [False, True])
def test_workforce_migration_preserves_legacy_data_and_supports_fresh_installs(workforce_database, legacy):
    backend = Path(__file__).resolve().parents[1]
    with workforce_database.connect().execution_options(isolation_level="AUTOCOMMIT") as connection:
        apply_sql(connection, backend / "migrations" / "002_manager_requirement_projections.sql")
        if legacy:
            apply_sql(connection, backend / "migrations" / "003_analyst_conversation_store.sql")
            apply_sql(connection, backend / "dev_seed" / "verification_schema.sql")
            connection.exec_driver_sql(
                "ALTER TABLE employee_projects ALTER COLUMN assignment_status SET DEFAULT 'ACTIVE'"
            )
        connection.exec_driver_sql("""
            INSERT INTO employees(id, email, full_name, hashed_password, role, is_active)
              VALUES (100, 'owner@example.com', 'Fictional Owner', 'unused', 'manager', true);
            INSERT INTO projects(id, name, source, created_by, start_date)
              VALUES (100, 'Fictional Project', 'manager', 100, '2026-12-01');
            INSERT INTO manager_project_briefs(project_id, details) VALUES (100, '{}');
            INSERT INTO employee_projects(employee_id, project_id, role)
              VALUES (100, 100, 'Engineer');
        """)
        if legacy:
            connection.exec_driver_sql("""
                INSERT INTO job_titles(id, title) VALUES (100, 'Fictional Engineer');
                INSERT INTO employee_employment(employee_id, job_title_id, seniority)
                  VALUES (100, 100, 'SENIOR');
                INSERT INTO employee_availability(employee_id, availability_status)
                  VALUES (100, 'BENCH');
                INSERT INTO leave_requests(employee_id, leave_type_id, start_date, end_date, requested_days, status)
                  SELECT 100, min(id), '2026-12-03', '2026-12-03', 1, 'APPROVED' FROM leave_types;
                UPDATE employee_projects
                  SET start_date='2026-12-01', end_date='2026-12-04', allocation_percent=40
                  WHERE employee_id=100;
            """)
        for _ in range(2):
            apply_sql(connection, backend / "migrations" / "004_workforce_schema.sql")
        assert (connection.scalar(text("SELECT to_regclass('public.analyst_segments')")) is not None) == legacy
        facts = connection.execute(FACTS, {"project_id": 100, "owner_id": 100}).scalar_one()
        employee, = facts["people"]
        assignment, = employee["assignments"]
        default = connection.scalar(text("""
            SELECT column_default FROM information_schema.columns
            WHERE table_schema='public' AND table_name='employee_projects' AND column_name='assignment_status'
        """))
        assert facts["project"]["name"] == "Fictional Project"
        assert assignment["status"] == ("ACTIVE" if legacy else "UNKNOWN")
        assert default.startswith("'ACTIVE'" if legacy else "'UNKNOWN'")
        if legacy:
            assert assignment["allocation"] == 40
            assert employee["job_title"] == "Fictional Engineer"
            assert employee["availability"]["status"] == "BENCH"
            assert employee["leave"][0]["status"] == "APPROVED"
        else:
            assert assignment["allocation"] is None
            available, _, flags = capacity(employee, date(2026, 12, 1), date(2026, 12, 4), [])
            assert available["minimum_percent"] == 0
            assert "Unknown overlapping assignment dates, status or allocation" in flags
            assert employee["leave"] == []
            assert connection.scalar(text("SELECT count(*) FROM salary_grades")) == 0
            assert connection.scalar(text("SELECT count(*) FROM leave_types")) == 0
            apply_sql(connection, backend / "migrations" / "003_analyst_conversation_store.sql")
            assert connection.scalar(text("SELECT to_regclass('public.analyst_segments')")) is not None


@pytest.mark.parametrize(("drift", "diagnostic"), [
    ("CREATE TABLE job_titles (id integer PRIMARY KEY, title varchar(60) NOT NULL)",
     "incompatible column public.job_titles.id"),
    ("CREATE TABLE job_titles (id integer GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY, "
     "title varchar(120) NOT NULL, is_active boolean NOT NULL DEFAULT true)",
     "missing or incompatible constraint on public.job_titles"),
    ("CREATE TABLE employee_availability (employee_id integer PRIMARY KEY,"
     " availability_status varchar(30) NOT NULL DEFAULT 'UNKNOWN'"
     " CHECK(availability_status IN ('UNKNOWN','BENCH','PARTIALLY_ALLOCATED','FULLY_ALLOCATED','UNAVAILABLE')),"
     " earliest_available_date date, capacity_percent numeric(5,2) CHECK(capacity_percent BETWEEN 0 AND 100),"
     " updated_at timestamptz NOT NULL DEFAULT now())",
     "missing or incompatible constraint on public.employee_availability"),
    ("CREATE INDEX idx_leave_employee_dates ON employee_projects(employee_id)",
     "incompatible index public.idx_leave_employee_dates"),
    ("ALTER TABLE employee_projects ADD COLUMN assignment_status varchar(25) NOT NULL DEFAULT 'MISSING'",
     "incompatible column public.employee_projects.assignment_status"),
    ("ALTER TABLE employee_projects ADD COLUMN assignment_status varchar(25) NOT NULL DEFAULT 'UNKNOWN'"
     " CHECK (assignment_status <> 'ACTIVE')",
     "unexpected constraint on public.employee_projects"),
])
def test_workforce_migration_rejects_drift_and_rolls_back(workforce_database, drift, diagnostic):
    migrations = Path(__file__).resolve().parents[1] / "migrations"
    with workforce_database.connect().execution_options(isolation_level="AUTOCOMMIT") as connection:
        apply_sql(connection, migrations / "002_manager_requirement_projections.sql")
        connection.exec_driver_sql(drift)
        before = inspect(connection).get_table_names()
        with pytest.raises(DBAPIError, match=diagnostic):
            apply_sql(connection, migrations / "004_workforce_schema.sql")
        connection.exec_driver_sql("ROLLBACK")
        assert inspect(connection).get_table_names() == before
        assert "allocation_percent" not in {column["name"] for column in inspect(connection).get_columns("employee_projects")}


def test_workforce_migration_requires_manager_projection_schema(workforce_database):
    migrations = Path(__file__).resolve().parents[1] / "migrations"
    with workforce_database.connect().execution_options(isolation_level="AUTOCOMMIT") as connection:
        # Current ORM initialization includes these fields. Simulate an older
        # schema missing part of the projection contract established by 002.
        connection.exec_driver_sql("ALTER TABLE projects RENAME COLUMN work_arrangement TO legacy_work_arrangement")
        with pytest.raises(DBAPIError, match="requires the core schema and migration 002"):
            apply_sql(connection, migrations / "004_workforce_schema.sql")
        connection.exec_driver_sql("ROLLBACK")
        assert connection.scalar(text("SELECT to_regclass('public.employee_employment')")) is None
        apply_sql(connection, migrations / "002_manager_requirement_projections.sql")
        apply_sql(connection, migrations / "004_workforce_schema.sql")
        assert connection.scalar(text("SELECT to_regclass('public.employee_employment')")) is not None
