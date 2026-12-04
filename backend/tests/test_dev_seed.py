"""Pure safety tests plus opt-in integration tests on newly created databases."""

import json
import os
from collections import Counter
from pathlib import Path
from uuid import uuid4

import pytest
from pwdlib import PasswordHash
from sqlalchemy import MetaData, create_engine, inspect, select, text

from app.shared.models import Base
from dev_seed.dataset import NAMESPACE, REFERENCE_DATE, attendance_days, plan
from dev_seed.seeder import SeedError, Target, Writer, run_seed

DEMO_PASSWORD = "Fictional-Employees-2026!"


def test_pure_plan_is_deterministic_and_matches_distributions():
    dataset = plan()
    assert dataset == plan()
    people = dataset["people"]
    assert len(people) == 100
    assert Counter(p["office"] for p in people) == {"TAGUIG": 50, "CEBU": 30, "DAVAO": 20}
    assert Counter(p["role"] for p in people) == {"employee": 88, "manager": 8, "hr": 3, "admin": 1}
    assert Counter(p["status"] for p in people) == {"ACTIVE": 88, "ON_LEAVE": 6, "SUSPENDED": 2, "SEPARATED": 4}
    assert sum(len(p["skills"]) for p in people) == 500
    assert sum(len(attendance_days(p)) for p in people) == 2000
    assert len(dataset["leaves"]) == 60
    assert all(day <= REFERENCE_DATE for p in people for day in attendance_days(p))


@pytest.mark.parametrize("overrides,options", [
    ({}, {}), ({}, {"apply": True}),
    ({"database": "teyvatcore_test"}, {"apply": True, "confirm_database": "teyvatcore_test"}),
    ({"database": "teyvatcore"}, {"apply": True, "confirm_database": "teyvatcore"}),
    ({"database": "production"}, {"apply": True, "confirm_database": "production", "allow_development": True}),
    ({"host": "db.example.com"}, {"apply": True, "confirm_database": "teyvatcore_seed_verification"}),
    ({"port": 5433}, {"apply": True, "confirm_database": "teyvatcore_seed_verification"}),
    ({"port": 5432}, {"apply": True, "confirm_database": "teyvatcore_seed_verification"}),
    ({"database": "teyvatcore_seed_verification_prod-danger"}, {"apply": True, "confirm_database": "teyvatcore_seed_verification_prod-danger"}),
    ({"database": "teyvatcore_seed_verification_production"}, {"apply": True, "confirm_database": "teyvatcore_seed_verification_production"}),
    ({"password": ""}, {"apply": True, "confirm_database": "teyvatcore_seed_verification"}),
])
def test_unsafe_targets_rejected_before_connecting(monkeypatch, overrides, options):
    import dev_seed.seeder as module

    def forbidden_connection(*args, **kwargs):
        pytest.fail("Unsafe target reached engine creation")

    monkeypatch.setattr(module, "create_engine", forbidden_connection)
    config = {"host": "127.0.0.1", "port": 55440, "database": "teyvatcore_seed_verification", "user": "portal_user", "password": "test-db-password"}
    with pytest.raises(SeedError):
        run_seed(Target(**{**config, **overrides}), DEMO_PASSWORD, **options)


def test_development_requires_separate_explicit_opt_in_without_connecting():
    target = Target("127.0.0.1", 5433, "teyvatcore", "portal_user", "placeholder")
    target.authorize(apply=True, confirm_database="teyvatcore", allow_development=True)
    with pytest.raises(SeedError):
        target.authorize(apply=True, confirm_database="teyvatcore", allow_development=False)


@pytest.mark.parametrize("password", ["short", "test-db-password"])
def test_login_password_must_be_strong_and_separate_from_database_password(monkeypatch, password):
    import dev_seed.seeder as module
    monkeypatch.setattr(module, "create_engine", lambda *a, **k: pytest.fail("Connected before credential validation"))
    target = Target("127.0.0.1", 55440, "teyvatcore_seed_verification", "portal_user", "test-db-password")
    with pytest.raises(SeedError, match="separate"):
        run_seed(target, password, apply=True, confirm_database=target.database)


@pytest.mark.parametrize("wrong_identity", [True, False])
def test_actual_database_identity_and_server_version_are_checked_before_writes(monkeypatch, wrong_identity):
    from contextlib import contextmanager
    import dev_seed.seeder as module
    target = Target("127.0.0.1", 55440, "teyvatcore_seed_verification", "portal_user", "test-db-password")

    class Connection:
        def scalar(self, statement):
            if str(statement) == "SELECT current_database()":
                return "teyvatcore" if wrong_identity else target.database
            if str(statement) == "SHOW server_version_num":
                return "180000"
            pytest.fail("Reached database writes/reflection after failed identity/version check")

    class Engine:
        @contextmanager
        def begin(self):
            yield Connection()

        def dispose(self):
            pass

    monkeypatch.setattr(module, "create_engine", lambda *a, **k: Engine())
    with pytest.raises(SeedError, match="identity|PostgreSQL 17"):
        run_seed(target, DEMO_PASSWORD, apply=True, confirm_database=target.database)


@pytest.fixture(scope="module")
def fresh_database_factory():
    if os.environ.get("SEED_VERIFICATION_FRESH") != "1":
        pytest.skip("Requires explicit fresh-container seed verification opt-in")
    port = int(os.environ.get("TEST_POSTGRES_PORT", "0"))
    if port in (0, 5432, 5433) or os.environ.get("TEST_DISPOSABLE_POSTGRES") != "1":
        pytest.fail("Seed integration tests require the newly created disposable server on a separate port")
    password = os.environ["POSTGRES_PASSWORD"]
    admin = create_engine(Target("127.0.0.1", port, "teyvatcore_test", "portal_user", password).url())
    engines = []

    def create():
        database = "teyvatcore_seed_verification_" + uuid4().hex
        with admin.connect().execution_options(isolation_level="AUTOCOMMIT") as connection:
            assert connection.scalar(text("SELECT current_database()")) == "teyvatcore_test"
            # Only CREATE a unique new database inside the explicitly disposable container.
            connection.exec_driver_sql(f'CREATE DATABASE "{database}"')
        target = Target("127.0.0.1", port, database, "portal_user", password)
        engine = create_engine(target.url())
        engines.append(engine)
        assert not inspect(engine).get_table_names()
        Base.metadata.create_all(engine)
        fixture = Path(__file__).resolve().parents[1] / "dev_seed" / "verification_schema.sql"
        with engine.begin() as connection:
            connection.exec_driver_sql(fixture.read_text(encoding="utf-8"))
        metadata = MetaData(schema="public")
        metadata.reflect(engine)
        with engine.begin() as connection:
            employees = metadata.tables["public.employees"]
            employee_id = connection.execute(employees.insert().values(
                email="protected@example.com", full_name="Protected existing employee", hashed_password="existing-hash-not-managed-by-seeder",
                role="employee", is_active=True,
            ).returning(employees.c.id)).scalar_one()
            connection.execute(metadata.tables["public.projects"].insert().values(
                name="Protected existing project", source="employee", created_by=employee_id,
                start_date=REFERENCE_DATE,
            ))
            connection.execute(metadata.tables["public.skills"].insert().values(name="Python", category="Existing classification"))
        return target, engine

    yield create
    for engine in engines:
        engine.dispose()
    admin.dispose()


def snapshot(engine):
    metadata = MetaData(schema="public")
    metadata.reflect(engine)
    result = {}
    with engine.connect() as connection:
        for table in metadata.sorted_tables:
            rows = connection.execute(select(table)).mappings().all()
            result[table.name] = {tuple(row[col.name] for col in table.primary_key.columns):
                                 json.dumps(dict(row), sort_keys=True, default=str) for row in rows}
    return result


@pytest.fixture(scope="module")
def seeded(fresh_database_factory):
    target, engine = fresh_database_factory()
    before = snapshot(engine)
    first = run_seed(target, DEMO_PASSWORD, apply=True, confirm_database=target.database)
    after_first = snapshot(engine)
    with engine.connect() as connection:
        sequences_before = connection.execute(text("SELECT sequencename,last_value FROM pg_sequences WHERE schemaname='public' ORDER BY sequencename")).all()
    second = run_seed(target, DEMO_PASSWORD, apply=True, confirm_database=target.database)
    after_second = snapshot(engine)
    with engine.connect() as connection:
        sequences_after = connection.execute(text("SELECT sequencename,last_value FROM pg_sequences WHERE schemaname='public' ORDER BY sequencename")).all()
    print("\nSEED_FIRST_RUN=" + json.dumps(first, sort_keys=True))
    print("SEED_SECOND_RUN=" + json.dumps(second, sort_keys=True))
    return target, engine, first, second, before, after_first, after_second, sequences_before, sequences_after


@pytest.mark.parametrize("table,count", [
    ("employees", 100), ("employee_profiles", 100), ("employee_employment", 100),
    ("employee_app_roles", 112), ("employee_availability", 100), ("employee_skills", 500),
    ("certifications", 50), ("projects", 112), ("manager_project_briefs", 12),
    ("employee_projects", 170), ("project_skill_requirements", 36), ("project_critical_periods", 24),
    ("leave_balances", 300), ("leave_requests", 60), ("leave_approvals", 80), ("attendance_records", 2000),
])
def test_verified_database_counts(seeded, table, count):
    assert seeded[2]["counts"][table] == count


def test_idempotency_preserves_every_row_and_does_not_advance_sequences(seeded):
    _, _, first, second, _, after_first, after_second, sequences_before, sequences_after = seeded
    assert after_first == after_second
    assert sequences_before == sequences_after
    assert sum(second["inserted"].values()) == 0
    assert second["counts"] == first["counts"]
    assert second["reused"]["employees"] == 100


def test_existing_non_demo_records_and_catalogs_are_unchanged(seeded):
    _, _, _, _, before, after, *_ = seeded
    for table, rows in before.items():
        for key, value in rows.items():
            assert after[table][key] == value, (table, key)


def test_passwords_are_hashed_and_login_password_verifies(seeded):
    _, engine, *_ = seeded
    with engine.connect() as connection:
        hashes = connection.execute(text("SELECT hashed_password FROM employees WHERE email LIKE 'demo.employee%@example.com' ORDER BY email")).scalars().all()
    assert len(hashes) == len(set(hashes)) == 100  # Independent secure random salts.
    assert all(value.startswith("$argon2id$") and DEMO_PASSWORD not in value for value in hashes)
    hasher = PasswordHash.recommended()
    assert all(hasher.verify(DEMO_PASSWORD, value) for value in (hashes[0], hashes[42], hashes[-1]))


def test_all_references_and_business_invariants_are_validated(seeded):
    # run_seed performs all cross-table checks before committing either run.
    assert seeded[2]["namespace"] == NAMESPACE
    assert seeded[2]["counts"] == seeded[3]["counts"]


def test_manually_changed_demo_data_is_not_overwritten(seeded):
    from dev_seed.seeder import namespace_preflight, populate, schema_preflight
    _, engine, *_ = seeded
    before = snapshot(engine)
    with engine.connect() as connection:
        transaction = connection.begin()
        try:
            connection.execute(text("UPDATE employees SET full_name='User edited demo name' WHERE email='demo.employee001@example.com'"))
            tables = schema_preflight(connection)
            namespace_preflight(connection, tables, plan())
            with pytest.raises(SeedError, match="refusing overwrite"):
                populate(connection, tables, plan(), DEMO_PASSWORD)
        finally:
            transaction.rollback()
    assert snapshot(engine) == before


def test_failure_after_inserts_rolls_back_every_seed_record(fresh_database_factory, monkeypatch):
    target, engine = fresh_database_factory()
    before = snapshot(engine)
    original = Writer.ensure

    def fail_after_account_insert(self, name, *args, **kwargs):
        result = original(self, name, *args, **kwargs)
        if name == "employees":
            raise RuntimeError("Injected failure after references and account INSERT")
        return result

    monkeypatch.setattr(Writer, "ensure", fail_after_account_insert)
    with pytest.raises(RuntimeError, match="Injected failure"):
        run_seed(target, DEMO_PASSWORD, apply=True, confirm_database=target.database)
    assert snapshot(engine) == before


def test_reserved_namespace_collision_refuses_without_modifying_existing_rows(fresh_database_factory):
    target, engine = fresh_database_factory()
    with engine.begin() as connection:
        connection.execute(text("INSERT INTO employees(email,full_name,hashed_password,role,is_active) VALUES ('demo.employee001@example.com','Do not adopt me','unrelated-hash','employee',true)"))
    before = snapshot(engine)
    with pytest.raises(SeedError, match="occupied or incomplete"):
        run_seed(target, DEMO_PASSWORD, apply=True, confirm_database=target.database)
    assert snapshot(engine) == before


@pytest.mark.parametrize("mutation,message", [
    ("UPDATE leave_balances SET used_days=used_days+1 WHERE employee_id=(SELECT id FROM employees WHERE email='demo.employee020@example.com')", "approved leave"),
    ("UPDATE attendance_records SET attendance_status='PRESENT' WHERE id=(SELECT id FROM attendance_records WHERE attendance_status='ON_LEAVE' LIMIT 1)", "approved leave incorrectly"),
    ("UPDATE employee_projects SET allocation_percent=10 WHERE id=(SELECT id FROM employee_projects WHERE assignment_status='ACTIVE' LIMIT 1)", "remaining capacity"),
    ("UPDATE employee_availability SET capacity_percent=0 WHERE employee_id=(SELECT employee_id FROM employee_availability WHERE availability_status='BENCH' LIMIT 1)", "remaining capacity"),
    ("UPDATE manager_project_briefs SET details=jsonb_set(details::jsonb,'{skills,0,skill_id}','999999')::json WHERE project_id=(SELECT min(project_id) FROM manager_project_briefs)", "skill representations"),
    ("UPDATE project_staffing_requirements SET headcount=headcount+1 WHERE id=(SELECT min(id) FROM project_staffing_requirements)", "staffing representations"),
    ("UPDATE leave_approvals a SET reviewer_id=r.employee_id FROM leave_requests r WHERE a.leave_request_id=r.id AND r.employee_remarks LIKE '[DEMO:v1]%' AND a.id=(SELECT min(id) FROM leave_approvals)", "self-approval"),
    ("UPDATE employee_employment SET reporting_manager_id=employee_id WHERE employee_number='DEMO-020'", "reporting hierarchy"),
])
def test_validation_detects_cross_table_corruption(seeded, mutation, message):
    from dev_seed.seeder import schema_preflight
    from dev_seed.validation import validate_dataset
    from sqlalchemy.exc import IntegrityError
    _, engine, *_ = seeded
    before = snapshot(engine)
    with engine.connect() as connection:
        transaction = connection.begin()
        try:
            # The DB itself rejects self-reporting; other corruptions require cross-table validation.
            if message == "reporting hierarchy":
                with pytest.raises(IntegrityError):
                    connection.execute(text(mutation))
            else:
                connection.execute(text(mutation))
                accounts = {int(row["email"].split("employee")[1].split("@")[0]): row["id"]
                            for row in connection.execute(text("SELECT id,email FROM employees WHERE email LIKE 'demo.employee%@example.com'")).mappings()}
                with pytest.raises(SeedError, match=message):
                    validate_dataset(connection, schema_preflight(connection), accounts)
        finally:
            transaction.rollback()
    assert snapshot(engine) == before


def test_schema_mismatch_never_creates_or_migrates_tables(fresh_database_factory):
    # Use a fresh non-extended database, without dropping anything from existing schemas.
    target, engine = fresh_database_factory()
    bad_target = Target(target.host, target.port, "teyvatcore_seed_verification_" + uuid4().hex, target.user, target.password)
    admin = create_engine(target.url())
    with admin.connect().execution_options(isolation_level="AUTOCOMMIT") as connection:
        connection.exec_driver_sql(f'CREATE DATABASE "{bad_target.database}"')
    bad_engine = create_engine(bad_target.url())
    try:
        with pytest.raises(SeedError, match="Missing extended-schema"):
            run_seed(bad_target, DEMO_PASSWORD, apply=True, confirm_database=bad_target.database)
        assert inspect(bad_engine).get_table_names() == []
    finally:
        bad_engine.dispose()
        admin.dispose()


def test_misconfigured_leave_catalog_is_not_silently_changed(fresh_database_factory):
    target, engine = fresh_database_factory()
    with engine.begin() as connection:
        connection.execute(text("UPDATE leave_types SET is_paid=true WHERE code='LWOP'"))
    before = snapshot(engine)
    with pytest.raises(SeedError, match="paid/unpaid"):
        run_seed(target, DEMO_PASSWORD, apply=True, confirm_database=target.database)
    assert snapshot(engine) == before


def test_manager_save_on_extended_seed_preserves_independent_records(seeded):
    """Real extended-schema assignments/allocations/invitations stay independent."""
    from sqlalchemy.orm import Session
    from app.shared.models import Employee, ManagerProjectBrief, Project
    from app.modules.manager.schemas import ManagerProjectUpdate
    from app.modules.manager.service import persist

    _, engine, *_ = seeded
    metadata = MetaData(schema='public')
    metadata.reflect(engine)
    with engine.connect() as connection:
        outer = connection.begin()
        try:
            with Session(bind=connection, join_transaction_mode='create_savepoint', expire_on_commit=False) as session:
                project = session.scalars(select(Project).where(Project.source=='manager').order_by(Project.id)).first()
                owner = session.get(Employee, project.created_by)
                brief = session.get(ManagerProjectBrief, project.id)
                connection.execute(metadata.tables['public.project_invitations'].insert().values(
                    project_id=project.id, employee_id=owner.id, invited_by=owner.id))

                def rows():
                    return {t.name:[dict(r) for r in connection.execute(select(t).order_by(*t.primary_key.columns)).mappings()]
                            for t in metadata.sorted_tables}

                before = rows()
                payload = ManagerProjectUpdate.model_validate({**brief.details,
                    'name':project.name+' changed', 'client_name':project.client_name,
                    'description':project.description,'start_date':project.start_date,
                    'end_date':project.end_date,'version':project.version,
                    'staffing':[{**item,'headcount':item['headcount']+1} for item in brief.details['staffing']]})
                result = persist(session, owner, payload, project.id)
                assert result['version']==2
                after=rows()
                scoped={'projects':'id','manager_project_briefs':'project_id',
                        'project_skill_requirements':'project_id','project_staffing_requirements':'project_id',
                        'project_critical_periods':'project_id'}
                for name, original in before.items():
                    if name in scoped:
                        field=scoped[name]
                        assert [r for r in original if r[field]!=project.id]==[r for r in after[name] if r[field]!=project.id]
                    else:
                        assert original==after[name], name
                for name in ('project_skill_requirements','project_staffing_requirements','project_critical_periods'):
                    assert {r['id'] for r in before[name]}=={r['id'] for r in after[name]}
                assert session.get(Project,project.id).office_location_id is not None
        finally:
            outer.rollback()
