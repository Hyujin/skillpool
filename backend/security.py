
"""
Module: security.py
Project: TeyvatCore
Description: JWT access token creation and verification.
Revision History:
    2026-11-10 | Initial creation | Implement JWT utilities | Eugene  Cortes
"""

import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

import jwt
from dotenv import load_dotenv
from jwt.exceptions import InvalidTokenError

# [START] SEC-001: Load JWT configuration
PROJECT_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(PROJECT_ROOT / ".env")

SECRET_KEY = os.environ["JWT_SECRET_KEY"]
ALGORITHM = os.environ["JWT_ALGORITHM"]
ACCESS_TOKEN_EXPIRE_MINUTES = int(os.environ["ACCESS_TOKEN_EXPIRE_MINUTES"])
# [END] SEC-001


# [START] SEC-002: Generate access token
def create_access_token(employee_id: int) -> str:
    """Generate a signed, time-limited employee access token."""

    expires_at = datetime.now(timezone.utc) + timedelta(
        minutes=ACCESS_TOKEN_EXPIRE_MINUTES
    )

    payload = {
        "sub": str(employee_id),
        "exp": expires_at,
        "type": "access",
    }

    return jwt.encode(payload, SECRET_KEY, algorithm=ALGORITHM)
# [END] SEC-002


# [START] SEC-003: Decode and validate access token
def decode_access_token(token: str) -> int:
    """Validate JWT signature, expiration, and employee identifier."""

    try:
        payload = jwt.decode(
            token,
            SECRET_KEY,
            algorithms=[ALGORITHM],
            options={"require": ["sub", "exp", "type"]},
        )

        if payload.get("type") != "access":
            raise ValueError("Invalid token type")

        employee_id = int(payload["sub"])

        if employee_id <= 0:
            raise ValueError("Invalid employee identifier")

        return employee_id

    except (InvalidTokenError, ValueError, TypeError) as exc:
        raise ValueError("Invalid or expired access token") from exc
# [END] SEC-003