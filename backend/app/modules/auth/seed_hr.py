"""Provision one fictional HR account on an explicitly selected local test database."""

import argparse
import os
from pathlib import Path

from fastapi import HTTPException
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.core.database import DATABASE_URL, SessionLocal
from app.modules.auth.accounts import AccountInput, existing_account, provision, require_activation_schema
from app.modules.auth.imports import development_enabled

HR_FIXTURE_EMAIL = "hr-fixture@skillpool.example.com"
HR_FIXTURE_NAME = "SkillPool HR Test Account"


def seed_hr_account(db, expected_database: str, activation_file: Path) -> bool:
    if not development_enabled() or os.getenv("SKILLPOOL_SEED_HR") != "1":
        raise ValueError("HR seeding requires explicit local development configuration.")
    if (expected_database not in {"teyvatcore_test", "skillpool_hr_test"}
            or expected_database != DATABASE_URL.database or DATABASE_URL.port in {None, 5432, 5433}):
        raise ValueError("Use an explicitly selected disposable HR test database on a separate loopback port.")
    if db.scalar(text("SELECT current_database()")) != expected_database:
        raise ValueError("Connected database does not match the expected database.")
    path = activation_file.parent.resolve() / activation_file.name
    if path.resolve().is_relative_to(Path(__file__).resolve().parents[4]):
        raise ValueError("Keep the activation file outside the repository in a private directory.")
    require_activation_schema(db)
    db.execute(text("SELECT pg_advisory_xact_lock(hashtext('skillpool-seed-hr-account'))"))
    account = AccountInput(full_name=HR_FIXTURE_NAME, email=HR_FIXTURE_EMAIL, role="hr")
    existing = existing_account(db, HR_FIXTURE_EMAIL)
    if existing is not None:
        if existing.role != account.role or existing.full_name != account.full_name:
            raise ValueError("The fixture email belongs to a different account.")
        db.rollback()
        return False
    result = provision(db, account)
    if result is None:
        raise ValueError("The fixture email was provisioned concurrently outside the seed.")

    created_file = False
    try:
        descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        created_file = True
        with os.fdopen(descriptor, "w", encoding="utf-8") as output:
            output.write(result["activation_token"] + "\n")
        db.commit()
    except (OSError, SQLAlchemyError):
        db.rollback()
        if created_file:
            path.unlink()
        raise
    return True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--expect-database", required=True)
    parser.add_argument("--activation-file", type=Path, required=True)
    args = parser.parse_args()
    try:
        with SessionLocal() as db:
            created = seed_hr_account(db, args.expect_database, args.activation_file)
    except ValueError as error:
        parser.exit(2, f"{error}\n")
    except (OSError, SQLAlchemyError):
        parser.exit(2, "HR seeding failed. Check the disposable database and private activation-file path.\n")
    except HTTPException as error:
        parser.exit(2, f"{error.detail}\n")
    print("HR test account created. Activation code written to the private file." if created
          else "HR test account already exists. Account and activation were left unchanged.")


if __name__ == "__main__":
    main()
