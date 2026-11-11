
"""
Module: init_db.py
Project: TeyvatCore
Description: Initialize PostgreSQL database tables.
Revision History:
    2026-11-10 | Initial creation | Add database initialization | Eugene  Cortes
"""

from database import engine
from models import Base, Employee, Skill, EmployeeSkill, EmployeeFile, Certification


# [START] DB-004: Initialize database schema
def initialize_database():
    """Create database tables defined in SQLAlchemy models."""

    Base.metadata.create_all(bind=engine)

    print("Database tables initialized successfully.")


if __name__ == "__main__":
    initialize_database()
# [END] DB-004
