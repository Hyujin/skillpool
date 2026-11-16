"""
Module: init_db.py
Project: TeyvatCore
Description: Development-only PostgreSQL table initialization.
"""

from app.core.database import engine
from app.shared.models import Base


# [START] DB-004: Initialize database schema
def initialize_database():
    """Create missing database tables during development."""

    Base.metadata.create_all(bind=engine)

    print("Database tables initialized successfully.")


if __name__ == "__main__":
    initialize_database()
# [END] DB-004