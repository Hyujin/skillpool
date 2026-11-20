"""Constrained presentation choices over server-authored staffing evidence."""

from dataclasses import dataclass, replace
import json
import logging
import os
from time import monotonic

from pydantic import BaseModel, ConfigDict, Field

from app.modules.ai import service
from app.modules.ai.contracts import InferenceError, Message
from app.modules.manager.conversation_context import ContextualAnswer
from app.modules.manager.retrieval import CandidateRoleEvidence, EligibilityBlockers, RetrievalTool, blocker_highlight

logger = logging.getLogger(__name__)


class PresentationChoice(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    option: str = Field(min_length=1, max_length=24)


@dataclass(frozen=True)
class Presentation:
    # Each option renders all essential facts. The model can choose emphasis only.
    summary: str
    focus: str


@dataclass(frozen=True)
class EvidencePackage:
    topic: str
    follow_up: bool
    options: dict[str, Presentation]


def enabled() -> bool:
    return os.getenv("STAFFING_GROUNDED_GENERATION", "").casefold() in {"1", "true", "yes"}


def evidence_for(tool: RetrievalTool, answer: ContextualAnswer, result, *, follow_up: bool):
    """Keep names, evidence values, user prose and response text on the server."""
    if answer.status != "answered":
        return None
    if isinstance(tool, CandidateRoleEvidence) and tool.section == "requirements":
        candidate = next((row for row in result.candidates + result.near_matches
                          if row.employee_id == answer.employee_id), None)
        if candidate is None:
            return None
        matched = [skill.name for skill in candidate.matched_skills if skill.meets_requirement]
        required = [skill.name for skill in candidate.matched_skills
                    if not skill.meets_requirement and skill.priority == "mandatory"]
        preferred = [skill.name for skill in candidate.matched_skills
                     if not skill.meets_requirement and skill.priority != "mandatory"]
        if not matched or not required:
            return None
        summary = (f"The main skill question for {candidate.display_name} is whether they can meet the role's "
                   f"requirements for {', '.join(required)}. They already meet the targets for {', '.join(matched)}.")
        if preferred:
            summary += f" They also fall short of the preferred targets for {', '.join(preferred)}."
        if answer.details:
            summary += " The details list other requirements to review."
        return EvidencePackage("candidate_role_requirements", follow_up, {
            "matches_first": Presentation(answer.summary, "Start with verified skill matches."),
            "gaps_first": Presentation(summary, "Start with mandatory gaps that affect readiness."),
        })
    if isinstance(tool, EligibilityBlockers):
        diagnostics = result.eligibility_diagnostics
        if tool.cohort == "mandatory_skills_met":
            if diagnostics is None or not diagnostics.mandatory_skill_count or not diagnostics.skills_met_but_blocked:
                return None
            blockers = diagnostics.blockers_when_skills_met
        else:
            blockers = diagnostics.blockers if diagnostics else result.eligibility_blockers
        if len(blockers) < 2:
            return None
        # Preserve the verified ranked/tied blocker wording used by the dispatcher.
        highlight = blocker_highlight(blockers)
        if not answer.summary.endswith(highlight):
            return None
        lead = highlight.strip()
        cohort = ("already met the mandatory skill requirements" if tool.cohort == "mandatory_skills_met"
                  else "were evaluated for this staffing search")
        summary = (f"Among employees who {cohort}, {lead[0].lower()}{lead[1:]} "
                   f"{answer.summary[:-len(highlight)]} An employee can appear in more than one blocker category.")
        return EvidencePackage(answer.topic, follow_up, {
            "outcome_first": Presentation(answer.summary, "Start with how many employees qualified or missed a requirement."),
            "blockers_first": Presentation(summary, "Start with the largest recorded blocker or tie and explain overlap."),
        })
    return None


def generate(answer: ContextualAnswer, package: EvidencePackage) -> ContextualAnswer:
    """Validate a presentation key and render the complete verified wording in Python."""
    messages: list[Message] = [
        {"role": "system", "content": (
            "Choose how a staffing analyst should lead a brief answer. When follow_up is true, choose "
            "the option that starts with mandatory gaps or the largest blocker. When follow_up is false, "
            "choose the option that starts with the overall result or verified matches. "
            "Return only one supplied option key. Do not write any explanation or staffing facts."
        )},
        {"role": "user", "content": json.dumps({
            "topic": package.topic, "follow_up": package.follow_up,
            "options": {key: option.focus for key, option in package.options.items()},
        })},
    ]
    schema = PresentationChoice.model_json_schema()
    schema["properties"]["option"]["enum"] = list(package.options)
    started = monotonic()
    try:
        output = service.ai.complete(messages, PresentationChoice, schema=schema)
    except InferenceError as error:
        logger.debug("staffing generation fallback=%s elapsed_ms=%.1f", error.code, (monotonic() - started) * 1000)
        return answer
    option = package.options.get(output.option) if isinstance(output, PresentationChoice) else None
    logger.debug("staffing generation valid=%s elapsed_ms=%.1f", option is not None, (monotonic() - started) * 1000)
    return replace(answer, summary=option.summary) if option is not None else answer
