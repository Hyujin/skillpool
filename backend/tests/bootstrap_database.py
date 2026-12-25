"""Initialize the schema for a fresh PostgreSQL backend test service."""

import os
import argparse
from pathlib import Path

from sqlalchemy import inspect, text

from app.shared.models import Base
from tests.conftest import test_engine

MIGRATIONS = Path(__file__).resolve().parents[1] / "migrations"
ORM_BASELINE_MIGRATION = "001_project_version.sql"


def bootstrap(through=None):
    url = test_engine.url
    if (not os.environ.get("TEST_POSTGRES_PORT") or url.host != "127.0.0.1"
            or url.database != "teyvatcore_test" or url.port == 5432):
        raise RuntimeError("Set TEST_POSTGRES_PORT for a dedicated loopback teyvatcore_test service.")

    with test_engine.begin() as connection:
        if connection.scalar(text("SELECT current_database()")) != "teyvatcore_test":
            raise RuntimeError("Refusing to bootstrap a non-test database.")
        if inspect(connection).get_table_names(schema="public"):
            raise RuntimeError("Backend CI bootstrap requires an empty test database.")
        Base.metadata.create_all(connection)

    # The current Project model already creates the column and constraint from
    # migration 001. Replaying that one-time ALTER on the ORM baseline fails.
    print(f"{ORM_BASELINE_MIGRATION} included in the ORM baseline")
    with test_engine.connect().execution_options(isolation_level="AUTOCOMMIT") as connection:
        for migration in sorted(MIGRATIONS.glob("[0-9][0-9][0-9]_*.sql")):
            if through is not None and int(migration.name[:3])>through:
                continue
            if migration.name == ORM_BASELINE_MIGRATION:
                continue
            connection.exec_driver_sql(migration.read_text(encoding="utf-8"),
                                       execution_options={"no_parameters": True})
            print(f"Applied {migration.name}")


if __name__ == "__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--through",type=int,help="Explicit migration boundary for backward compatibility tests.")
    args=parser.parse_args()
    try:
        bootstrap(args.through)
    finally:
        test_engine.dispose()
