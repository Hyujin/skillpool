
"""
Module: database.py
Project: SkillPool
Description: PostgreSQL database connection configuration.
Revision History:
    2026-11-10 | Initial creation | Configure SQLAlchemy connection | Eugene  Cortes
"""

import os
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL
from sqlalchemy.orm import sessionmaker

# [START] DB-001: Load database configuration
PROJECT_ROOT = Path(__file__).resolve().parents[3]
load_dotenv(PROJECT_ROOT / ".env")

DATABASE_URL = URL.create(
    drivername="postgresql+psycopg",
    username=os.getenv("SKILLPOOL_POSTGRES_USER", "portal_user"),
    password=os.environ["POSTGRES_PASSWORD"],
    host=os.getenv("SKILLPOOL_POSTGRES_HOST", "127.0.0.1"),
    port=int(os.getenv("SKILLPOOL_POSTGRES_PORT", "5433")),
    database=os.getenv("SKILLPOOL_POSTGRES_DATABASE", "teyvatcore"),
)
# [END] DB-001

# [START] DB-002: Initialize database engine
engine = create_engine(DATABASE_URL, pool_pre_ping=True, hide_parameters=True)

SessionLocal = sessionmaker(
    bind=engine,
    autoflush=False,
    expire_on_commit=False,
)
# [END] DB-002

# [START] DB-003: Verify database connectivity
def test_connection():
    """Verify PostgreSQL connectivity and current database user."""
    with engine.connect() as connection:
        result = connection.execute(
            text("SELECT current_database(), current_user")
        )
        return result.one()


if __name__ == "__main__":
    database, user = test_connection()
    print(f"Connected to database: {database}")
    print(f"Authenticated as: {user}")
# [END] DB-003
