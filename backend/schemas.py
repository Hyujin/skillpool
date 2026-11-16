"""
Temporary compatibility layer for Pydantic schemas.
Canonical implementation: app.shared.schemas
"""

# [START] SCHEMAS-COMPAT-001
from app.shared.schemas import (
    EmployeeCreate,
    EmployeeResponse,
    EmployeeLogin,
    LoginResponse,
    EmployeeSkillCreate,
    EmployeeSkillResponse,
    EmployeeSkillUpdate,
    CertificationCreate,
    CertificationUpdate,
    CertificationResponse,
    ProjectCreate,
    ProjectUpdate,
    ProjectAssignmentResponse,
    ProjectResponse,
    EmployeeProjectCreate,
)
# [END] SCHEMAS-COMPAT-001