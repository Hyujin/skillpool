"""
Temporary compatibility layer for SQLAlchemy models.
Canonical implementation: app.shared.models
"""

# [START] MODELS-COMPAT-001
from app.shared.models import (
    Base,
    Employee,
    Skill,
    EmployeeSkill,
    EmployeeFile,
    Certification,
    Project,
    EmployeeProject,
)
# [END] MODELS-COMPAT-001