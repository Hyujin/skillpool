"""Preflight and one bounded cleanup batch for an explicitly configured deployment."""

import argparse
import json
import logging
import os

from fastapi import HTTPException
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.core.database import engine
from app.modules.manager.postgres_conversation_store import PostgresConversationStore

REQUIRED_PRIVILEGES = {
    "analyst_segments": ("SELECT", "INSERT", "UPDATE", "DELETE"),
    "analyst_turns": ("SELECT", "INSERT", "DELETE"),
    "analyst_operation_receipts": ("SELECT", "INSERT", "UPDATE", "DELETE"),
}


def preflight(db, *, cleanup_only=False):
    if not db.scalar(text("SELECT has_schema_privilege('public', 'USAGE')")):
        return ["public:USAGE"]
    requirements = {"analyst_segments": ("SELECT", "DELETE")} if cleanup_only else REQUIRED_PRIVILEGES
    missing = []
    for table, privileges in requirements.items():
        relation = db.scalar(text("SELECT to_regclass(:name)::oid"), {"name": f"public.{table}"})
        if relation is None:
            missing.append(f"{table}:missing")
            continue
        for privilege in privileges:
            if not db.scalar(text("SELECT has_table_privilege(CAST(:relation AS oid), :privilege)"),
                             {"relation": relation, "privilege": privilege}):
                missing.append(f"{table}:{privilege}")
    return missing


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("check", "cleanup"))
    parser.add_argument("--expect-database", required=True)
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    logger = logging.getLogger(__name__)

    def report(outcome, **fields):
        logger.log(logging.INFO if outcome == "ok" else logging.ERROR, "%s", json.dumps({
            "event": "conversation_store_job", "store": "postgres", "operation": args.operation,
            "outcome": outcome, **fields,
        }))

    if os.getenv("SKILLPOOL_CONVERSATION_STORE", "memory") != "postgres":
        report("refused", reason="postgres_mode_required")
        return 2
    try:
        with engine.connect() as db:
            if db.scalar(text("SELECT current_database()")) != args.expect_database:
                report("refused", reason="unexpected_database")
                return 2
            missing = preflight(db, cleanup_only=args.operation == "cleanup")
        if missing:
            report("refused", reason="missing_migration_or_privileges", missing=missing)
            return 2
        if args.operation == "cleanup":
            PostgresConversationStore(engine).cleanup_expired()
        report("ok")
        return 0
    except (SQLAlchemyError, HTTPException):
        report("failure", reason="storage_unavailable")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
