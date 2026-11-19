"""The model selects evidence, never supplies unchecked factual prose."""
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field
from app.modules.manager.recommendation_schemas import RecommendationRequest


class AnalysisRequest(RecommendationRequest):
    workforce_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    criteria_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Assessment(StrictModel):
    code: Literal["coverage_available", "coverage_shortfall", "no_eligible"]
    evidence_refs: list[str] = Field(min_length=1, max_length=3)


class CandidateSelection(StrictModel):
    candidate_id: str = Field(pattern=r"^C\d{2}$")
    strengths: list[str] = Field(max_length=4)
    cautions: list[str] = Field(max_length=4)


class QuestionSelection(StrictModel):
    code: Literal["confirm_availability", "confirm_role_skills", "review_gaps"]
    evidence_refs: list[str] = Field(min_length=1, max_length=3)


class ModelAnalysis(StrictModel):
    overall_assessment: Assessment
    candidate_insights: list[CandidateSelection] = Field(max_length=10)
    staffing_gaps: list[str] = Field(max_length=4)
    clarification_questions: list[QuestionSelection] = Field(max_length=3)


class EvidencePoint(StrictModel):
    text: str
    evidence_refs: list[str]


class CandidateInsight(StrictModel):
    candidate_id: str
    employee_id: int
    strengths: list[EvidencePoint]
    cautions: list[EvidencePoint]


class ValidatedAnalysis(StrictModel):
    overall_assessment: EvidencePoint
    candidate_insights: list[CandidateInsight]
    staffing_gaps: list[EvidencePoint]
    clarification_questions: list[EvidencePoint]


class AnalysisResponse(StrictModel):
    project_id: int
    project_version: int
    workforce_fingerprint: str
    criteria_fingerprint: str
    status: Literal["available", "unavailable"]
    model: str = "gemma3:4b"
    latency_ms: int
    message: str | None = None
    analysis: ValidatedAnalysis | None = None
