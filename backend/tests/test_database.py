# [START] DAY6-STEP48C: Verify test database identity

from sqlalchemy import text


def test_database_is_isolated(test_database):
    with test_database.connect() as connection:
        database_name = connection.scalar(
            text("SELECT current_database()")
        )

    assert database_name == "teyvatcore_test"


# [END] DAY6-STEP48C

# [START] DAY6-STEP49B: Verify transactional test writes

def test_database_transaction_rollback(db_session):
    from sqlalchemy import text

    db_session.execute(
        text(
            "CREATE TEMPORARY TABLE pytest_rollback_check "
            "(id INTEGER PRIMARY KEY, name TEXT)"
        )
    )

    db_session.execute(
        text(
            "INSERT INTO pytest_rollback_check (id, name) "
            "VALUES (1, 'TeyvatCore Test')"
        )
    )

    db_session.commit()

    result = db_session.scalar(
        text("SELECT name FROM pytest_rollback_check WHERE id = 1")
    )

    assert result == "TeyvatCore Test"

# [END] DAY6-STEP49B

# [START] DAY6-STEP50B: Verify application tables

from sqlalchemy import inspect


def test_application_tables_exist(test_database):
    inspector = inspect(test_database)

    expected_tables = {
        "employees",
        "skills",
        "employee_skills",
        "employee_files",
        "certifications",
        "projects",
        "employee_projects",
        "manager_project_briefs",
    }

    actual_tables = set(inspector.get_table_names())

    assert expected_tables.issubset(actual_tables)

# [END] DAY6-STEP50B

# [START] DAY6-STEP51: Verify rollback across tests

from sqlalchemy import text


def test_rollback_01_insert_employee(db_session):
    """Insert a temporary employee and commit within the test session."""

    db_session.execute(
        text("""
            INSERT INTO employees
                (email, full_name, hashed_password, role, is_active)
            VALUES
                (
                    'pytest-rollback@teyvatcore.test',
                    'Rollback Test Employee',
                    'not-a-real-password-hash',
                    'employee',
                    TRUE
                )
        """)
    )

    db_session.commit()

    count = db_session.scalar(
        text("""
            SELECT COUNT(*)
            FROM employees
            WHERE email = 'pytest-rollback@teyvatcore.test'
        """)
    )

    assert count == 1


def test_rollback_02_employee_does_not_exist(test_database):
    """Verify the previous test's committed data was rolled back."""

    with test_database.connect() as connection:
        count = connection.scalar(
            text("""
                SELECT COUNT(*)
                FROM employees
                WHERE email = 'pytest-rollback@teyvatcore.test'
            """)
        )

    assert count == 0

# [END] DAY6-STEP51
