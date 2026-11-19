"""Schema migration verification only on explicitly disposable PostgreSQL."""

from pathlib import Path
from uuid import uuid4
import os

import pytest
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import DBAPIError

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
