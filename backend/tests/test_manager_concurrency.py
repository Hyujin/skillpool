"""Opt-in PostgreSQL tests that require an explicitly disposable server.

These tests commit data and create a fresh migration database. They never use
the regular per-test shared connection or the development database.
"""

import multiprocessing
import os
from datetime import date
from pathlib import Path
from queue import Empty
from uuid import uuid4

import pytest
from sqlalchemy import MetaData, create_engine, event, inspect, select, text
from sqlalchemy.orm import Session

from app.shared.models import Base, Employee, ManagerProjectBrief, Project, ProjectStaffingRequirement


@pytest.fixture
def disposable_server(test_database):
    if os.environ.get("TEST_DISPOSABLE_POSTGRES") != "1":
        pytest.skip("Requires TEST_DISPOSABLE_POSTGRES=1 on a disposable PostgreSQL server")
    url = test_database.url
    if url.database != "teyvatcore_test" or url.host != "127.0.0.1" or url.port in (5432, 5433):
        pytest.fail("Disposable tests require a separate loopback port and teyvatcore_test")
    return test_database


def _update_worker(url, employee_id, project_id, payload, barrier, results):
    """Each process owns its engine, connection, FastAPI app, and JWT request."""
    from fastapi.testclient import TestClient
    from app.core.security import create_access_token
    from app.main import app
    from app.modules.auth.router import get_db

    engine = create_engine(url, connect_args={"options": "-c statement_timeout=20000"})

    @event.listens_for(engine, "before_cursor_execute")
    def synchronize_updates(connection, cursor, statement, parameters, context, executemany):
        if statement.startswith("UPDATE projects SET") and "projects.version =" in statement:
            barrier.wait(timeout=15)

    def own_session():
        with Session(engine, autoflush=False, expire_on_commit=False) as session:
            yield session

    app.dependency_overrides[get_db] = own_session
    try:
        with TestClient(app) as client:
            response = client.put(f"/manager/projects/{project_id}", json=payload,
                                  headers={"Authorization": f"Bearer {create_access_token(employee_id)}"})
            results.put((response.status_code, response.json()))
    except Exception as exc:
        results.put(("error", repr(exc)))
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def test_independent_processes_cannot_overwrite_same_version(disposable_server):
    engine = disposable_server
    with Session(engine, expire_on_commit=False) as session:
        owner = Employee(email=f"concurrency-{uuid4().hex}@example.com", full_name="Concurrency manager",
                         hashed_password="not-used-by-this-jwt-test", role="manager", is_active=True)
        session.add(owner)
        session.flush()
        project = Project(name="Initial", source="manager", created_by=owner.id,
                          start_date=date(2026, 12, 1), end_date=date(2027, 3, 1))
        session.add(project)
        session.flush()
        details = {"status": "Draft", "work_arrangement": "Remote", "location": None,
                   "skills": [], "staffing": [], "critical_periods": []}
        session.add(ManagerProjectBrief(project_id=project.id, details=details))
        session.commit()
        owner_id, project_id = owner.id, project.id

    context = multiprocessing.get_context("spawn")
    barrier, results = context.Barrier(2), context.Queue()
    base = {"start_date": "2026-12-01", "end_date": "2027-03-01", "version": 1}
    workers = [context.Process(target=_update_worker, args=(
        engine.url.render_as_string(hide_password=False), owner_id, project_id,
        {**base, "name": label, "description": label,
         "staffing": [{"role": label, "headcount": 1}]}, barrier, results,
    )) for label in ("First submission", "Second submission")]
    try:
        for worker in workers:
            worker.start()
        for worker in workers:
            worker.join(timeout=35)
            assert not worker.is_alive(), "Concurrent request timed out"
            assert worker.exitcode == 0
        try:
            responses = [results.get(timeout=5), results.get(timeout=5)]
        except Empty:
            pytest.fail("Worker failed to return a response")
        assert sorted(str(status) for status, _ in responses) == ["200", "409"], responses
        winner = next(body for status, body in responses if status == 200)
        with Session(engine) as session:
            saved = session.get(Project, project_id)
            brief = session.get(ManagerProjectBrief, project_id)
            assert saved.version == 2
            assert saved.name == saved.description == winner["name"]
            assert brief.details["staffing"][0]["role"] == winner["name"]
            requirements = session.scalars(select(ProjectStaffingRequirement).where(
                ProjectStaffingRequirement.project_id == project_id)).all()
            assert len(requirements) == 1
            assert requirements[0].role_name == winner["name"]
            assert requirements[0].headcount == 1
            assert saved.manager_id == owner_id
            assert saved.status == "INCOMING" and saved.work_arrangement == "REMOTE"
    finally:
        for worker in workers:
            if worker.is_alive():
                worker.terminate()
                worker.join(timeout=5)
        results.close()


def test_additive_migration_preserves_existing_records(disposable_server):
    server = disposable_server
    # CREATE only a unique, new database on the explicitly disposable server.
    # It is reclaimed when that disposable server/container is stopped.
    database = "teyvatcore_migration_" + uuid4().hex
    with server.connect().execution_options(isolation_level="AUTOCOMMIT") as connection:
        connection.exec_driver_sql(f'CREATE DATABASE "{database}"')
    engine = create_engine(server.url.set(database=database))
    try:
        legacy = MetaData()
        for table in Base.metadata.sorted_tables:
            table.to_metadata(legacy)
        projects = legacy.tables["projects"]
        projects._columns.remove(projects.c.version)
        for constraint in list(projects.constraints):
            if constraint.name == "ck_project_version_positive":
                projects.constraints.remove(constraint)
        legacy.create_all(engine)
        with engine.begin() as connection:
            owner_id = connection.execute(legacy.tables["employees"].insert().values(
                email="legacy@example.com", full_name="Legacy manager", hashed_password="preserved",
                role="manager", is_active=True,
            ).returning(legacy.tables["employees"].c.id)).scalar_one()
            skill_id = connection.execute(legacy.tables["skills"].insert().values(
                name="Python", category="Engineering",
            ).returning(legacy.tables["skills"].c.id)).scalar_one()
            connection.execute(legacy.tables["employee_skills"].insert().values(
                employee_id=owner_id, skill_id=skill_id, proficiency="Advanced", years_experience=3.5,
            ))
            connection.execute(legacy.tables["certifications"].insert().values(
                employee_id=owner_id, title="Legacy certification", issuing_organization="Example",
                issue_date=date(2025, 1, 1), credential_id="keep-this-id",
            ))
            connection.execute(legacy.tables["employee_files"].insert().values(
                employee_id=owner_id, kind="resume", original_filename="resume.pdf",
                storage_key="legacy-resume.pdf", content_type="application/pdf", size_bytes=100,
            ))
            for source in ("employee", "manager"):
                project_id = connection.execute(projects.insert().values(
                    name=f"Legacy {source}", created_by=owner_id, source=source, start_date=date(2026, 1, 1),
                ).returning(projects.c.id)).scalar_one()
                connection.execute(legacy.tables["employee_projects"].insert().values(
                    employee_id=owner_id, project_id=project_id, role="Engineer",
                ))
                if source == "manager":
                    connection.execute(legacy.tables["manager_project_briefs"].insert().values(
                        project_id=project_id, details={"status": "Planning", "staffing": [{"role": "Engineer", "headcount": 2}]},
                    ))
            before = {table.name: connection.execute(select(table)).mappings().all()
                      for table in legacy.sorted_tables}
        migration = Path(__file__).resolve().parents[1] / "migrations" / "001_project_version.sql"
        with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as connection:
            connection.exec_driver_sql(migration.read_text(encoding="utf-8"))
        with engine.connect() as connection:
            after = {table.name: connection.execute(select(table)).mappings().all()
                     for table in legacy.sorted_tables}
            assert after == before
            assert connection.execute(text("SELECT version FROM projects")).scalars().all() == [1, 1]
        columns = {column["name"]: column for column in inspect(engine).get_columns("projects")}
        assert not columns["version"]["nullable"]
        assert str(columns["version"]["default"]) == "1"
        from sqlalchemy.exc import IntegrityError
        with pytest.raises(IntegrityError), engine.begin() as connection:
            connection.execute(text("UPDATE projects SET version = 0"))
        with pytest.raises(IntegrityError), engine.begin() as connection:
            connection.execute(text("UPDATE projects SET version = NULL"))
        with engine.begin() as connection:
            new_id = connection.execute(projects.insert().values(
                name="After migration", created_by=owner_id, source="employee", start_date=date(2026, 1, 1),
            ).returning(projects.c.id)).scalar_one()
            assert connection.scalar(text("SELECT version FROM projects WHERE id = :id"), {"id": new_id}) == 1
        # Re-running fails rather than resetting already-incremented versions.
        with engine.begin() as connection:
            connection.execute(text("UPDATE projects SET version = 3"))
        from sqlalchemy.exc import ProgrammingError
        with pytest.raises(ProgrammingError):
            with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as connection:
                connection.exec_driver_sql(migration.read_text(encoding="utf-8"))
        with engine.connect() as connection:
            assert connection.execute(text("SELECT version FROM projects")).scalars().all() == [3, 3, 3]
    finally:
        engine.dispose()
