"""Allowlisted projections over an authorized recommendation snapshot."""
import re
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.modules.manager.conversation_context import (
    AnalyticalContext, ContextualAnswer, READINESS_PERSON, candidate_answer, candidate_references, capacity_answer,
    clarify_candidate, clarify_claim,
)
from app.modules.manager.recommendation_schemas import RecommendationRequest, RecommendationResponse


class ToolRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class RoleRequirements(ToolRequest):
    tool: Literal["role_requirements"]


class EligibilityBlockers(ToolRequest):
    tool: Literal["eligibility_blockers"]
    cohort: Literal["evaluated_pool", "mandatory_skills_met"]


class CandidateRoleEvidence(ToolRequest):
    tool: Literal["candidate_role_evidence"]
    subject: Literal["selected_candidate", "prior_candidate"]
    section: Literal["requirements", "capacity"]


RetrievalTool = Annotated[
    RoleRequirements | EligibilityBlockers | CandidateRoleEvidence, Field(discriminator="tool"),
]

TOOL_CUES = {
    "role_requirements": re.compile(
        r"\b(?:entry bar|qualification checklist|role expectations|(?:saved |staffing )?role requirements)\b", re.I,
    ),
    "eligibility_blockers": re.compile(r"\b(?:disqualifiers?|eligibility blockers?)\b", re.I),
    "candidate_role_evidence": re.compile(r"\breadiness (?:brief|check)\b", re.I),
}
POPULATION = r"(?:employees|people|candidates|staff|team members)"
RESTRICTED_POPULATION = re.compile(
    rf"\b{POPULATION}\s+(?=who\b|that\b|with(?:out)?\b|whose\b|having\b|from\b|in\b)"
    r"(?P<qualifier>[^?!.]+)", re.I,
)
SCOPE_MARKER = re.compile(
    rf"\b(?:among|only|subset|subgroup|cohort)\b|\b(?:for|of)\s+(?!all\b|every\b){POPULATION}\b", re.I,
)
MANDATORY_SKILL_COHORT = re.compile(
    r"(?:(?:who|that)\s+(?:met|meet|passed|cleared|satisfied|satisfy)\s+"
    r"(?:(?:every|all)\s+(?:the\s+)?(?:mandatory|required)\s+(?:skills?|skill (?:targets|requirements)|"
    r"proficiency targets?)|(?:the\s+)?mandatory skills|the technical bar)"
    r"|without\s+(?:any\s+)?(?:mandatory|required)\s+skill gaps)", re.I,
)
WHOLE_POOL = re.compile(rf"\b(?:all|every)\s+(?:evaluated\s+)?{POPULATION}\b|\b(?:whole|entire) pool\b", re.I)
CAPACITY = re.compile(r"\b(?:capacity|allocation|availability|scheduling)\b", re.I)
DIRECT_ROLE = re.compile(
    r"(?:what(?: is|['’]s) the entry bar for this role|show (?:me )?the "
    r"(?:qualification checklist for this role|saved role requirements))[?.! ]*", re.I,
)
DIRECT_BLOCKERS = re.compile(
    r"(?:break down the disqualifiers|what are the eligibility blockers)"
    r"(?: in this search| (?P<scope>among|for) .+)?[?.! ]*", re.I,
)
DIRECT_CANDIDATE = re.compile(
    r"(?:give|show) me (?:a )?role[- ]readiness brief for "
    r"[\w ’'\-\[\]:]+?(?: focused on capacity)?[?.! ]*", re.I,
)


def requested_cohort(question: str) -> Literal["evaluated_pool", "mandatory_skills_met", "unresolved"]:
    """Map only scopes equivalent to the populations represented by diagnostics."""
    restriction = RESTRICTED_POPULATION.search(question)
    if restriction:
        qualifier = restriction["qualifier"].strip()
        # Full match prevents dropping an additional filter from a supported cohort.
        if (re.search(r"\b(?:among|for)\s+(?:(?:all|every|the)\s+)?$", question[:restriction.start()], re.I)
                and MANDATORY_SKILL_COHORT.fullmatch(qualifier)):
            return "mandatory_skills_met"
        return "unresolved"
    if SCOPE_MARKER.search(question) and not WHOLE_POOL.search(question):
        return "unresolved"
    return "evaluated_pool"


def lookup_clarification(previous: AnalyticalContext | None) -> ContextualAnswer:
    if previous and previous.claims:
        return clarify_claim(previous)
    return ContextualAnswer(
        "clarification", "I couldn't tell which result would help with that decision. "
        "Is there a particular requirement or candidate you want to check?", [], "retrieval_clarification",
    )


def cohort_clarification() -> ContextualAnswer:
    return ContextualAnswer(
        "clarification", "Do you mean employees who met every mandatory skill but missed another requirement? "
        "That is the subgroup I can break down. You can also ask about the full evaluated pool.", [],
        "retrieval_clarification",
    )


def role_requirements(tool, result, facts, criteria, candidate):
    from app.modules.manager.router import StaffingRequirement

    role = StaffingRequirement.model_validate(facts["project"]["details"]["staffing"][criteria.staffing_index])
    details = []
    for skill in role.skills or ():
        name = facts["catalog"].get(str(skill.skill_id), f"Skill {skill.skill_id}")
        priority = "Required" if skill.priority == "mandatory" else "Preferred"
        experience = f", at least {skill.minimum_years:g} years" if skill.minimum_years is not None else ""
        details.append(f"{priority}: {name}, {skill.proficiency}{experience}.")
    seniority = f"Minimum seniority is {role.seniority}." if role.seniority != "Any" else "There is no seniority minimum."
    positions = "position" if role.headcount == 1 else "positions"
    summary = f"The saved {role.role} role requests {role.headcount} {positions}. {seniority}"
    if not details:
        summary += " No role skill targets are recorded."
    return ContextualAnswer("answered", summary, details, "role_requirements")


def eligibility_blockers(tool, result, facts, criteria, candidate):
    evidence = result.eligibility_diagnostics
    if tool.cohort == "mandatory_skills_met":
        if evidence is None or not evidence.mandatory_skill_count:
            return ContextualAnswer("clarification", "The current results do not establish a mandatory-skill subgroup.", [],
                                    "retrieval_clarification")
        count, blockers = evidence.skills_met_but_blocked, evidence.blockers_when_skills_met
        summary = f"{count} evaluated employees met all mandatory skills and still fell short of another requirement."
        if count and not blockers:
            summary += " The evidence does not identify which other requirements they missed."
        topic = "other_blockers" if count else "eligibility_blockers"
    else:
        count = result.evaluated_count
        blockers = evidence.blockers if evidence is not None else result.eligibility_blockers
        summary = f"Across the {count} evaluated employees, {result.eligible_count} met all mandatory requirements."
        topic = "eligibility_count"
    ordered = sorted(blockers.items(), key=lambda pair: (-pair[1], pair[0]))
    details = [f"{name.capitalize()}: {affected}" for name, affected in ordered]
    if details:
        summary += blocker_highlight(blockers)
        details.append("An employee can appear in more than one blocker category.")
    return ContextualAnswer("answered", summary, details, topic)


def blocker_highlight(blockers):
    if not blockers:
        return ""
    top = max(blockers.values())
    leaders = sorted(name for name, affected in blockers.items() if affected == top)
    if len(leaders) == 1:
        return f" The most common recorded blocker was {leaders[0]} ({top})."
    return f" The highest blocker count was {top}, shared by {', '.join(leaders)}."


def candidate_role_evidence(tool, result, facts, criteria, candidate):
    if tool.section == "requirements":
        return candidate_answer(candidate, concise=True)
    return capacity_answer(candidate, result)


DISPATCH = {
    "role_requirements": role_requirements,
    "eligibility_blockers": eligibility_blockers,
    "candidate_role_evidence": candidate_role_evidence,
}
PRIOR_CANDIDATE = re.compile(
    r"(?:and )?(?:what about|how about|what of|(?:give|show) me (?:a )?role[- ]readiness brief "
    r"(?:for|on)) (?:them|her|him|this candidate|that candidate)(?: focused on capacity)?[?.! ]*", re.I,
)


def lookup_references(question, result):
    # A readiness request can use one alias or a name. An alias must not hide a
    # second subject in the same phrase.
    subject = READINESS_PERSON.search(question)
    if subject:
        name = subject.group(1).strip()
        if re.search(r"\bC\d{2,}\b", name, re.I) and not re.fullmatch(r"C\d{2,}", name, re.I):
            return True, []
    return candidate_references(question, result)


def direct_tool(question, result, previous, previous_status) -> RetrievalTool | None:
    """Only bypass interpretation for complete, single-purpose lookup requests."""
    question = question.strip()
    referenced, matches = lookup_references(question, result)
    if DIRECT_ROLE.fullmatch(question) and not referenced:
        return RoleRequirements(tool="role_requirements")
    blockers = DIRECT_BLOCKERS.fullmatch(question)
    if blockers and not referenced:
        cohort = requested_cohort(question)
        if cohort == "mandatory_skills_met" or (cohort == "evaluated_pool" and not blockers["scope"]):
            return EligibilityBlockers(tool="eligibility_blockers", cohort=cohort)
    if DIRECT_CANDIDATE.fullmatch(question):
        section = "capacity" if question.rstrip("?.! ").casefold().endswith(" focused on capacity") else "requirements"
        if referenced and len(matches) == 1:
            return CandidateRoleEvidence(tool="candidate_role_evidence", subject="selected_candidate", section=section)
        if (not referenced and previous_status == "answered" and previous is not None
                and PRIOR_CANDIDATE.fullmatch(question)
                and any(row.employee_id == previous.employee_id for row in result.candidates + result.near_matches)):
            return CandidateRoleEvidence(tool="candidate_role_evidence", subject="prior_candidate", section=section)
    return None


def retrieve(
    tool: RetrievalTool, question: str, result: RecommendationResponse, facts: dict,
    criteria: RecommendationRequest, previous: AnalyticalContext | None, previous_status: str | None,
) -> ContextualAnswer:
    """Project from the snapshot after the caller revalidates authorization and freshness."""
    if not TOOL_CUES[tool.tool].search(question):
        return lookup_clarification(previous if previous_status == "answered" else None)
    if isinstance(tool, EligibilityBlockers) and tool.cohort != requested_cohort(question):
        return cohort_clarification()
    if isinstance(tool, CandidateRoleEvidence) and tool.section != (
        "capacity" if CAPACITY.search(question) else "requirements"
    ):
        return lookup_clarification(previous if previous_status == "answered" else None)
    referenced, matches = lookup_references(question, result)
    candidate = None
    if isinstance(tool, CandidateRoleEvidence):
        if (tool.subject == "prior_candidate" and not referenced and previous_status == "answered"
                and previous is not None and previous.employee_id is not None
                and PRIOR_CANDIDATE.fullmatch(question.strip())):
            matches = [person for person in result.candidates + result.near_matches
                       if person.employee_id == previous.employee_id]
        elif tool.subject == "prior_candidate":
            matches = []
        if len(matches) != 1:
            return clarify_candidate(result, matches, "schedule" if tool.section == "capacity"
                                     else "candidate_requirements")
        candidate = matches[0]
    elif referenced:
        return ContextualAnswer("clarification", "Are you asking about the staffing role or the named candidate?",
                                [], "retrieval_clarification")
    return DISPATCH[tool.tool](tool, result, facts, criteria, candidate)
