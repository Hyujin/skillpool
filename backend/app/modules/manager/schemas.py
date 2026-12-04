"""Request and response contracts for Manager project planning and staffing."""

from datetime import date
from decimal import Decimal
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator


class InputModel(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")


class SkillRequirement(InputModel):
    skill_id: int = Field(gt=0, le=2147483647)
    priority: Literal["mandatory", "secondary"] = "mandatory"
    proficiency: Literal["Beginner", "Intermediate", "Advanced", "Expert"] = "Intermediate"


class RoleSkillRequirement(SkillRequirement):
    minimum_years: float | None = Field(default=None, ge=0, le=60)


class PlanningBudget(InputModel):
    amount: Decimal = Field(ge=0, max_digits=12, decimal_places=2)
    unit: Literal["monthly", "total"] = "total"
    currency: Literal["PHP"] = "PHP"


class PlanningGrades(InputModel):
    minimum: int | None = Field(default=None, strict=True, ge=8, le=15)
    maximum: int | None = Field(default=None, strict=True, ge=8, le=15)
    preferred: int | None = Field(default=None, strict=True, ge=8, le=15)

    @model_validator(mode="after")
    def validate_range(self) -> Self:
        lower, upper = self.minimum or 8, self.maximum or 15
        if lower > upper:
            raise ValueError("Minimum salary grade must be at or below the maximum")
        if self.preferred is not None and not lower <= self.preferred <= upper:
            raise ValueError("Preferred salary grade must be within the selected range")
        return self


class StaffingRequirement(InputModel):
    role: str = Field(min_length=1, max_length=150)
    seniority: Literal["Junior", "Mid-level", "Senior", "Lead", "Any"] = "Any"
    headcount: int = Field(ge=1, le=1000)
    skills: list[RoleSkillRequirement] | None = Field(default=None, max_length=100, exclude_if=lambda skills: skills is None)
    salary_grades: PlanningGrades | None = Field(default=None, exclude_if=lambda value: value is None)
    budget: PlanningBudget | None = Field(default=None, exclude_if=lambda value: value is None)

    @model_validator(mode="after")
    def validate_skills(self) -> Self:
        if self.skills is not None and len({skill.skill_id for skill in self.skills}) != len(self.skills):
            raise ValueError("Each skill may appear only once per staffing role")
        return self


class CriticalPeriod(InputModel):
    name: str = Field(min_length=1, max_length=150)
    start_date: date
    end_date: date
    importance: Literal["important", "critical"] = "important"


class ManagerProjectInput(InputModel):
    name: str = Field(min_length=1, max_length=200)
    client_name: str | None = Field(default=None, max_length=150)
    description: str | None = Field(default=None, max_length=2000)
    start_date: date
    end_date: date
    status: Literal["Draft", "Planning", "Active", "Completed", "Cancelled"] = "Draft"
    work_arrangement: Literal["Remote", "Hybrid", "Onsite"] = "Remote"
    location: str | None = Field(default=None, max_length=200)
    skills: list[SkillRequirement] = Field(default_factory=list, max_length=100)
    staffing: list[StaffingRequirement] = Field(default_factory=list, max_length=50)
    critical_periods: list[CriticalPeriod] = Field(default_factory=list, max_length=50)
    budget: PlanningBudget | None = Field(default=None, exclude_if=lambda value: value is None)

    @model_validator(mode="after")
    def validate_brief(self) -> Self:
        if self.end_date < self.start_date:
            raise ValueError("End date cannot be earlier than start date")
        if self.work_arrangement in {"Hybrid", "Onsite"} and not self.location:
            raise ValueError("Location is required for hybrid or onsite projects")
        if len({item.skill_id for item in self.skills}) != len(self.skills):
            raise ValueError("Each skill may appear only once")
        for period in self.critical_periods:
            if not self.start_date <= period.start_date <= period.end_date <= self.end_date:
                raise ValueError("Critical periods must fall within the project dates")
        return self


class ManagerProjectUpdate(ManagerProjectInput):
    version: int = Field(strict=True, gt=0, le=2147483647)


class ManagerProjectResponse(ManagerProjectInput):
    id: int
    created_by: int
    version: int
