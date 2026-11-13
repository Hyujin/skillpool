"""
Module: database.py
Project: TeyvatCore
Description: Temporary compatibility layer for legacy imports.
"""

# [START] DB-COMPAT-001: Re-export database objects

from app.core.database import (
    DATABASE_URL,
    SessionLocal,
    engine,
    test_connection,
)

# [END] DB-COMPAT-001