
"""
Module: schemas.py
Project: SkillPool
Description: Request and response validation schemas.
Revision History:
    2026-11-10 | Initial creation | Add employee registration schemas   | Eugene  Cortes
    2026-11-10 | Enhancement | Add employee skill validation schemas    | Eugene Cortes
"""


from datetime import date, datetime
from pydantic import BaseModel, EmailStr, Field, ConfigDict, StringConstraints, model_validator
from typing import Annotated, Self


# [START] SCHEMA-001: Employee registration request
class EmployeeCreate(BaseModel):
    """Validate incoming employee registration data."""

    email: EmailStr
    full_name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=150)]
    password: str = Field(min_length=12, max_length=128)
# [END] SCHEMA-001


# [START] SCHEMA-002: Employee response
class EmployeeResponse(BaseModel):
    """Return employee information without exposing password hashes."""

    model_config = ConfigDict(from_attributes=True)
    reporting_corrections_available: bool | None = Field(default=None, exclude_if=lambda value: value is None)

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
    years_experience: float = Field(ge=0, le=60)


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
        le=60,
    )
# [END] SCHEMA-007


# [START] SCHEMA-008: Employee certification creation request
class CertificationCreate(BaseModel):
    """Validate a certification added to an employee profile."""

    title: str = Field(min_length=1, max_length=200)
    issuing_organization: str = Field(min_length=1, max_length=150)
    issue_date: date
    expiration_date: date | None = None
    credential_id: str | None = Field(default=None, max_length=255)
    credential_url: str | None = Field(default=None, max_length=500)

    @model_validator(mode="after")
    def validate_dates(self):
        if (
            self.expiration_date is not None
            and self.expiration_date < self.issue_date
        ):
            raise ValueError(
                "Expiration date cannot be earlier than issue date."
            )
        return self
# [END] SCHEMA-008


# [START] SCHEMA-009: Employee certification update request
class CertificationUpdate(BaseModel):
    """Validate updates to an existing certification."""

    title: str | None = Field(default=None, min_length=1, max_length=200)
    issuing_organization: str | None = Field(
        default=None, min_length=1, max_length=150
    )
    issue_date: date | None = None
    expiration_date: date | None = None
    credential_id: str | None = Field(default=None, max_length=255)
    credential_url: str | None = Field(default=None, max_length=500)
# [END] SCHEMA-009


# [START] SCHEMA-010: Employee certification response
class CertificationResponse(BaseModel):
    """Return certification information for an employee."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    employee_id: int
    title: str
    issuing_organization: str
    issue_date: date
    expiration_date: date | None
    credential_id: str | None
    credential_url: str | None
    created_at: datetime
# [END] SCHEMA-010

# [START] SCHEMA-011: Employee project creation request
class ProjectCreate(BaseModel):
    """Validate a project added by an employee."""
    name: str = Field(min_length=1, max_length=200)
    client_name: str | None = Field(default=None, max_length=150)
    description: str | None = Field(default=None, max_length=2000)
    start_date: date
    end_date: date | None = None
    role: str = Field(min_length=1, max_length=150)
    responsibilities: str | None = Field(default=None, max_length=2000)

    @model_validator(mode="after")
    def validate_dates(self):
        if self.end_date is not None and self.end_date < self.start_date:
            raise ValueError("End date cannot be earlier than start date.")
        return self
# [END] SCHEMA-011


# [START] SCHEMA-012: Employee project update request
class ProjectUpdate(BaseModel):
    """Validate changes to an employee-created project."""
    name: str | None = Field(default=None, min_length=1, max_length=200)
    client_name: str | None = Field(default=None, max_length=150)
    description: str | None = Field(default=None, max_length=2000)
    start_date: date | None = None
    end_date: date | None = None
    role: str | None = Field(default=None, min_length=1, max_length=150)
    responsibilities: str | None = Field(default=None, max_length=2000)
# [END] SCHEMA-012


# [START] SCHEMA-013: Project assignment response
class ProjectAssignmentResponse(BaseModel):
    """Return an employee's assignment to a project."""
    model_config = ConfigDict(from_attributes=True)

    id: int
    employee_id: int
    project_id: int
    role: str
    responsibilities: str | None
    assigned_at: datetime
# [END] SCHEMA-013


# [START] SCHEMA-014: Employee project response
class ProjectResponse(BaseModel):
    """Return project details and the employee's assignment."""
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    client_name: str | None
    description: str | None
    source: str
    created_by: int
    start_date: date
    end_date: date | None
    created_at: datetime
    assignment: ProjectAssignmentResponse
# [END] SCHEMA-014

# [START] SCHEMA-015: Validate employee-created project
class EmployeeProjectCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    client_name: str | None = Field(default=None, max_length=150)
    description: str | None = Field(default=None, max_length=2000)
    start_date: date
    end_date: date | None = None
    role: str = Field(min_length=1, max_length=150)
    responsibilities: str | None = Field(default=None, max_length=2000)

    @model_validator(mode="after")
    def validate_dates(self) -> Self:
        if self.end_date is not None and self.end_date < self.start_date:
            raise ValueError("End date cannot be earlier than start date.")
        return self
# [END] SCHEMA-015
