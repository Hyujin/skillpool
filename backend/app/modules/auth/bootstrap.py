"""Opt-in development initialization step. It performs no schema writes."""

import argparse
import os

from pydantic import ValidationError
from sqlalchemy import func, select, text
from sqlalchemy.exc import SQLAlchemyError

from app.core.database import DATABASE_URL, SessionLocal
from app.modules.auth.accounts import AccountInput, email_key, insert_account
from app.modules.auth.imports import development_enabled
from app.modules.auth.router import password_hash
from app.modules.employment_authority import access_available
from app.shared.schemas import EmployeeCreate
from app.shared.models import Employee


def bootstrap_administrator(db, expected_database):
    if not development_enabled() or os.getenv("SKILLPOOL_BOOTSTRAP_ADMIN") != "1":
        raise ValueError("Administrator bootstrap requires explicit local development configuration.")
    if not expected_database or expected_database != DATABASE_URL.database:
        raise ValueError("The expected database must match the configured database.")
    if expected_database.casefold() == "teyvatcore" and os.getenv("SKILLPOOL_BOOTSTRAP_PROTECTED_DATABASE") != expected_database:
        raise ValueError("Bootstrap of the protected database requires explicit target-specific authorization.")
    try:
        config = EmployeeCreate(
            full_name=os.getenv("SKILLPOOL_BOOTSTRAP_ADMIN_NAME", ""),
            email=os.getenv("SKILLPOOL_BOOTSTRAP_ADMIN_EMAIL", ""),
            password=os.getenv("SKILLPOOL_BOOTSTRAP_ADMIN_PASSWORD", ""),
        )
        account = AccountInput(full_name=config.full_name, email=config.email, role="admin")
    except ValidationError:
        raise ValueError("Set a valid bootstrap name, email, and 12–128 character password.") from None
    if db.scalar(text("SELECT current_database()")) != expected_database:
        raise ValueError("Connected database does not match the expected database.")
    if not db.scalar(text("""
        SELECT to_regclass('public.employees') IS NOT NULL
           AND to_regclass('public.account_activations') IS NOT NULL
    """)):
        raise ValueError("Initialize the core schema and apply migration 013 before bootstrapping.")
    email = email_key(account.email)
    db.execute(text("SELECT pg_advisory_xact_lock(hashtext('skillpool-bootstrap-admin'))"))
    matches = db.scalars(select(Employee).where(func.lower(Employee.email) == email).limit(2)).all()
    if matches:
        if len(matches) != 1 or matches[0].role.lower() != "admin" or not matches[0].is_active:
            raise ValueError("The configured email conflicts with an existing account.")
        db.commit()
        return False
    if db.scalar(select(Employee.id).where(func.lower(Employee.role) == "admin").limit(1)):
        raise ValueError("An administrator already exists. Use the administration workspace for additional accounts.")
    if access_available(db) and os.getenv("SKILLPOOL_BOOTSTRAP_TECHNICAL")!="1":
        raise ValueError("Explicitly authorize the initial technical administrator with SKILLPOOL_BOOTSTRAP_TECHNICAL=1.")
    employee=insert_account(db, account, password_hash.hash(config.password), active=True)
    if employee is None:
        raise ValueError("The configured email conflicts with an existing account.")
    if access_available(db):
        db.execute(text("""
            INSERT INTO account_technical_authorizations(employee_id,authorized_by,reason)
            VALUES (:id,:id,'Explicit operator-authorized initial technical administrator')
        """),{"id":employee.id})
    db.commit()
    return True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--expect-database", required=True)
    args = parser.parse_args()
    try:
        with SessionLocal() as db:
            created = bootstrap_administrator(db, args.expect_database)
    except ValueError as error:
        parser.exit(2, f"{error}\n")
    except SQLAlchemyError:
        parser.exit(2, "Bootstrap failed while accessing the database. Check schema and connectivity.\n")
    print("Development administrator created." if created else "Development administrator already exists.")


if __name__ == "__main__":
    main()
