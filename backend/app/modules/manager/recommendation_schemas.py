from datetime import datetime
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, PrivateAttr, model_validator


class RefinementSkill(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    skill_id: int = Field(gt=0, le=2147483647)
    proficiency: Literal["Beginner", "Intermediate", "Advanced", "Expert"]
    minimum_years: float | None = Field(default=None, ge=0, le=60)


class Refinement(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    required_skills: list[RefinementSkill] = Field(default_factory=list, max_length=10)
    preferred_skills: list[RefinementSkill] = Field(default_factory=list, max_length=10)
    preferred_seniority: Literal["Junior", "Mid-level", "Senior", "Lead"] | None = None
    fewer_conflicts: bool = False

    @model_validator(mode="after")
    def check_unique_skills(self):
        for skills in (self.required_skills, self.preferred_skills):
            if len(skills) != len({skill.skill_id for skill in skills}):
                raise ValueError("Each skill may appear only once per refinement group")
        return self


class RequiredCertification(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    title: str = Field(min_length=1, max_length=200)
    issuer: str = Field(min_length=1, max_length=150)


class RecommendationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_version: int = Field(strict=True, gt=0, le=2147483647)
    staffing_index: int = Field(strict=True, ge=0, le=49)
    required_allocation: int = Field(default=100, strict=True, ge=1, le=100)
    limit: int = Field(default=10, strict=True, ge=1, le=50)
    required_certifications: list[RequiredCertification] = Field(default_factory=list, max_length=10)
    refinement: Refinement | None = Field(default=None, exclude_if=lambda value: value is None)


class SkillEvidence(BaseModel):
    skill_id: int
    name: str
    priority: str
    required_proficiency: str
    actual_proficiency: str | None
    years_experience: float | None
    minimum_years: float | None
    meets_requirement: bool


class Capacity(BaseModel):
    minimum_percent: float
    average_percent: float
    working_days: int
    approved_leave_days: int
    pending_leave_days: int
    critical_conflict_days: int


class Candidate(BaseModel):
    refinement_evidence: list[str] = Field(default_factory=list)
    employee_id: int
    display_name: str
    job_title: str | None
    seniority: str | None
    office: str | None
    score: float
    score_components: dict[str, float]
    matched_skills: list[SkillEvidence]
    missing_requirements: list[str]
    availability: Capacity
    scheduling_warnings: list[str]
    data_quality_flags: list[str]


class EligibilityDiagnostics(BaseModel):
    mandatory_skill_count: int
    mandatory_skill_gaps: list[tuple[str, int]]
    mandatory_skill_gap_ids: list[int] = Field(default_factory=list, exclude=True)
    skills_met_but_blocked: int
    blockers: dict[str, int]
    blockers_when_skills_met: dict[str, int]
    skills_only: int
    capacity_only: int
    lower_allocation_candidates: int


class RecommendationResponse(BaseModel):
    # Internal only. Retain the already-evaluated rows without validating every
    # omitted candidate unless a manager actually asks about one.
    _omitted: dict[int, dict] = PrivateAttr(default_factory=dict)
    project_id: int
    project_version: int
    generated_at: datetime
    algorithm_version: str
    eligibility_blockers: dict[str, int] = Field(default_factory=dict)
    eligibility_diagnostics: EligibilityDiagnostics | None = None
    workforce_fingerprint: str
    criteria_fingerprint: str
    staffing_role: str
    required_allocation: int
    effective_weights: dict[str, float]
    eligible_count: int
    near_match_count: int
    evaluated_count: int
    candidates: list[Candidate]
    near_matches: list[Candidate]
    warnings: list[str]
