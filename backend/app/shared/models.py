
"""
Module: models.py
Project: SkillPool
Description: SQLAlchemy database models.
Revision History:
    2026-11-10 | Initial creation | Define employee model | Eugene  Cortes
"""

from datetime import date, datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    JSON,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


# [START] MODEL-001: Define database model base
class Base(DeclarativeBase):
    """Base class for SQLAlchemy models."""
    pass
# [END] MODEL-001


# [START] MODEL-002: Define employee table
class Employee(Base):
    """Represent an employee authorized to access SkillPool."""

    __tablename__ = "employees"

    id: Mapped[int] = mapped_column(
        Integer, primary_key=True
    )

    email: Mapped[str] = mapped_column(
        String(255), unique=True, nullable=False, index=True
    )

    full_name: Mapped[str] = mapped_column(
        String(150), nullable=False
    )

    hashed_password: Mapped[str] = mapped_column(
        String(255), nullable=False
    )

    role: Mapped[str] = mapped_column(
        String(30), nullable=False, default="employee"
    )

    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False
    )
# [END] MODEL-002

# [START] MODEL-003: Define skills catalog
class Skill(Base):
    """
    Represent a standardized technical skill.

    Examples:
        Java, Python, React, PostgreSQL, Docker.
    """

    __tablename__ = "skills"

    id: Mapped[int] = mapped_column(
        Integer, primary_key=True
    )

    name: Mapped[str] = mapped_column(
        String(100),
        unique=True,
        nullable=False,
        index=True
    )

    category: Mapped[str] = mapped_column(
        String(100),
        nullable=False
    )

# [END] MODEL-003

# [START] MODEL-004: Define employee skills
class EmployeeSkill(Base):
    """
    Associate an employee with a technical skill.

    Store the employee's proficiency and
    years of practical experience.
    """

    __tablename__ = "employee_skills"

    __table_args__ = (
        UniqueConstraint(
            "employee_id",
            "skill_id",
            name="uq_employee_skill"
        ),
        CheckConstraint(
            "proficiency IN "
            "('Beginner', 'Intermediate', 'Advanced', 'Expert')",
            name="ck_employee_skill_proficiency"
        ),
        CheckConstraint(
            "years_experience >= 0",
            name="ck_employee_skill_experience"
        ),
    )

    id: Mapped[int] = mapped_column(
        Integer, primary_key=True
    )

    employee_id: Mapped[int] = mapped_column(
        ForeignKey("employees.id"),
        nullable=False,
        index=True
    )

    skill_id: Mapped[int] = mapped_column(
        ForeignKey("skills.id"),
        nullable=False,
        index=True
    )

    proficiency: Mapped[str] = mapped_column(
        String(30),
        nullable=False
    )

    years_experience: Mapped[float] = mapped_column(
        Numeric(4, 1, asdecimal=False),
        nullable=False,
        default=0
    )

    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False
    )

# [END] MODEL-004

# [START] MODEL-005: Define employee files
class EmployeeFile(Base):
    """
    Store metadata for a file uploaded to an employee profile.

    The file itself lives in storage (disk or object storage);
    this row holds the pointer and details.
    """

    __tablename__ = "employee_files"

    __table_args__ = (
        CheckConstraint(
            "kind IN ('avatar', 'resume', 'certificate', 'other')",
            name="ck_employee_file_kind"
        ),
        CheckConstraint(
            "size_bytes > 0",
            name="ck_employee_file_size"
        ),
        # Only one avatar per employee; other kinds can have many.
        Index(
            "uq_employee_avatar",
            "employee_id",
            unique=True,
            postgresql_where=text("kind = 'avatar'")
        ),
    )

    id: Mapped[int] = mapped_column(
        Integer, primary_key=True
    )

    employee_id: Mapped[int] = mapped_column(
        ForeignKey("employees.id", ondelete="CASCADE"),
        nullable=False,
        index=True
    )

    kind: Mapped[str] = mapped_column(
        String(30), nullable=False
    )

    original_filename: Mapped[str] = mapped_column(
        String(255), nullable=False
    )

    storage_key: Mapped[str] = mapped_column(
        String(255), unique=True, nullable=False
    )

    content_type: Mapped[str] = mapped_column(
        String(100), nullable=False
    )

    size_bytes: Mapped[int] = mapped_column(
        BigInteger, nullable=False
    )

    uploaded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False
    )
# [END] MODEL-005

# [START] MODEL-006: Define employee certifications
class Certification(Base):
    """
    Store professional certifications earned by an employee.
    """

    __tablename__ = "certifications"

    id: Mapped[int] = mapped_column(
        Integer, primary_key=True
    )

    employee_id: Mapped[int] = mapped_column(
        ForeignKey("employees.id", ondelete="CASCADE"),
        nullable=False,
        index=True
    )

    title: Mapped[str] = mapped_column(
        String(200), nullable=False
    )

    issuing_organization: Mapped[str] = mapped_column(
        String(150), nullable=False
    )

    issue_date: Mapped[date] = mapped_column(
        Date, nullable=False
    )

    expiration_date: Mapped[date | None] = mapped_column(
        Date, nullable=True
    )

    credential_id: Mapped[str | None] = mapped_column(
        String(255), nullable=True
    )

    credential_url: Mapped[str | None] = mapped_column(
        String(500), nullable=True
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False
    )
# [END] 

# [START] MODEL-007: Define projects
class Project(Base):
    """
    Store projects created by employees or managers.
    Employee assignments are stored separately.
    """
    __tablename__ = "projects"

    manager_id: Mapped[int | None] = mapped_column(ForeignKey("employees.id"))
    office_location_id: Mapped[int | None] = mapped_column(ForeignKey("office_locations.id"))
    work_arrangement: Mapped[str | None] = mapped_column(String(20))
    status: Mapped[str] = mapped_column(String(30), nullable=False, server_default=text("'INCOMING'"))

    __table_args__ = (
        CheckConstraint(
            "source IN ('employee', 'manager')",
            name="ck_project_source"
        ),
        CheckConstraint("version >= 1", name="ck_project_version_positive"),
    )

    id: Mapped[int] = mapped_column(
        Integer, primary_key=True
    )

    version: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1, server_default=text("1")
    )

    name: Mapped[str] = mapped_column(
        String(200), nullable=False
    )

    client_name: Mapped[str | None] = mapped_column(
        String(150), nullable=True
    )

    description: Mapped[str | None] = mapped_column(
        String(2000), nullable=True
    )

    source: Mapped[str] = mapped_column(
        String(30), nullable=False
    )

    created_by: Mapped[int] = mapped_column(
        ForeignKey("employees.id"),
        nullable=False,
        index=True
    )

    start_date: Mapped[date] = mapped_column(
        Date, nullable=False
    )

    end_date: Mapped[date | None] = mapped_column(
        Date, nullable=True
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False
    )

# [END] MODEL-007

# [START] MODEL-008: Define employee project assignments
class EmployeeProject(Base):
    """
    Associate employees with projects.

    Store each employee's individual role and responsibilities.
    A project may have multiple employee assignments.
    """
    __tablename__ = "employee_projects"

    __table_args__ = (
        UniqueConstraint(
            "employee_id",
            "project_id",
            name="uq_employee_project"
        ),
    )

    id: Mapped[int] = mapped_column(
        Integer, primary_key=True
    )

    employee_id: Mapped[int] = mapped_column(
        ForeignKey("employees.id", ondelete="CASCADE"),
        nullable=False,
        index=True
    )

    project_id: Mapped[int] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"),
        nullable=False,
        index=True
    )

    role: Mapped[str] = mapped_column(
        String(150),
        nullable=False
    )

    responsibilities: Mapped[str | None] = mapped_column(
        String(2000),
        nullable=True
    )

    assigned_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False
    )

    start_date: Mapped[date | None] = mapped_column(Date, deferred=True)
    end_date: Mapped[date | None] = mapped_column(Date, deferred=True)
    allocation_percent: Mapped[float | None] = mapped_column(Numeric(5, 2, asdecimal=False), deferred=True)
    assignment_status: Mapped[str] = mapped_column(String(25), server_default=text("'UNKNOWN'"), deferred=True)
    # Migration 008 owns the foreign key and unique index on the SQL-managed invitation table.
    source_invitation_id: Mapped[int | None] = mapped_column(BigInteger, deferred=True)

# [END] MODEL-008


class ManagerProjectBrief(Base):
    """Manager planning details kept separate from employee project history."""

    __tablename__ = "manager_project_briefs"

    project_id: Mapped[int] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), primary_key=True
    )
    details: Mapped[dict] = mapped_column(JSON, nullable=False)


class OfficeLocation(Base):
    __tablename__ = "office_locations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    code: Mapped[str] = mapped_column(String(20), unique=True)
    name: Mapped[str] = mapped_column(String(100))
    city: Mapped[str] = mapped_column(String(100))
    address_line: Mapped[str | None] = mapped_column(String(255))
    is_active: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))


class ProjectSkillRequirement(Base):
    __tablename__ = "project_skill_requirements"
    __table_args__ = (
        UniqueConstraint("project_id", "skill_id"),
        CheckConstraint("priority IN ('MANDATORY', 'REQUIRED', 'PREFERRED')"),
        CheckConstraint("min_years_experience >= 0"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"))
    skill_id: Mapped[int] = mapped_column(ForeignKey("skills.id"))
    priority: Mapped[str] = mapped_column(String(20), server_default=text("'REQUIRED'"))
    min_proficiency: Mapped[str | None] = mapped_column(String(30))
    min_years_experience: Mapped[float | None] = mapped_column(Numeric(5, 1))


class ProjectStaffingRequirement(Base):
    __tablename__ = "project_staffing_requirements"
    __table_args__ = (CheckConstraint("headcount > 0"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"))
    role_name: Mapped[str] = mapped_column(String(150))
    seniority: Mapped[str | None] = mapped_column(String(30))
    headcount: Mapped[int] = mapped_column(Integer)
    notes: Mapped[str | None] = mapped_column(Text)


class ProjectCriticalPeriod(Base):
    __tablename__ = "project_critical_periods"
    __table_args__ = (
        CheckConstraint("end_date >= start_date"),
        CheckConstraint("importance IN ('NORMAL', 'IMPORTANT', 'CRITICAL')"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"))
    label: Mapped[str] = mapped_column(String(150))
    start_date: Mapped[date] = mapped_column(Date)
    end_date: Mapped[date] = mapped_column(Date)
    importance: Mapped[str] = mapped_column(String(20), server_default=text("'NORMAL'"))
