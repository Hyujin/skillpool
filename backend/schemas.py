
"""
Module: schemas.py
Project: TeyvatCore
Description: Request and response validation schemas.
Revision History:
    2026-11-10 | Initial creation | Add employee registration schemas   | Eugene  Cortes
    2026-11-10 | Enhancement | Add employee skill validation schemas    | Eugene Cortes
"""

from pydantic import BaseModel, EmailStr, Field, ConfigDict


# [START] SCHEMA-001: Employee registration request
class EmployeeCreate(BaseModel):
    """Validate incoming employee registration data."""

    email: EmailStr
    full_name: str = Field(min_length=1, max_length=150)
    password: str = Field(min_length=12, max_length=128)
# [END] SCHEMA-001


# [START] SCHEMA-002: Employee response
class EmployeeResponse(BaseModel):
    """Return employee information without exposing password hashes."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    email: EmailStr
    full_name: str
    role: str
    is_active: bool
# [END] SCHEMA-002


# [START] SCHEMA-003: Employee login request
class EmployeeLogin(BaseModel):
    """Validate employee login credentials."""

    email: EmailStr
    password: str
# [END] SCHEMA-003


# [START] SCHEMA-004: Login response
class LoginResponse(BaseModel):
    """Return employee details and a signed access token."""

    message: str
    employee: EmployeeResponse
    access_token: str
    token_type: str = "bearer"
# [END] SCHEMA-004

# [START] SCHEMA-005: Employee skill creation request
from typing import Literal


class EmployeeSkillCreate(BaseModel):
    """Validate a skill being added to an employee profile."""

    skill_id: int = Field(gt=0)
    proficiency: Literal[
        "Beginner",
        "Intermediate",
        "Advanced",
        "Expert",
    ]
    years_experience: float = Field(ge=0, le=999.9)


# [END] SCHEMA-005


# [START] SCHEMA-006: Employee skill response
class EmployeeSkillResponse(BaseModel):
    """Return an employee skill with catalog information."""

    id: int
    skill_id: int
    name: str
    category: str
    proficiency: str
    years_experience: float


# [END] SCHEMA-006

# [START] SCHEMA-007: Employee skill update request
class EmployeeSkillUpdate(BaseModel):
    """Validate updates to an existing employee skill."""

    proficiency: Literal[
        "Beginner",
        "Intermediate",
        "Advanced",
        "Expert",
    ] | None = None

    years_experience: float | None = Field(
        default=None,
        ge=0,
        le=999.9,
    )


# [END] SCHEMA-007
