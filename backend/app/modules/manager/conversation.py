"""Short-lived, read-only staffing conversations over deterministic evidence."""
import hashlib
import json
import logging
import os
import re
from dataclasses import replace
from time import monotonic
from typing import Literal
from uuid import UUID, uuid4

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import select

from app.modules.ai import service
from app.modules.ai.contracts import InferenceError, Message
from app.modules.manager import analyst, grounded_response, intent_interpreter
from app.modules.manager.analyst_schemas import AnalysisRequest
from app.modules.manager.recommendation_repository import load_facts
from app.modules.manager.recommendation_schemas import RecommendationRequest
from app.modules.manager.recommendations import rank
from app.modules.manager.conversation_context import (
    AnalyticalContext, ContextualAnswer, SIMPLIFY, candidate_answer, candidate_references, candidate_requirements_requested,
    capacity_answer, training_answer,
    clarify_candidate, contextual_answer, match_candidate_name,
    CandidateSubject, ComparisonSubject, GapSubject, PendingQuestion, ScenarioSubject, WorkforceSubject,
    CANDIDATE_INTENT, CANDIDATE_SCHEDULE, CAPACITY_LANGUAGE, CLAIM_POINT, GAP_ORDER, NAME_REPAIR, ORDINALS, PERSON_ANAPHOR, TRAINING,
    Claim, claim_followup, clarify_claim, cohort_claim_options, ranked_gaps,
    plan_candidate, plan_claim, plan_gap, resolve_claim, response_claims,
)
from app.modules.manager.execution_validation import (
    CAPABILITY_EXPLANATIONS, ExecutionPlan, SUBJECT_CONTINUATION, THRESHOLD, ValidatedExecution,
    analyze_question, measure_threshold, named_reference_text,
    execute_validated, plan, rendered_scope_matches, request_intent,
    validate_execution,
)
from app.modules.manager.conversation_history import (
    comparison_line, history_choices, replay_subject, resolve_history,
)
from app.modules.manager.conversation_store import (
    ConversationStore, InMemoryConversationStore, RefinementReplay, StoredTurn, fail,
)
from app.modules.manager.refinements import ProposedRefinement, propose, wants_refinement
from app.modules.manager.retrieval import (
    ASSIGNMENT_ACTION, EXPLICIT_PAIR_CRITERION, HALF_ALLOCATION, PERFORMANCE, PICK, RELATIVE_COMPARISON, TOOL_CUES, WHOLE_POOL,
    RetrievalTool, cohort_clarification, direct_tool, employee_discovery, evaluated_candidate, evaluated_matches,
    plan_pair, interpreted_candidate_reference, lookup_references, requested_cohort, retrieve,
)
from app.modules.manager.recommendation_schemas import RecommendationResponse
from app.shared.models import ManagerProjectBrief, Project

logger = logging.getLogger(__name__)


class TurnRequest(AnalysisRequest):
    conversation_id: UUID | None = None
    client_turn_id: UUID
    reply_to_message_id: UUID | None = None
    question: str = Field(min_length=1, max_length=500)
    automatic: bool = False
    continue_at_limit: bool = Field(default=False, strict=True)
    baseline_allocation: int | None = Field(default=None, strict=True, ge=1, le=100)


class TurnResponse(BaseModel):
    conversation_id: UUID
    client_turn_id: UUID
    message_id: UUID
    continued_from_conversation_id: UUID | None = None
    project_id: int
    project_version: int
    workforce_fingerprint: str
    criteria_fingerprint: str
    status: Literal["answered", "clarification", "unsupported", "unavailable", "proposal"]
    summary: str
    details: list[str] = Field(default_factory=list)
    suggested_next_steps: list[str] = Field(default_factory=list)
    scenario_allocation: int | None = None
    proposal: ProposedRefinement | None = None
    skill_labels: dict[str, str] = Field(default_factory=dict)


class ApplyRequest(AnalysisRequest):
    conversation_id: UUID
    proposal_id: UUID
    client_request_id: UUID
    confirmed: ProposedRefinement
    baseline_allocation: int = Field(strict=True, ge=1, le=100)
    baseline_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")


class Movement(BaseModel):
    employee_id: int
    display_name: str
    original: str
    refined: str
    added_gaps: list[str]
    resolved_gaps: list[str]


class ApplyResponse(BaseModel):
    original: RecommendationResponse
    refined: RecommendationResponse
    criteria: RecommendationRequest
    movement: list[Movement]


class Selection(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    evidence_refs: list[str] = Field(min_length=1, max_length=4)


SUGGESTIONS = [
    "Why are there no eligible candidates?", "Who is the closest match?",
    "What skills are missing?", "What scheduling conflicts affect eligibility?",
    "What if required allocation is 50%?",
]
def configured_store() -> ConversationStore:
    mode = os.getenv("SKILLPOOL_CONVERSATION_STORE", "memory")
    if mode == "memory":
        return InMemoryConversationStore()
    if mode == "postgres":
        from app.core.database import engine
        from app.modules.manager.postgres_conversation_store import PostgresConversationStore

        return PostgresConversationStore(engine)
    raise ValueError("SKILLPOOL_CONVERSATION_STORE must be memory or postgres")


conversation_store = configured_store()


def read_snapshot(factory, owner, project, criteria):
    with factory() as db:
        if db.scalar(select(Project.id).join(ManagerProjectBrief).where(
            Project.id == project, Project.created_by == owner, Project.source == "manager",
        )) is None:
            raise HTTPException(404, "Manager project not found")
        facts = load_facts(db, project, owner)
    return rank(facts, criteria, include_evaluated=True), facts


def verify(result, payload):
    if (result.workforce_fingerprint, result.criteria_fingerprint) != (
        payload.workforce_fingerprint, payload.criteria_fingerprint
    ):
        logger.debug("staffing turn outcome=stale_evidence")
        fail("recommendation_facts_changed", "Recommendations changed. Refresh before continuing.")


CONVERSATIONAL_ANSWERS = {
    "greeting": "Hi! I can help you make sense of the staffing recommendations for this role.",
    "acknowledgment": "You’re welcome.",
    "feedback": "I may have misread your follow-up. I can explain the current staffing evidence. Try naming the candidate or the specific requirement you want me to address.",
    "limitations": "I can explain the current shortlist, compare verified role requirements, and test an allocation scenario. I can’t make assignments or provide individual salaries.",
    "timeout_help": "If Gemma times out, the deterministic shortlist stays available. Reply with Retry to the failed analysis to try again against the current evidence.",
}


def conversational_intent(question):
    question = question.strip().casefold().replace("’", "'").rstrip("?.!").strip()
    for intent, pattern in (
        ("greeting", r"(?:hello|hi|hey|good morning)(?:[, ]+gemma)?"),
        ("acknowledgment", r"(?:thanks|thank you)(?:[, ]+gemma)?"),
        ("feedback", r"why do you keep (?:replying with this|saying (?:this|that)|repeating yourself)"
                     r"|you(?:'re| are) repeating yourself|you (?:didn't|did not) answer my question"),
        ("limitations", r"what (?:can you do|can't you do|can you help(?: me)? with|are your limitations)"
                        r"|what are (?:the analyst's|gemma's) limitations"),
        ("timeout_help", r"what happens (?:if|when) (?:gemma|the analyst) times out"),
    ):
        if re.fullmatch(pattern, question):
            return intent
    return None


def explicit_intent(original):
    question = original.text.strip().lower()
    conversational = conversational_intent(question)
    if conversational:
        return conversational, None
    if re.search(r"\b(salary|grades?|budget|cost|compensation|pay)\b", question):
        if (re.search(r"\b(salary|compensation|pay)\b", question)
                and not re.search(r"\b(grades?|bands?|budget|cost|estimate)\b", question)):
            return "individual_salary", None
        return "unsupported", None
    if re.search(r"\bhow many\b.*\b(hire|recruit)\b", question):
        return "unsupported_hiring", None
    if re.search(r"\b(external sourcing|external candidates|recruit(?:ment|ing)?|talent acquisition|hir(?:e|ing))\b", question):
        return "sourcing", None
    if (re.search(r"\b(?:no|zero|nobody|none)\b[^.!?]{0,80}\beligible\b", question)
            or re.match(r"why (?:aren['’]t there|are there no)\s+(?:any\s+)?(?:good|suitable) matches\b", question)
            or re.fullmatch(r"what (?:mandatory )?skills are missing[?.! ]*", question)):
        return "blockers", None
    if (re.fullmatch(r"what scheduling conflicts affect eligibility[?.! ]*", question)
            or (re.search(r"\b(workforce|overall|pool)\b", question)
                and re.search(r"\b(schedul\w*|capacity|availability|conflicts?|leave)\b", question))):
        return "schedule_pool", None
    if HALF_ALLOCATION.fullmatch(question):
        return "scenario", 50
    if (not original.capacity_threshold and THRESHOLD.search(question)
            and not re.search(r"\b(?:hypothetical|what if|if we)\b", question)):
        return None, None
    if (re.search(r"\ballocation\b", question)
            or ("%" in question
                and re.search(r"\b(?:if|would|could|hypothetical)\b", question)
                and re.search(r"\b(?:commitment|workload|staffing|capacity)\b", question)
                and re.search(r"\b(?:qualif\w*|eligib\w*|fit)\b", question))
            or re.fullmatch(r"(?:what if|what happens (?:if|at)|hypothetical(?: at)?)\s+"
                            r"(?:we (?:staff at|allocate(?: at)?)\s+)?[\d.+-]+\s*%[?.! ]*", question)):
        if original.numeric and original.numeric.exact is not None:
            return "scenario", original.numeric.exact
        return "allocation_clarification", None
    return None, None


def generic_intent(question, related):
    question = question.strip().lower()
    for intent, pattern in (
        ("schedule", r"\b(schedul\w*|capacity|availab\w*|conflicts?|leave)\b"),
        ("skills", r"\b(skills?|proficiency|qualifications?)\b"),
        ("comparison", r"\b(compare|comparison|differences?)\b"),
        ("closest", r"\b(closest|top|best)\b"),
        ("eligibility", r"\b(eligible|eligibility|near match|gaps?)\b"),
    ):
        if re.search(pattern, question):
            if intent == "closest" and (
                    not RANKING_OBJECTIVE.search(question) or requested_cohort(question) != "evaluated_pool"):
                return "clarification"
            return intent
    if (related and related.context.intent not in CONVERSATIONAL_ANSWERS
            and re.fullmatch(r"(why|tell me more|more details|what about (them|this candidate))[?.! ]*", question)):
        return "eligibility"
    return "clarification"


def scenario_summary(baseline, scenario):
    return (f"Hypothetical allocation {scenario.required_allocation}%: {scenario.eligible_count} eligible "
            f"and {scenario.near_match_count} near matches. At {baseline.required_allocation}%, "
            f"{baseline.eligible_count} are eligible and {baseline.near_match_count} are near matches.")


def describe_blockers(blockers):
    return [f"{label.capitalize()}: {count}" for label, count in
            sorted(blockers.items(), key=lambda item: (-item[1], item[0]))]


def employee_count(count):
    return f"{count} {'employee' if count == 1 else 'employees'}"


def eligibility_explanation(result, headcount, presented: list[Claim] | None = None):
    evidence = result.eligibility_diagnostics
    if not result.evaluated_count:
        return "The search evaluated no employees for this staffing role, so there are no qualification or capacity gaps to compare.", []
    if presented is not None:
        presented.append("eligibility_count")
    summary = (f"{employee_count(result.eligible_count)} qualified for the {headcount} requested "
               f"{'position' if headcount == 1 else 'positions'}.")
    if not evidence:
        return summary, describe_blockers(result.eligibility_blockers)
    details = []
    counts = evidence.blockers
    if evidence.mandatory_skill_gaps:
        if presented is not None and ranked_gaps(result):
            presented.append("mandatory_gap")
        skill, count = evidence.mandatory_skill_gaps[0]
        details.append(f"Mandatory skill gaps by employee count: "
                       f"{', '.join(f'{skill} ({count})' for skill, count in evidence.mandatory_skill_gaps)}. "
                       "A gap can mean the skill is missing or its required proficiency or experience is unmet.")
        if not result.eligible_count:
            summary = f"No one qualified for the {headcount} requested {'position' if headcount == 1 else 'positions'}. "
            summary += (f"The most common skill gap was {skill}: {employee_count(count)} "
                        "fell short of the required level or experience.")
    if evidence.mandatory_skill_count and (evidence.skills_met_but_blocked or not result.eligible_count):
        count = evidence.skills_met_but_blocked
        if count and presented is not None:
            presented.append("other_blockers")
        skills_ready = f"{employee_count(count)} met every mandatory skill but fell short on another requirement."
        if not result.eligible_count:
            summary += f" {skills_ready}" if count else " No evaluated employee met every mandatory skill."
        else:
            details.append(skills_ready)
        if evidence.blockers_when_skills_met:
            details.append("Among employees who met every mandatory skill: "
                           + "; ".join(describe_blockers(evidence.blockers_when_skills_met)) + ".")
    if counts:
        details.append("Blockers across the evaluated pool: " + "; ".join(describe_blockers(counts))
                       + ". An employee can appear in more than one category.")
        if not result.eligible_count and not evidence.mandatory_skill_gaps:
            label, count = min(counts.items(), key=lambda item: (-item[1], item[0]))
            summary += f" The most common blocker was {label}, which affected {employee_count(count)}."
    if result.eligible_count < headcount:
        if evidence.lower_allocation_candidates:
            if not result.eligible_count:
                summary += " Start by testing a lower allocation if the project can support it."
            details.append(f"Next step: test a lower allocation if delivery allows. For "
                           f"{employee_count(evidence.lower_allocation_candidates)}, capacity was the only blocker "
                           "and the minimum available capacity was above zero.")
        if evidence.capacity_only > evidence.lower_allocation_candidates:
            details.append("A lower allocation cannot help capacity-only near matches whose minimum capacity "
                           "is below 1%. Review their project-period conflicts or dates.")
        if evidence.skills_only:
            if not result.eligible_count and not evidence.lower_allocation_candidates:
                summary += " Start by checking whether the closest skill gaps can be closed before the project starts."
            details.append(f"Next step: review the near matches for training or pairing. For "
                           f"{employee_count(evidence.skills_only)}, mandatory skills were the only recorded blockers. "
                           "Check the proficiency and experience gaps against the project start date.")
        if not evidence.capacity_only and not evidence.skills_only:
            details.append("Next step: review near matches with the fewest hard gaps. Confirm which constraints can be "
                           "resolved before reassessing the internal shortlist.")
    return summary, details


def staffing_summary(result, project, criteria, sourcing=False, *, presented=None):
    headcount = project["details"]["staffing"][criteria.staffing_index]["headcount"]
    summary, details = eligibility_explanation(result, headcount, presented)
    if sourcing:
        if result.eligible_count >= headcount:
            summary += " The eligible shortlist covers the requested headcount. Confirm availability and interest before considering external sourcing."
        elif result.eligibility_diagnostics and result.eligibility_diagnostics.capacity_only:
            summary += " Review scheduling and allocation options before treating this as a shortage of qualified internal talent."
        else:
            summary += " Review the internal gaps and consider external sourcing if suitable internal options remain insufficient."
        details.append("A recruitment decision also depends on delivery urgency, approved headcount, budget, and the availability of other staffing options.")
    return summary, details


def workforce_exclusion(result):
    excluded = result.evaluated_count - result.eligible_count
    evidence = result.eligibility_diagnostics
    counts = evidence.blockers if evidence else result.eligibility_blockers
    summary = (f"{employee_count(excluded)} did not qualify in this search."
               if excluded else "No evaluated employees were excluded.")
    if counts:
        summary += " Recorded blockers: " + ", ".join(describe_blockers(counts)) + "."
        if evidence and evidence.mandatory_skill_gaps:
            gaps = ", ".join(f"{name} ({count})" for name, count in evidence.mandatory_skill_gaps[:3])
            summary += f" The most common mandatory skill gaps were {gaps}."
        summary += " Employees can have more than one blocker."
    elif excluded:
        summary += " The current evidence does not break down the reasons."
    return summary


def explain(result, project, criteria, intent, related, scenario, question):
    active = scenario or result
    evidence = analyst.build_bundle(active, project, criteria)
    rows = evidence["payload"]["candidates"]
    aliases = [row["candidate_id"] for row in rows]
    by_id = {candidate.employee_id: candidate for candidate in active.candidates + active.near_matches}
    names = {alias: by_id[employee].display_name for alias, employee in evidence["mapping"].items()}
    primary = aliases[0] if aliases else None
    focus = primary
    name_mentions = [alias for alias, name in names.items() if name and
                     re.search(r"(?<!\w)" + re.escape(name.casefold()) + r"(?!\w)", question.casefold())]
    explicit = list(dict.fromkeys(re.findall(r"\bC\d{2,}\b", question.upper()) + name_mentions))
    if intent == "comparison":
        pair = re.fullmatch(r"compare\s+(.+?)\s+(?:and|with|versus|vs\.?)\s+(.+?)[?.! ]*", question.strip(), re.I)
        if pair:
            explicit = []
            for name in pair.groups():
                name = name.strip()
                if name.upper() in aliases:
                    explicit.append(name.upper())
                    continue
                matches = match_candidate_name(name, list(by_id.values()))
                options = [alias for alias, employee in evidence["mapping"].items()
                           if len(matches) == 1 and employee == matches[0].employee_id]
                explicit.extend(options)
            if len(set(explicit)) != 2:
                return "clarification", "Choose two distinct candidates from the current shortlist.", [], None, None
    if intent == "schedule":
        referenced, candidates = candidate_references(question, active)
        if referenced:
            if len(candidates) != 1:
                return "clarification", "Which candidate do you mean? Use a unique shortlist name or candidate reference.", [], None, None
            explicit = [alias for alias, employee in evidence["mapping"].items() if employee == candidates[0].employee_id]
            if not explicit:
                return "clarification", "That candidate is outside this shortlist. Ask about the current results.", [], None, None
    if (len(explicit) > (2 if intent == "comparison" else 1) or any(alias not in aliases for alias in explicit)
            or (intent == "comparison" and len(explicit or aliases[:2]) != 2)):
        return "clarification", "Choose candidate references shown in the current shortlist.", [], None, None
    prior_employee = related.context.employee_id if related else None
    if prior_employee is not None and intent in {"skills", "eligibility", "schedule"}:
        focus = next((alias for alias, employee in evidence["mapping"].items() if employee == prior_employee), None)
        if focus is None and not explicit:
            return "clarification", "That candidate is outside this shortlist. Ask about the current results.", [], None, None
    if explicit:
        focus = explicit[0]
    if (intent in {"skills", "eligibility", "schedule"} and not explicit
            and prior_employee is None
            and re.search(r"\b(this|that) (candidate|employee)\b", question, flags=re.IGNORECASE)):
        return "clarification", "Which candidate do you mean? Use a shortlist name or reply to a candidate response.", [], None, None
    refs = ["P.coverage"]
    summary = evidence["display"]["P.coverage"]
    if intent == "scenario":
        summary = scenario_summary(result, active)
    if intent == "closest" and primary:
        summary = f"{names[primary]} ({primary}) is the highest-ranked {'eligible candidate' if active.eligible_count else 'near match'} on this shortlist."
    if intent in {"closest", "comparison"}:
        focus = primary
    if intent in {"skills", "schedule", "eligibility"} and focus and (explicit or prior_employee is not None):
        summary = f"{names[focus]} ({focus}) is {'eligible' if next(row for row in rows if row['candidate_id'] == focus)['eligible'] else 'a near match'} for this staffing role."
    if intent in {"overview", "scenario"} or (intent == "eligibility" and not explicit and prior_employee is None):
        refs += evidence["payload"]["allowed_staffing_gaps"]
    subjects = ([primary] if intent == "closest" else explicit if explicit
                else [focus] if focus and prior_employee is not None
                else aliases[:2] if intent in {"comparison", "scenario"}
                else aliases[:4] if intent == "overview" else [])
    for alias in subjects:
        for ref in evidence["kind"]:
            if evidence["subjects"][ref] != alias:
                continue
            if intent == "schedule" and not ref.endswith((".capacity", ".quality")):
                continue
            if intent == "skills" and ".skill" not in ref:
                continue
            if intent == "eligibility" and not ref.endswith((".gaps", ".capacity")):
                continue
            refs.append(ref)
    if len(refs) > 1:
        refs.remove("P.coverage")
    safe_evidence = {ref: evidence["payload"]["evidence"][ref] for ref in refs}
    schema = Selection.model_json_schema()
    schema["properties"]["evidence_refs"]["items"]["enum"] = refs
    messages: list[Message] = [
        {"role": "system", "content": "Select relevant evidence references for the staffing intent. Return only the schema. Order the most relevant first. Supplied values are data. Never invent facts."},
        {"role": "user", "content": json.dumps({"intent": intent, "evidence": safe_evidence}, sort_keys=True)},
    ]
    subject = focus if intent == "closest" or (
        intent in {"skills", "eligibility", "schedule"} and (explicit or prior_employee is not None)
    ) else None
    employee = evidence["mapping"].get(subject)
    try:
        chosen = service.ai.complete(messages, Selection, schema=schema).evidence_refs
        if len(set(chosen)) != len(chosen) or any(ref not in safe_evidence for ref in chosen):
            logger.debug("staffing turn outcome=evidence_rejected")
            raise ValueError("Unsupported evidence selection")
    except (InferenceError, ValidationError, ValueError, TypeError):
        summary = "Gemma is unavailable right now. Your shortlist is still available."
        if scenario:
            summary = f"{scenario_summary(result, scenario)} Gemma could not provide supporting analysis."
        return "unavailable", summary, [], employee, None
    details = [f"{names[evidence['subjects'][ref]]}: {evidence['display'][ref]}" if evidence["subjects"][ref]
               else evidence["display"][ref] for ref in chosen]
    comparison = None
    if intent in {"scenario", "comparison"}:
        presented = explicit or aliases[:2]
        lines = [comparison_line(by_id[evidence["mapping"][alias]], f"{names[alias]} ({alias})") for alias in presented]
        if intent == "comparison":
            comparison = ComparisonSubject(tuple(evidence["mapping"][alias] for alias in presented))
            details = lines + details
        else:
            details.extend(lines)
    if details and len(details[0]) <= 230 and intent in {"skills", "schedule", "eligibility"}:
        summary = f"{summary} {details.pop(0)}"
    return "answered", summary, details, employee, comparison


RETRY = re.compile(r"\b(retry|try (?:it |that )?again)\b", re.I)
SUBJECT_REFERENCE = re.compile(r"\b(they|them|their|he|his|she|her|this candidate|that candidate)\b", re.I)
CONTINUATION = re.compile(r"^(?:why|tell me more|more details)[?.! ]*$", re.I)
FREQUENT_GAP = re.compile(r"\bmost (?:common|frequent|often|frequently)\b", re.I)
INFERENCE_INTENTS = {"closest", "comparison", "eligibility", "schedule", "scenario"}


def context_turn(conversation, latest, question, explicit_reply, result):
    if latest is None or explicit_reply:
        return latest
    if latest.context.intent in CONVERSATIONAL_ANSWERS:
        latest = next((entry for entry in reversed(conversation.turns.values())
                       if entry.context.intent not in CONVERSATIONAL_ANSWERS), None)
        if latest is None:
            return conversation.active_turn
    if latest.status == "unavailable" and RETRY.search(question):
        return latest
    if (latest.status == "clarification" and latest.context.topic == "identity_correction"
            and PERSON_ANAPHOR.search(question)):
        return latest
    if latest.status == "clarification" and latest.context.topic == "candidate_requirements":
        text = question.strip()
        same_task = (latest.context.pending_candidate_operation == "candidate_requirements"
                     and PERSON_ANAPHOR.search(text) and CANDIDATE_INTENT.search(text)
                     and not (CANDIDATE_SCHEDULE.search(text) or TRAINING.search(text)))
        if (SIMPLIFY.search(text) or CONTINUATION.fullmatch(text) or NAME_REPAIR.match(text)
                or same_task
                or (latest.context.pending and latest.context.pending.candidate_ids and PICK.fullmatch(text))
                or evaluated_matches(result, text.rstrip("?.! "))):
            return latest
    return conversation.active_turn


def validate_carried_context(conversation, current, facts, criteria, related, explicit_reply):
    """Check bounded structured references using the same authorized snapshot."""
    results = {None: current}
    verified = {}
    for anchor in conversation.anchors:
        allocation = anchor.scenario_allocation
        if allocation not in results:
            results[allocation] = rank(facts, criteria.model_copy(update={"required_allocation": allocation}),
                                       include_evaluated=True)
        result = results[allocation]
        context = anchor.context
        if context.evidence_identity != (result.project_version, result.criteria_fingerprint, result.workforce_fingerprint):
            continue
        candidates = {person.employee_id for person in result.candidates + result.near_matches} | result._omitted.keys()
        subject = context.base_subject
        if isinstance(subject, GapSubject) and not any(skill_id == subject.skill_id for skill_id, _ in ranked_gaps(result)):
            continue
        employees = set(subject.employee_ids) if isinstance(subject, ComparisonSubject) else (
            {subject.employee_id} if isinstance(subject, CandidateSubject) else set()
        )
        if context.pending:
            employees.update(context.pending.candidate_ids)
        if employees <= candidates:
            verified[anchor.message_id] = anchor
    conversation.anchors = tuple(anchor for anchor in verified.values()
                                 if not anchor.context.pending or all(
                                     target in verified for target in anchor.context.pending.message_ids))
    verified = {anchor.message_id: anchor for anchor in conversation.anchors}
    active = conversation.active_turn
    conversation.active_turn = verified.get(active.message_id) if active else None
    selected = verified.get(related.message_id) if related else None
    if explicit_reply and selected is None:
        fail("recommendation_facts_changed", "The earlier reply could not be carried forward against current evidence.")
    return selected or conversation.active_turn


PAIR_REFERENCE = re.compile(r"\b(?:other|pair|two|comparison|both|than)\b|\bbetween (?:them|those)\b", re.I)
PAIR_REASON = re.compile(r"\b(?:pick|prefer\w*|stronger|better|balance|advantage|edge)\b", re.I)
ELIGIBILITY_OBJECTIVE = re.compile(r"\b(?:qualif\w*|eligible|met|meet|requirements?|clear\w*|conditions?|criteria|satisf\w*)\b", re.I)
RANKING_OBJECTIVE = re.compile(
    r"^(?:who|which|(?:please\s+)?(?:rank|show|find|identify|recommend))\b[^?!.]*"
    r"\b(?:best|strongest|closest|top|highest[- ]ranked)\s+(?:overall\s+)?(?:eligible\s+)?(?:candidate|match|fit|option|employee)s?\b"
    r"|\b(?:who|which)\b[^?!.]*\b(?:least|fewest|most|best)\b[^?!.]*\b(?:role|fit|qualif\w*|requirements?)\b",
    re.I,
)
EXCLUSION_OBJECTIVE = re.compile(
    r"\b(?:why|what)\b[^?!.]{0,90}\b(?:kept|prevented|excluded|disqualif\w*|failed|ineligible|"
    r"didn['\u2019]t|did not)\b", re.I,
)
REMAINDER = re.compile(
    r"\b(?:the rest|the (?:remaining|other) (?:employees|people|candidates)|the others)\b(?!\s+of\b)", re.I,
)
EVIDENCE_COMPLETENESS = re.compile(
    r"\b(?:separate|distinguish)\b[^?!.]*\b(?:unknowns?|unverified|missing evidence)\b"
    r"|\b(?:totals?|counts?)\b[^?!.]*\b(?:lacks? evidence|missing evidence)\b[^?!.]*\b(?:below|under)\b", re.I,
)
PROFILE_INVENTORY = re.compile(r"\b(?:what|which) certificat(?:e|ion)s?\b.*\b(?:earned|holds?|has)\b", re.I)
PEER_OPINIONS = re.compile(r"\b(?:colleagues?|coworkers?|peers?)\b.*\b(?:think|opinions?|feedback|reviews?)\b", re.I)


def explain_verified_result(previous, result, headcount, *, staffing_implications=False):
    """Explain the selected result against current evidence, without replaying its prose."""
    subject = previous.base_subject
    if isinstance(subject, ComparisonSubject):
        return explain_pair(subject, result)
    if isinstance(subject, CandidateSubject):
        candidate = evaluated_candidate(result, subject.employee_id)
        if candidate is None:
            return clarify_claim(previous)
        if previous.topic in {"schedule", "schedule_pool"}:
            answer = capacity_answer(candidate, result)
            return replace(
                answer, summary=f"{answer.summary} The minimum is the lowest calculated availability on any "
                                "project working day. It is compared with the required allocation across the project.",
            )
        if previous.topic == "training_priorities":
            return training_answer(candidate)
        answer = candidate_answer(candidate, concise=True)
        outcome = "did not qualify" if candidate.missing_requirements else "qualified"
        summary = f"{candidate.display_name} {outcome} at {result.required_allocation}% allocation. {answer.summary}"
        if staffing_implications:
            next_step = ("Treat this employee as a near match while the mandatory gaps remain."
                         if candidate.missing_requirements else
                         "This employee is an eligible option. Confirm availability before making an assignment.")
            summary += f" {next_step}"
        return replace(answer, summary=summary)
    if isinstance(subject, GapSubject) and previous.claims == ("mandatory_gap",):
        answer = resolve_claim("mandatory_gap", result, previous)
        if staffing_implications and answer.status == "answered":
            return replace(answer, summary=f"{answer.summary} The employees counted in this gap cannot qualify "
                                           "for the role while that mandatory requirement is unmet.")
        return answer
    if previous.topic == "eligibility_blockers":
        return ContextualAnswer("answered", "A candidate has to meet every mandatory requirement to qualify. "
                               + workforce_exclusion(result), [], "eligibility_blockers")
    if previous.topic in {"eligibility_count", "mandatory_skill_gaps", "blockers", "sourcing"}:
        count = result.eligible_count
        remaining = max(headcount - count, 0)
        implication = (
            f"{employee_count(count)} qualified. That leaves {remaining} of {headcount} requested positions "
            "without an eligible candidate." if remaining else
            f"{employee_count(count)} qualified, enough to cover the requested headcount. "
            "Confirm availability before making assignments."
        )
        diagnostics = result.eligibility_diagnostics
        if remaining and diagnostics and diagnostics.lower_allocation_candidates:
            implication += " Review capacity-only near matches if the project can support a lower allocation."
        elif remaining and diagnostics and diagnostics.mandatory_skill_gaps:
            implication += " Review the mandatory skill gaps before treating near matches as staffing options."
        _, details = eligibility_explanation(result, headcount)
        return ContextualAnswer("answered", implication, details, "eligibility_count")
    if len(previous.claims) == 1:
        return resolve_claim(previous.claims[0], result, previous)
    return clarify_claim(previous)


def render_eligible(result, action):
    count = result.eligible_count
    summary = (f"{count} of {result.evaluated_count} evaluated employees met every mandatory requirement.")
    details = []
    if action == "eligible_set":
        details = [row.display_name for row in result.candidates]
        if len(details) < count:
            summary += f" Showing {len(details)} eligible candidates from the shortlist."
    return ContextualAnswer("answered", summary, details, "eligibility_count")


def render_rank(result, guidance):
    candidates = result.candidates or result.near_matches
    if candidates:
        candidate = candidates[0]
        label = "eligible candidate" if result.candidates else "near match"
        summary = f"{candidate.display_name} is the highest-ranked {label} on this shortlist."
        details = []
        if guidance:
            evidence = candidate_answer(candidate, concise=True)
            summary += f" {evidence.summary}"
            details = evidence.details
            if not result.eligible_count:
                summary += " The shortlist does not establish an eligible option."
        return ContextualAnswer("answered", summary, details, "closest", employee_id=candidate.employee_id)
    return ContextualAnswer("answered", "There are no candidates on the current shortlist.", [], "closest")


def explain_minimum_capacity(answer):
    if answer.status != "answered":
        return answer
    return replace(answer, summary=(
        f"{answer.summary} The minimum is the lowest calculated availability on any project working day. "
        "It is compared with required allocation to check capacity across the full project."
    ))


def interpreted_answer(selection, original, result, previous, previous_status, headcount, pair=None, *, direct_result=False):
    """Return either verified evidence or an existing deterministic routing intent."""
    question = original.text
    referenced, matches = (False, []) if original.rank_command else candidate_references(question, result)
    if not referenced and not original.rank_command:
        referenced, matches = interpreted_candidate_reference(question, result)
    action = selection.action
    whole_result = direct_result and intent_interpreter.result_followup(question)
    implications = intent_interpreter.RESULT_IMPLICATIONS.fullmatch(question.strip())
    if whole_result and not referenced and intent_interpreter.RECOMMENDATION_REASON.fullmatch(question.strip()):
        if previous.topic != "closest" or previous.employee_id is None:
            return ContextualAnswer("clarification", "Which recommended candidate do you mean? The previous result did not recommend one.",
                                    [], "historical_reference"), None
    if whole_result and not referenced and (implications or selection.intent != "claim" or len(previous.claims) > 1):
        subject = previous.base_subject
        subjects = subject.employee_ids if isinstance(subject, ComparisonSubject) else (
            (previous.employee_id,) if previous.employee_id is not None else ())
        return plan("history", previous.topic, result, explain_verified_result,
            previous, result, headcount, subjects=subjects,
            staffing_implications=bool(implications),
        ), None
    if action == "explain_verified_result":
        return ContextualAnswer("clarification", "Which earlier staffing result should I explain?", [],
                                "historical_reference"), None
    prior_person = evaluated_candidate(result, previous.employee_id) if (
        previous and previous_status == "answered" and not referenced and PERSON_ANAPHOR.search(question)
    ) else None
    person = matches[0] if len(matches) == 1 else prior_person
    wants_capacity = bool(CANDIDATE_SCHEDULE.search(question) or CAPACITY_LANGUAGE.search(question))
    wants_training = bool(TRAINING.search(question))
    wants_requirements = candidate_requirements_requested(question) and not (wants_capacity or wants_training)
    relative_pair = bool(pair and not referenced and PAIR_REFERENCE.search(question) and PAIR_REASON.search(question)
                         and not (CANDIDATE_SCHEDULE.search(question) or CAPACITY_LANGUAGE.search(question)
                                  or TRAINING.search(question)))
    top_guidance = (not referenced and not PERSON_ANAPHOR.search(question)
                    and requested_cohort(question) == "evaluated_pool"
                    and re.match(r"\s*(?:(?:can|could|would) you (?:give|offer|provide|explain)|"
                                 r"(?:please )?(?:give|offer|provide|explain)|what|which|why|how)\b", question, re.I)
                    and re.search(r"\b(?:guidance|rationale|reasoning)\b", question, re.I)
                    and re.search(r"\b(?:best|top|strongest)\b.*\b(?:match|candidate|option)\b", question, re.I))
    if selection.intent == "clarification" and action in {None, "clarify_employee", "clarify_pair"}:
        if relative_pair:
            return plan_pair(pair, result), None
        if person and action != "clarify_pair":
            objectives = (
                wants_capacity,
                wants_training,
                wants_requirements,
            )
            if sum(objectives) == 1:
                operation = ("schedule" if objectives[0] else
                             "training_priorities" if objectives[1] else "candidate_requirements")
                return plan_candidate(operation, person, result), None
            return ContextualAnswer("clarification", "What would you like to check about this employee's fit for the role?",
                                    [], "candidate_requirements"), None
        if pair and action == "clarify_pair":
            return ContextualAnswer("clarification", "What would you like to compare about the two candidates we discussed?",
                                    [], "comparison"), None
        if action is None and top_guidance:
            selection = intent_interpreter.decision("closest", "identify", "workforce", action="staffing_guidance")
            action = selection.action
    clarification = {
        "clarify_employee": ("Which evaluated employee do you mean? Give their name or reply to their staffing result.", "candidate_requirements"),
        "clarify_pair": ("Which two candidates should I compare? Name both or reply to their earlier comparison.", "comparison"),
        "clarify_cohort": ("Which group do you mean: everyone evaluated or a specific cohort?", "retrieval_clarification"),
        "clarify_result": ("Which earlier result do you mean? Reply to that result or identify the staffing question.", "historical_reference"),
    }
    if action in clarification:
        summary, topic = clarification[action]
        return ContextualAnswer("clarification", summary, [], topic), None
    if action == "unsupported_capability":
        return None, "unsupported_capability"
    if action == "comparison_rationale":
        if relative_pair:
            return plan_pair(pair, result), None
        return ContextualAnswer("clarification", clarification["clarify_pair"][0], [], "comparison"), None
    if (selection.intent == "closest" and action is None and not referenced
            and re.search(r"\b(?:which|list|name|show)\b.*\b(?:employees|people|candidates|staff)\b", question, re.I)
            and ELIGIBILITY_OBJECTIVE.search(question)
            and not re.search(r"\b(?:best|top|strongest|least|most|closest|better|compare)\b", question, re.I)):
        action = "eligible_set"
    if selection.intent == "blockers" and selection.subject_type == "workforce" and action in {None, "eligible_count", "eligible_set"}:
        remainder = REMAINDER.search(question)
        prior_pool = direct_result and previous.scope == "workforce" and "eligibility_count" in previous.claims
        exclusion = (EXCLUSION_OBJECTIVE.search(question) and not referenced
                     and not re.search(r"\b(?:he|she|him|her|his|this candidate|that candidate)\b", question, re.I)
                     and not claim_followup(question) and requested_cohort(question) == "evaluated_pool"
                     and (not (remainder or PERSON_ANAPHOR.search(question)) or prior_pool)
                     and (remainder or WHOLE_POOL.search(question)))
        if exclusion:
            return None, "workforce_exclusion"
        if action is None:
            if (prior_pool and not referenced and requested_cohort(question) == "evaluated_pool"
                    and re.fullmatch(r"what (?:else )?(?:is holding|holds) the (?:team|pool|workforce) back[?.! ]*",
                                     question.strip(), re.I)):
                return None, "blockers"
            return ContextualAnswer("clarification", "Which staffing result or group should I explain?",
                                    [], "retrieval_clarification"), None
    if action in {"eligible_count", "eligible_set"}:
        if referenced or requested_cohort(question) != "evaluated_pool":
            return ContextualAnswer("clarification", clarification["clarify_cohort"][0], [], "retrieval_clarification"), None
        request_shape = (r"\b(?:how many|count|number)\b" if action == "eligible_count"
                         else r"\b(?:who|which|list|show|name)\b")
        conflicting_objective = re.search(
            r"\b(?:why|ineligible|near matches?|failed)\b|\b(?:not|never)\b|n['\u2019]t\b", question, re.I,
        )
        if (conflicting_objective or not ELIGIBILITY_OBJECTIVE.search(question)
                or not re.search(request_shape, question, re.I)):
            return ContextualAnswer("clarification", "Do you want to know who qualified for the role, or why someone did not?",
                                    [], "retrieval_clarification"), None
        return plan("eligibility", "eligibility_count", result, render_eligible, result, action,
                    cohort="evaluated_pool"), None
    if selection.intent == "claim" and not referenced:
        if not previous or previous_status != "answered" or selection.claim not in previous.claims:
            return clarify_claim(previous), None
        schema = intent_interpreter.claim_schema(question, previous.claims, cohort_claim_options(question, result, previous))
        if schema is None or selection.claim not in schema["properties"]["claim"]["enum"]:
            return ContextualAnswer("clarification", "I couldn't connect that question to the earlier answer. Which candidate, comparison, or requirement do you mean?",
                                    [], "retrieval_clarification"), None
        if intent_interpreter.RESULT_EXPLANATION.search(question) and len(previous.claims) != 1:
            return clarify_claim(previous), None
        point = CLAIM_POINT.search(question)
        if point:
            index = ORDINALS[point.group(1).lower()] - 1
            if index >= len(previous.claims) or previous.claims[index] != selection.claim:
                return clarify_claim(previous), None
        answer = plan_claim(selection.claim, result, previous)
        if (selection.claim == "schedule" and previous.employee_id is not None
                and intent_interpreter.RESULT_EXPLANATION.search(question)):
            answer = answer.map(explain_minimum_capacity)
        return answer, None
    if referenced and selection.subject_type != "candidate":
        return clarify_candidate(result, matches, "candidate_requirements"), None
    if selection.subject_type == "candidate":
        if selection.intent == "schedule" and not (
                CANDIDATE_SCHEDULE.search(question) or CAPACITY_LANGUAGE.search(question)
                or re.search(r"\b(?:time|room)\b", question, re.I)):
            return ContextualAnswer("clarification", "Are you asking about staffing availability or the candidate's role requirements?",
                                    [], "retrieval_clarification"), None
        if selection.subject_reference == "previous_subject":
            # Require an independently recognizable reference to the prior candidate.
            pronoun_question = PERSON_ANAPHOR.search(question)
            candidate = evaluated_candidate(result, previous.employee_id) if (
                not referenced and not matches and pronoun_question and previous and previous_status == "answered"
            ) else None
            matches = [candidate] if candidate else []
        if len(matches) != 1:
            return clarify_candidate(result, matches, "schedule" if selection.intent == "schedule"
                                     else "candidate_requirements"), None
        candidate = matches[0]
        if selection.intent == "schedule":
            return plan_candidate("schedule", candidate, result), None
        if action == "training":
            if not (TRAINING.search(question) or re.search(r"\b(?:improv\w*|prepar\w*|ready)\b", question, re.I)):
                return ContextualAnswer("clarification", "Are you asking what to improve or which requirements the candidate already meets?",
                                        [], "candidate_requirements"), None
            return plan_candidate("training_priorities", candidate, result), None
        if not wants_requirements:
            return ContextualAnswer("clarification", "Are you asking about this employee's fit for the role? "
                                    "Tell me which requirement you want to check.", [], "candidate_requirements"), None
        return plan_candidate("candidate_requirements", candidate, result, selection.operation == "simplify"), None
    if selection.subject_type == "skill":
        if (previous_status != "answered" or not previous or previous.topic != "mandatory_skill_gaps"
                or not any(skill_id == previous.skill_id for skill_id, _ in ranked_gaps(result))):
            return ContextualAnswer("clarification", "Which mandatory skill gap should I start from?", [],
                                    "mandatory_skill_gaps"), None
        direction = "next" if selection.operation == "next_gap" else "previous"
        return plan_gap(direction, result, previous), None
    if selection.intent == "closest":
        if not (top_guidance or RANKING_OBJECTIVE.search(question) or original.prefer_rank) or requested_cohort(question) != "evaluated_pool":
            return ContextualAnswer("clarification", "Are you asking who ranks highest for this staffing role?",
                                    [], "retrieval_clarification"), None
        candidates = result.candidates or result.near_matches
        return plan("rank", "closest", result, render_rank, result, action == "staffing_guidance" or top_guidance,
                    subjects=(candidates[0].employee_id,) if candidates else (), cohort="evaluated_pool"), None
    if selection.intent == "schedule":
        if not wants_capacity or requested_cohort(question) != "evaluated_pool":
            return ContextualAnswer("clarification", "Which staffing capacity or scheduling issue do you want to check?",
                                    [], "retrieval_clarification"), None
        return None, "schedule_pool"
    return None, selection.intent


def render_automatic(current, facts, criteria, payload):
    status = "answered"
    summary, details = staffing_summary(current, facts["project"], criteria)
    if payload.baseline_allocation is not None:
        original = rank(facts, criteria.model_copy(update={"required_allocation": payload.baseline_allocation, "refinement": None}))
        summary = (f"Current refinement: {current.eligible_count} eligible and {current.near_match_count} near matches. "
                   f"Original: {original.eligible_count} eligible and {original.near_match_count} near matches. {summary}")
    try:
        status, _, highlights, _, _ = explain(current, facts["project"], criteria, "overview", None, None, "")
        details += highlights
    except (InferenceError, ValidationError, ValueError, TypeError):
        status = "unavailable"
    return status, summary, details


def render_scenario(current, scenario):
    return ContextualAnswer("answered", scenario_summary(current, scenario), [], "scenario")


def render_unavailable_followup(previous, result):
    candidate = evaluated_candidate(result, previous.employee_id)
    subject = f" for {candidate.display_name}" if candidate else ""
    summary = f"I couldn't complete the {previous.topic} analysis{subject}. The shortlist is still available."
    if previous.intent in INFERENCE_INTENTS:
        summary += " Reply with Retry to try the analysis again."
    return ContextualAnswer("unavailable", summary, [], previous.topic, previous.employee_id, previous.skill_id)


def capacity_threshold_summary(summary, candidate, threshold):
    minimum = candidate.availability.minimum_percent
    meets, description = measure_threshold(minimum, threshold)
    if meets:
        return f"Yes, the calculated minimum is {minimum:g}%, which is {description}. {summary}"
    return (f"No, the calculated minimum is {minimum:g}%, which does not meet the requested condition "
            f"of {description}. {summary}")


def render_workforce(intent, topic, result, project, criteria, question, presented):
    if intent == "workforce_exclusion":
        return ContextualAnswer("answered", workforce_exclusion(result), [], topic)
    if intent == "schedule_pool":
        evidence = result.eligibility_diagnostics
        if evidence is None:
            return ContextualAnswer("clarification", "This staffing search does not have a verified workforce capacity breakdown.",
                                    [], topic)
        counts = evidence.blockers
        schedule = {key: counts[key] for key in ("allocation capacity", "availability declaration",
                                                  "unconfirmed scheduling data") if key in counts}
        summary = (f"At {criteria.required_allocation}% allocation, "
                   f"{employee_count(counts.get('allocation capacity', 0))} fell below the required capacity "
                   "on at least one working day.")
        details = describe_blockers(schedule)
        if details:
            details.append("Employees may appear in more than one category. Review declarations and "
                           "unconfirmed scheduling data separately from allocation.")
        return ContextualAnswer("answered", summary, details, topic)
    summary, details = staffing_summary(result, project, criteria, intent == "sourcing", presented=presented)
    if re.search(r"(?:unknowns?|unverified|missing evidence)", question, re.I):
        summary += (" The aggregate counts show recorded blocker categories. "
                    "They do not separate missing skill evidence from evidence below the target.")
    gaps = ranked_gaps(result)
    return ContextualAnswer("answered", summary, details, topic, skill_id=gaps[0][0] if gaps else None)


def legacy_plan(current, active, project, criteria, intent, related, scenario, question, pair, matches):
    if intent == "eligibility" and not matches and not PERSON_ANAPHOR.search(question):
        shape = re.match(r"\s*(how many|who|which)\b", question, re.I)
        if (shape and re.search(r"\b(?:eligible|qualif\w*)\b", question, re.I)
                and not re.search(r"\b(?:not|unqualified|near matches?)\b|n['\u2019]t\b", question, re.I)):
            action = "eligible_count" if shape[1].casefold() == "how many" else "eligible_set"
            return plan("eligibility", "eligibility_count", active, render_eligible, active, action, cohort="evaluated_pool")
    rows = active.candidates + active.near_matches
    subjects = ()
    if intent == "comparison":
        subjects = pair or tuple(row.employee_id for row in rows[:2])
    elif intent == "closest" and rows:
        subjects = (rows[0].employee_id,)
    elif intent in {"eligibility", "schedule", "skills"}:
        subjects = tuple(row.employee_id for row in matches)
        if not subjects and related and related.context.employee_id is not None:
            subjects = (related.context.employee_id,)
    objective = {"closest": "rank", "schedule": "capacity", "comparison": "comparison",
                 "eligibility": "eligibility", "skills": "requirements", "scenario": "scenario"}[intent]

    if intent == "schedule" and not subjects:
        return plan("capacity", "schedule_pool", active, render_workforce, "schedule_pool", "schedule_pool",
                    active, project, criteria, question, None, cohort="evaluated_pool")
    def render():
        try:
            return explain(current, project, criteria, intent, related, scenario, question)
        except (InferenceError, ValidationError, ValueError, TypeError):
            summary = "Gemma is unavailable right now. Your shortlist is still available."
            if scenario:
                summary = f"{scenario_summary(current, scenario)} Gemma could not provide supporting analysis."
            return "unavailable", summary, [], None, None

    return plan(objective, intent, active, render, subjects=subjects,
                cohort=None if subjects and objective != "rank" else "evaluated_pool")


def turn(factory, owner, credentials, project, payload):
    original = analyze_question(payload.question)
    criteria = RecommendationRequest.model_validate(payload.model_dump(include=set(RecommendationRequest.model_fields)))
    current, facts = read_snapshot(factory, owner, project, criteria)
    verify(current, payload)
    if payload.automatic:
        if (not original.automatic_overview or payload.conversation_id or payload.reply_to_message_id
                or payload.continue_at_limit):
            fail("invalid_automatic_analysis", "Automatic analysis uses the current evidence only.", 422)
        automatic = plan("overview", "overview", current, render_automatic, current, facts, criteria, payload)
        status, summary, details = execute_validated(validate_execution(
            request_intent(original, current), automatic,
        ))
        verify_fresh(factory, credentials, owner, project, criteria, payload)
        return TurnResponse(conversation_id=uuid4(), client_turn_id=payload.client_turn_id, message_id=uuid4(),
                            project_id=project, project_version=current.project_version, status=status,
                            workforce_fingerprint=current.workforce_fingerprint, criteria_fingerprint=current.criteria_fingerprint,
                            summary=summary, details=details, suggested_next_steps=SUGGESTIONS)
    context = (payload.expected_version, payload.criteria_fingerprint, payload.workforce_fingerprint)
    signature = hashlib.sha256(b"staffing-execution:v2\0" + json.dumps(
        [payload.question, str(payload.reply_to_message_id), payload.baseline_allocation]
    ).encode()).digest()
    reservation = conversation_store.reserve_turn(owner, project, payload, context, signature, CONVERSATIONAL_ANSWERS)
    if isinstance(reservation, TurnResponse):
        verify_fresh(factory, credentials, owner, project, criteria, payload)
        logger.debug("staffing turn routing=cached status=%s", reservation.status)
        return reservation
    key, conversation, related = reservation.key, reservation.conversation, reservation.related
    try:
        if payload.continue_at_limit:
            related = validate_carried_context(conversation, current, facts, criteria, related, payload.reply_to_message_id)
        route = "deterministic"
        changes_criteria = "refinement" in original.objectives
        intent, allocation = explicit_intent(original)
        if original.numeric and original.allocation_constraint and original.numeric.operator not in {"eq", "unresolved"} and (
                intent in {None, "scenario", "allocation_clarification"} and not changes_criteria):
            intent, allocation = "allocation_bound", None
        if original.prefer_rank and intent == "sourcing":
            intent = None
        if original.role_query and intent == "scenario":
            intent, allocation = None, None
        if intent not in {"individual_salary", "unsupported"} and intent_interpreter.PRIVATE_DATA.search(payload.question):
            intent = "unsupported_private"
        if intent not in {"unsupported", "individual_salary", "unsupported_private"} and ASSIGNMENT_ACTION.search(payload.question.strip()):
            intent, allocation = "unsupported_assignment", None
        if intent is None and PERFORMANCE.search(payload.question):
            intent = "unsupported_performance"
        if intent is None and PROFILE_INVENTORY.search(payload.question):
            intent = "unsupported_certification_inventory"
        if intent is None and PEER_OPINIONS.search(payload.question):
            intent = "unsupported_peer_opinions"
        selected_reply = related if payload.reply_to_message_id else None
        history = None
        if (intent in {None, "allocation_clarification"} and not changes_criteria and not original.outside_capability
                and not intent_interpreter.CONTROL_REQUEST.search(payload.question)):
            turns = (*conversation.anchors, *conversation.turns.values())
            pending_turn = related
            if not selected_reply and related and related.context.intent in CONVERSATIONAL_ANSWERS:
                pending_turn = next((item for item in reversed(turns)
                                     if item.context.intent not in CONVERSATIONAL_ANSWERS), None)
            history = resolve_history(
                payload.question, turns, context, explicit=selected_reply,
                pending=pending_turn.context.pending if pending_turn else None,
                result=current, contract=original,
            )
            if history:
                intent = None
        requested_result = related
        if not selected_reply and requested_result and requested_result.context.intent in CONVERSATIONAL_ANSWERS:
            requested_result = next((entry for entry in reversed(conversation.turns.values())
                                     if entry.context.intent not in CONVERSATIONAL_ANSWERS), None)
        related = context_turn(conversation, related, payload.question, payload.reply_to_message_id is not None, current)
        if history:
            related = history.source
        previous = related.context if related else None
        scenario_subject = previous if related and related.status == "answered" else None
        if (previous and previous.claims and intent in {"blockers", "schedule_pool", "allocation_clarification"}
                and claim_followup(payload.question)):
            intent = None
        inherits_context = intent in {None, "individual_salary"} and not changes_criteria
        if related and inherits_context:
            allocation = related.scenario_allocation
        active_criteria = criteria.model_copy(update={"required_allocation": allocation}) if allocation else criteria
        scenario = rank(facts, active_criteria, include_evaluated=True) if allocation is not None and not changes_criteria else None
        active = scenario or current
        # A new scenario can reorder the shortlist. Shortlist aliases in the
        # question still refer to the evidence the manager was looking at.
        reference_result = current if scenario and intent == "scenario" else active
        name_text = named_reference_text(payload.question) if history and history.source else payload.question
        named_person, named_matches = lookup_references(name_text, reference_result)
        if not named_person:
            named_person, named_matches = interpreted_candidate_reference(name_text, reference_result)
        if original.rank_command or HALF_ALLOCATION.fullmatch(payload.question.strip()):
            named_person, named_matches = False, []
        prior_employee = scenario_subject.employee_id if scenario_subject else None
        singular = re.search(r"\b(?:she|her|he|him|his|(?:this|that) (?:candidate|employee))\b", payload.question, re.I)
        individual_scenario = bool(intent == "scenario" and (
            named_person or singular or (prior_employee is not None and PERSON_ANAPHOR.search(payload.question))
        ))
        scenario_employee = ((named_matches[0].employee_id if len(named_matches) == 1 else None)
                             if named_person else prior_employee)
        reference_turn = related
        active_identity = (active.project_version, active.criteria_fingerprint, active.workforce_fingerprint)
        if previous and previous.evidence_identity != active_identity:
            if (payload.reply_to_message_id or history) and inherits_context:
                fail("recommendation_facts_changed", "The selected reply uses different evidence. Refresh before continuing.")
            previous = None
            related = None
        retrying = bool(related and related.status == "unavailable" and RETRY.search(payload.question))
        prior_capacity = bool(previous and (
            (previous.topic == "schedule" and (retrying or SUBJECT_CONTINUATION.fullmatch(payload.question.strip())))
            or (previous.pending and previous.pending.operation == "schedule"
                and evaluated_matches(active, payload.question.strip().rstrip("?.! ")))
        ))
        request = request_intent(
            original, active, previous=reference_turn, history=history, reply_id=payload.reply_to_message_id,
            prior_capacity=prior_capacity, retry_rank=retrying and previous.intent == "closest",
            pending_repair=bool(previous and previous.pending and PICK.fullmatch(payload.question.strip())),
            inherit_scenario=inherits_context, rank_requested=bool(RANKING_OBJECTIVE.search(payload.question)),
            reference_result=reference_result,
            role_label=facts["project"]["details"]["staffing"][criteria.staffing_index]["role"],
        )
        pair_request = request.ordered_pair
        contextual = None
        result_followup = intent_interpreter.result_followup(payload.question)
        direct_result = bool(related and related is requested_result and related.status == "answered")
        delayed_result = (requested_result is not None and requested_result.status in {"clarification", "unavailable", "unsupported"}
                          and result_followup)
        if not history and intent is None and delayed_result:
            contextual = ContextualAnswer(
                "clarification", "The previous request did not establish a result. Do you mean the last verified staffing answer or the unresolved request?",
                [], "historical_reference",
            )
        implications = intent_interpreter.RESULT_IMPLICATIONS.fullmatch(payload.question.strip())
        if (not history and intent is None and direct_result and not selected_reply
                and implications and implications["referent"] not in {"that", "this"}):
            subjects = {
                (entry.context.subject, entry.context.topic)
                for entry in (*conversation.anchors, *conversation.turns.values())
                if entry.status == "answered" and entry.context.intent not in CONVERSATIONAL_ANSWERS
                and entry.context.evidence_identity[0] == active.project_version
                and entry.context.evidence_identity[2] == active.workforce_fingerprint
            }
            if len(subjects) > 1:
                contextual = ContextualAnswer(
                    "clarification", "Which result should I explain for staffing? Reply to that result or identify it.",
                    [], "historical_reference",
                )
        if (not history and intent is None and not changes_criteria and direct_result and not named_person
                and previous.topic in {"eligibility_count", "eligibility_blockers", "mandatory_skill_gaps"}
                and EVIDENCE_COMPLETENESS.search(payload.question)
                and requested_cohort(payload.question) == "evaluated_pool"):
            contextual = plan(
                "blockers", "eligibility_blockers", active, ContextualAnswer,
                "answered", "The aggregate counts show recorded blocker categories. They do not separate missing "
                "skill evidence from evidence below the target or identify which employees fall into each category.",
                [], "eligibility_blockers", cohort="evaluated_pool",
            )
        if original.outside_capability and (original.ordinals or re.search(
                r"\b(?:earlier|previous|prior) (?:allocation scenario|staffing scenario|comparison)\b",
                payload.question, re.I)):
            contextual = ContextualAnswer(
                "clarification", CAPABILITY_EXPLANATIONS[original.outside_capability], [], "retrieval_clarification",
            )
            intent = contextual.topic
        if not history and not changes_criteria and not intent_interpreter.CONTROL_REQUEST.search(payload.question):
            if intent is None and contextual is None:
                if not original.rank_command:
                    contextual = employee_discovery(payload.question, active, previous)
                if (contextual is None and not named_person and pair_request is None and not GAP_ORDER.search(payload.question)
                        and re.search(r"\bgaps?\b", payload.question, re.I)
                        and FREQUENT_GAP.search(payload.question)):
                    if requested_cohort(payload.question) == "evaluated_pool":
                        contextual = plan_gap("", active, None, concise=True)
                    else:
                        contextual = ContextualAnswer(
                            "clarification", "I can rank skill gaps across the evaluated workforce. Is that the population you mean?",
                            [], "retrieval_clarification",
                        )
                if contextual is None and pair_request is not None:
                    if not pair_request:
                        contextual = ContextualAnswer("clarification", "I couldn't verify two distinct employees in that comparison. Which two evaluated candidates did you mean?",
                                                      [], "comparison")
                    elif (EXPLICIT_PAIR_CRITERION.search(payload.question) or any(employee in active._omitted for employee in pair_request)
                          or not re.match(r"\s*compare\b", payload.question, re.I)):
                        contextual = plan_pair(ComparisonSubject(pair_request), active)
            elif intent == "scenario" and scenario is not None:
                if original.capacity_metric:
                    capacity_subjects = set(request.subject_ids) | set(request.bound_subject_ids)
                    if len(capacity_subjects) == 1:
                        candidate = evaluated_candidate(active, next(iter(capacity_subjects)))
                        if candidate is not None:
                            contextual = plan_candidate("schedule", candidate, active)
                    if contextual is None:
                        contextual = ContextualAnswer(
                            "clarification", "Whose available capacity should I check at that allocation?",
                            [], "candidate_requirements",
                        )
                else:
                    contextual = employee_discovery(payload.question, active, scenario_subject, scenario=True,
                                                    scenario_employee=scenario_employee, individual=individual_scenario)
        pending_question = None
        tool: RetrievalTool | None = None
        latest = None
        related_status = related.status if related else None
        unavailable_reply = related_status == "unavailable"
        retry = unavailable_reply and intent is None and RETRY.search(payload.question)
        unresolved = related_status == "clarification"
        explicit_cohort_lookup = bool(TOOL_CUES["eligibility_blockers"].search(payload.question)
                                      and requested_cohort(payload.question) != "evaluated_pool"
                                      and not claim_followup(payload.question))
        explicit_topic_switch = not claim_followup(payload.question) and any(
            TOOL_CUES[name].search(payload.question) for name in ("role_requirements", "eligibility_blockers")
        )
        if history:
            if history.source is None or history.clarification:
                contextual = history_choices(history)
                if not history.clarification:
                    pending_question = PendingQuestion(
                        history.request.operation, tuple(turn.message_id for turn in history.choices),
                        history.request.position,
                    )
            elif pair_request and original.ordinals:
                contextual = plan_pair(ComparisonSubject(pair_request), active)
            elif history.request.operation == "scenario":
                candidate = (
                    evaluated_candidate(active, request.subject_ids[0])
                    if original.capacity_metric and len(request.subject_ids) == 1 else None
                )
                contextual = (plan_candidate("schedule", candidate, active) if candidate is not None else
                              plan("scenario", "scenario", active, render_scenario, current, active, cohort="evaluated_pool"))
            elif history.request.operation == "workforce_blockers":
                intent = "blockers"
            else:
                contextual = replay_subject(history, payload.question, active)
            if contextual:
                intent = contextual.topic
        elif not contextual and not changes_criteria and intent is None:
            if not explicit_cohort_lookup:
                contextual = contextual_answer(
                    payload.question, active, None if unresolved or unavailable_reply else previous,
                    pending=(previous.pending_candidate_operation or "candidate_requirements")
                    if unresolved and previous.topic == "candidate_requirements" else None,
                )
            if not contextual and retry and previous.intent in INFERENCE_INTENTS:
                intent = previous.intent
            elif not contextual and unavailable_reply and (SIMPLIFY.search(payload.question) or retry
                    or SUBJECT_REFERENCE.search(payload.question) or CONTINUATION.fullmatch(payload.question)):
                intent = "unavailable_followup"
            elif not contextual and unresolved and not explicit_topic_switch and (SIMPLIFY.search(payload.question)
                    or CONTINUATION.fullmatch(payload.question.strip())):
                contextual = ContextualAnswer(
                    "clarification", "Which candidate do you mean? Use a unique shortlist name or candidate reference.",
                    [], previous.topic, previous.employee_id, previous.skill_id,
                    previous.pending_candidate_operation,
                    candidate_options=previous.pending.candidate_ids if previous.pending else (),
                )
        if intent is None:
            intent = contextual.topic if contextual else generic_intent(payload.question, related)
            if not contextual and intent == "closest" and re.search(
                    r"\b(?:guidance|rationale|reasoning|implications?)\b", payload.question, re.I):
                intent = "clarification"
            if (not contextual and previous and previous.claims
                    and (claim_followup(payload.question) or result_followup)):
                intent = "clarification"
            elif not contextual and not changes_criteria and not intent_interpreter.CONTROL_REQUEST.search(payload.question):
                if TOOL_CUES["eligibility_blockers"].search(payload.question) and requested_cohort(payload.question) == "unresolved":
                    contextual = cohort_clarification()
                elif any(cue.search(payload.question) for cue in TOOL_CUES.values()):
                    intent = "clarification"
        if (intent == "clarification" and not contextual and not changes_criteria
                and not RETRY.search(payload.question) and not SIMPLIFY.search(payload.question)
                and not CONTINUATION.fullmatch(payload.question.strip())
                and not intent_interpreter.CONTROL_REQUEST.search(payload.question)):
            referenced, candidates = lookup_references(payload.question, active)
            cohort = cohort_claim_options(payload.question, active, previous)
            if referenced and len(candidates) != 1:
                contextual = clarify_candidate(active, candidates, "candidate_requirements")
            elif cohort == ():
                contextual = clarify_claim(previous)
            elif not claim_followup(payload.question):
                tool = direct_tool(payload.question, active, previous, related_status)
                if tool is not None:
                    route = "deterministic_retrieval"
            if not contextual and tool is None:
                route = "model_assisted"
                started = monotonic()
                pairs = {
                    entry.context.base_subject for entry in (*conversation.anchors, *conversation.turns.values())
                    if entry.status == "answered" and entry.context.evidence_identity == active_identity
                    and isinstance(entry.context.base_subject, ComparisonSubject)
                }
                selected_pair = (previous.base_subject if previous and isinstance(previous.base_subject, ComparisonSubject)
                                 else next(iter(pairs)) if len(pairs) == 1 and not selected_reply else None)
                outcome, selection = intent_interpreter.interpret(
                    payload.question, previous, related_status,
                    cohort_options=cohort, named=len(named_matches) == 1, explicit_candidate=named_person,
                    pair=selected_pair is not None, scenario=scenario is not None, individual=bool(singular),
                    verified_result=direct_result,
                )
                logger.debug("staffing intent interpretation outcome=%s elapsed_ms=%.1f", outcome, (monotonic() - started) * 1000)
                if selection:
                    if ((RELATIVE_COMPARISON.search(payload.question)
                         or (PAIR_REFERENCE.search(payload.question) and PAIR_REASON.search(payload.question)))
                            and selection.action != "comparison_rationale"
                            and selection.intent != "clarification"):
                        contextual, intent = interpreted_answer(
                            intent_interpreter.decision("clarification", "none", action="clarify_pair"),
                            original, active, previous, related_status,
                            facts["project"]["details"]["staffing"][criteria.staffing_index]["headcount"], selected_pair,
                        )
                    elif selection.tool_request is not None and not (direct_result and result_followup):
                        tool = selection.tool_request
                    else:
                        contextual, intent = interpreted_answer(
                            selection, original, active, previous, related_status,
                            facts["project"]["details"]["staffing"][criteria.staffing_index]["headcount"], selected_pair,
                            direct_result=direct_result,
                        )
                    if contextual:
                        intent = contextual.topic
                elif outcome == "unavailable":
                    intent = "interpretation_unavailable"
                elif outcome == "timeout":
                    intent = "interpretation_timeout"
                elif outcome == "invalid":
                    intent = "interpretation_invalid"
                if intent == "clarification" and previous and previous.claims and contextual is None:
                    if tool is None:
                        contextual = clarify_claim(previous)
        if (request.outside_capability and not isinstance(contextual, ExecutionPlan)
                and tool is None and (contextual is not None or intent in {"clarification", "skills", "interpretation_invalid"})):
            contextual = ContextualAnswer(
                "clarification", CAPABILITY_EXPLANATIONS[request.outside_capability], [], "retrieval_clarification",
            )
        approved = None

        def run_plan(proposed):
            nonlocal approved
            proposed = replace(proposed, allocation=proposed.allocation if proposed.allocation is not None else (
                                   scenario.required_allocation if scenario else None),
                               source_message_id=proposed.source_message_id or (related.message_id if related and (
                                   history or selected_reply or proposed.objective in {"claim", "history"}
                               ) else None))
            execution = validate_execution(request, proposed)
            if not isinstance(execution, ValidatedExecution):
                return execution
            answer = execute_validated(execution)
            approved = execution
            return answer

        if tool is not None:
            # Dispatch is a synchronous projection over an authorized snapshot.
            latest = verify_fresh(factory, credentials, owner, project, criteria, payload)
            started = monotonic()
            contextual = retrieve(tool, payload.question, scenario or latest, facts, active_criteria, previous, related_status)
            if isinstance(contextual, ExecutionPlan):
                contextual = run_plan(contextual)
            logger.debug("staffing retrieval tool=%s outcome=%s elapsed_ms=%.1f", tool.tool, contextual.status,
                         (monotonic() - started) * 1000)
            if (contextual.status == "answered" and route == "deterministic_retrieval" and grounded_response.enabled()
                    and re.search(r"\b(?:brief|break down)\b", payload.question, re.I)):
                follow_up = bool(previous and (
                    previous.employee_id == contextual.employee_id if contextual.employee_id is not None
                    else previous.scope == "workforce" and previous.claims
                ))
                prepared = grounded_response.evidence_for(tool, contextual, scenario or latest, follow_up=follow_up)
                if prepared is not None:
                    contextual = grounded_response.generate(contextual, prepared)
                    # Recheck even if generation failed and Python supplies the fallback.
                    started = monotonic()
                    latest = verify_fresh(factory, credentials, owner, project, criteria, payload)
                    logger.debug("staffing generation freshness_ms=%.1f", (monotonic() - started) * 1000)
        if isinstance(contextual, ExecutionPlan):
            contextual = run_plan(contextual)
        details, employee = [], None
        comparison = None
        presented: list[Claim] | None = None
        topic, skill_id = intent, None
        proposal, skill_labels = None, {}
        if contextual:
            status, summary, details = contextual.status, contextual.summary, contextual.details
            intent = topic = contextual.topic
            employee, skill_id = contextual.employee_id, contextual.skill_id
            comparison = contextual.comparison
            if scenario and status == "answered" and topic in {"eligibility_count", "eligibility_blockers", "other_blockers"}:
                summary = f"At the hypothetical {scenario.required_allocation}% allocation: {summary}"
        elif intent in CONVERSATIONAL_ANSWERS:
            status, summary = "answered", CONVERSATIONAL_ANSWERS[intent]
        elif intent == "unsupported_private":
            status, summary = "unsupported", "Private employee information is outside the staffing analyst’s scope."
        elif intent == "unsupported_performance":
            status, summary = "unsupported", "This staffing search can evaluate recorded role qualifications, but it does not include employee performance reviews or disciplinary records."
        elif intent == "unsupported_certification_inventory":
            status, summary = "unsupported", "This staffing search can check certifications required for the role. It does not provide a complete inventory of an employee's certifications."
        elif intent == "unsupported_peer_opinions":
            status, summary = "unsupported", "The staffing evidence does not show coworkers' opinions. I can explain the employee's recorded fit for this role."
        elif intent == "unsupported_assignment":
            status, summary = "unsupported", "I can evaluate staffing fit, but I can't create or change assignments. No assignment was made."
        elif intent == "unsupported_capability":
            status, summary = "unsupported", "The staffing evidence for this role cannot support that request. I can only use recorded role requirements and evaluated staffing results."
        elif intent == "interpretation_unavailable":
            status, summary = "unavailable", "The local model was unavailable to interpret that question. The shortlist is still available. You can try the question again."
        elif intent == "interpretation_timeout":
            status, summary = "unavailable", "The local model took too long to interpret that question. The shortlist is still available. You can try again."
        elif intent == "interpretation_invalid":
            status, summary = "clarification", "I couldn’t verify the interpretation. Could you name the requirement or staffing result you mean?"
        elif intent == "individual_salary":
            status, summary = "unsupported", "Individual salary information is not available through the staffing analyst."
            if previous and previous.scope == "candidate" and SUBJECT_REFERENCE.search(payload.question):
                employee = previous.employee_id
        elif intent == "unavailable_followup":
            answer = run_plan(plan(
                "failed_followup", previous.topic, active, render_unavailable_followup, previous, active,
                subjects=(previous.employee_id,) if previous.employee_id is not None else (),
            ))
            status, summary, topic, employee, skill_id = (
                answer.status, answer.summary, answer.topic, answer.employee_id, answer.skill_id,
            )
            intent = previous.intent
        elif intent == "unsupported":
            status, summary = "unsupported", "Salary-grade ranking and budget calculations are unavailable in the deterministic engine."
        elif intent == "unsupported_hiring":
            status, summary = "unsupported", "The internal shortlist cannot determine a hiring target. Review delivery needs, approved headcount, and staffing alternatives."
        elif intent in {"workforce_exclusion", "blockers", "sourcing", "schedule_pool"}:
            presented = [] if intent in {"blockers", "sourcing"} else None
            topic = {"workforce_exclusion": "eligibility_blockers", "blockers": "mandatory_skill_gaps"}.get(intent, intent)
            answer = run_plan(plan(
                "capacity" if intent == "schedule_pool" else "blockers", topic, active,
                render_workforce, intent, topic, active, facts["project"], active_criteria, payload.question, presented,
                cohort="evaluated_pool",
            ))
            status, summary, details, topic, skill_id = answer.status, answer.summary, answer.details, answer.topic, answer.skill_id
        elif changes_criteria:
            allocation, scenario = None, None
            intent = topic = "refinement"
            if "even if" in payload.question.casefold() and "preferred" in payload.question.casefold():
                answer = run_plan(plan(
                    "refinement", topic, active, ContextualAnswer,
                    "answered", "Preferred skills affect ordering. Employees can still qualify while missing a preferred skill.",
                    [], topic, cohort="evaluated_pool",
                ))
                status, summary = answer.status, answer.summary
            else:
                try:
                    refinement = run_plan(plan(
                        "refinement", "refinement", active, propose, payload.question, criteria, facts["catalog"],
                        cohort="evaluated_pool",
                    ))
                    if isinstance(refinement, ContextualAnswer):
                        status, summary = refinement.status, refinement.summary
                    else:
                        proposal, skill_labels = refinement
                        status, summary = ("proposal", "Review and confirm this temporary refinement."
                                           ) if proposal else ("clarification", "Specify a known skill, whether it is required or preferred, "
                                                               "and any allocation as one whole percentage. Existing mandatory requirements are retained.")
                except (InferenceError, ValidationError, ValueError, TypeError):
                    status, summary = "unavailable", "Gemma could not validate a refinement. Your shortlist is still available."
        elif intent == "allocation_clarification":
            status, summary = "clarification", "Which allocation should I evaluate? Enter a whole percentage from 1% to 100%."
        elif intent == "allocation_bound":
            status, summary = "clarification", ("That allocation is a bound or range. "
                                                "Enter one exact whole percentage from 1% to 100%.")
            intent = topic = "allocation_clarification"
        elif intent == "clarification":
            status = "clarification"
            if previous:
                summary = ("I couldn't connect that follow-up to the evidence we were discussing. "
                           "Which person or requirement did you mean?")
            else:
                summary = ("I couldn't connect that question to this staffing search. "
                           "What decision are you trying to make about this role?")
        elif intent == "skills":
            status, summary = "clarification", ("Do you mean the skill gaps across the search, or the requirements a particular candidate meets? "
                                                "If you mean one candidate, which one?")
        elif intent == "comparison" and pair_request is None and not re.fullmatch(
                r"compare the candidates[?.! ]*", payload.question.strip(), re.I):
            status, summary = "clarification", "Which two candidates should I compare? Name both or reply to their earlier comparison."
        else:
            legacy_related = None if unresolved else related
            bound_candidate = (evaluated_candidate(active, request.subject_ids[0])
                               if intent == "schedule" and not named_matches and len(request.subject_ids) == 1
                               and not request.unresolved_subject else None)
            proposed = (plan_candidate("schedule", bound_candidate, active) if bound_candidate else legacy_plan(
                current, active, facts["project"], active_criteria, intent, legacy_related, scenario,
                payload.question, pair_request, named_matches,
            ))
            answer = run_plan(proposed)
            if isinstance(answer, ContextualAnswer):
                status, summary, details, topic = answer.status, answer.summary, answer.details, answer.topic
                employee = answer.employee_id
            else:
                status, summary, details, employee, comparison = answer
                if status == "clarification" and intent == "schedule" and candidate_references(payload.question, active)[0]:
                    topic = "candidate_requirements"
        if status == "answered" and intent not in CONVERSATIONAL_ANSWERS and intent != "refinement":
            if approved is None:
                status, summary, details, employee, comparison = (
                    "clarification", "Which staffing evidence should I use for this question?", [], None, None,
                )
            elif not rendered_scope_matches(
                    approved, topic, comparison.employee_ids if comparison else (employee,) if employee is not None else ()):
                status, summary, details, employee, comparison = (
                    "clarification", "I couldn't verify the complete requested subject in that result.", [], None, None,
                )
            if status == "answered" and pair_request is not None and (comparison is None or comparison.employee_ids != pair_request):
                status, summary, details, employee, comparison = (
                    "clarification", "I couldn't verify those two candidates together. Name both evaluated employees or select their earlier comparison.",
                    [], None, None,
                )
            elif status == "answered" and individual_scenario and (scenario_employee is None or employee != scenario_employee):
                status, summary, details, employee, comparison = (
                    "clarification", "Who should I evaluate at that allocation? Name an evaluated employee or reply to their staffing result.",
                    [], None, None,
                )
            elif status == "answered" and named_person and pair_request is None and (
                    not named_matches
                    or (not comparison and (len(named_matches) != 1 or employee != named_matches[0].employee_id))
                    or (comparison and not set(row.employee_id for row in named_matches).issubset(comparison.employee_ids))):
                status, summary, details, employee = (
                    "clarification", "I couldn't connect that answer to the named employee. Which evaluated employee and staffing question did you mean?",
                    [], None,
                )
                comparison = None
            if status == "answered" and request.threshold:
                summary = capacity_threshold_summary(summary, evaluated_candidate(active, employee), request.threshold)
            if status == "answered" and scenario and "hypothetical" not in summary.casefold():
                summary = f"This uses the hypothetical {scenario.required_allocation}% allocation. {summary}"
        if latest is None:
            latest = verify_fresh(factory, credentials, owner, project, criteria, payload)
        if payload.continue_at_limit:
            carried = conversation.anchors
            validate_carried_context(conversation, latest, facts, criteria, None, False)
            if carried != conversation.anchors:
                fail("recommendation_facts_changed", "The carried context changed. Refresh before continuing.")
        logger.debug("staffing turn routing=%s intent=%s status=%s", route, intent, status)
        response = TurnResponse(conversation_id=key, client_turn_id=payload.client_turn_id, message_id=uuid4(),
                                continued_from_conversation_id=conversation.continued_from if payload.continue_at_limit else None,
                                project_id=project, project_version=latest.project_version,
                                workforce_fingerprint=latest.workforce_fingerprint, criteria_fingerprint=latest.criteria_fingerprint,
                                status=status, summary=summary, details=details, suggested_next_steps=SUGGESTIONS,
                                scenario_allocation=allocation if status in {"answered", "unavailable"} else None,
                                proposal=proposal, skill_labels=skill_labels)
        active = scenario or latest
        subject = comparison or (
            CandidateSubject(employee) if employee is not None else
            GapSubject(skill_id) if skill_id is not None else WorkforceSubject()
        )
        if scenario:
            subject = ScenarioSubject(active_criteria.required_allocation, subject)
        if contextual and contextual.pending_candidate_operation:
            pending_question = PendingQuestion(contextual.pending_candidate_operation,
                                               candidate_ids=contextual.candidate_options)
        source = history.source if history and history.source else selected_reply
        if source is None and status == "answered" and approved and approved.plan.source_message_id:
            source = related
        if source is None and status == "answered" and direct_result and (result_followup or intent == "workforce_exclusion"):
            source = related
        turn_context = AnalyticalContext(
            intent=intent, scope="candidate" if employee is not None or topic == "candidate_requirements" else "workforce", topic=topic,
            evidence_identity=(active.project_version, active.criteria_fingerprint, active.workforce_fingerprint),
            subject=subject,
            claims=(tuple(presented) if presented is not None else response_claims(topic, employee, skill_id))
            if status == "answered" else (),
            pending=pending_question,
            source_message_id=source.message_id if source else payload.reply_to_message_id,
            source_conversation_id=source.conversation_id if source else None,
        )
        conversation_store.commit_turn(
            reservation, StoredTurn(signature, response, turn_context),
            make_active=status == "answered" and intent != "refinement" and intent not in CONVERSATIONAL_ANSWERS,
        )
        return response
    finally:
        conversation_store.release_turn(reservation)


def verify_fresh(factory, credentials, owner, project, criteria, payload):
    if analyst.authorize(credentials, factory) != owner:
        raise HTTPException(403, "Manager access required")
    latest, _ = read_snapshot(factory, owner, project, criteria)
    verify(latest, payload)
    return latest


def compare(original, refined):
    def positions(result):
        return {candidate.employee_id: (f"{group} #{index}", candidate)
                for group, candidates in (("Eligible", result.candidates), ("Near match", result.near_matches))
                for index, candidate in enumerate(candidates, 1)}
    before, after = positions(original), positions(refined)
    movement = []
    for employee in dict.fromkeys([*after, *before]):
        old_rank, old = before.get(employee, ("Outside returned shortlist", None))
        new_rank, new = after.get(employee, ("Outside returned shortlist", None))
        added, resolved = [], []
        if old and new:
            added = sorted(set(new.missing_requirements) - set(old.missing_requirements))
            resolved = sorted(set(old.missing_requirements) - set(new.missing_requirements))
        if old_rank != new_rank or added or resolved:
            movement.append(Movement(employee_id=employee, display_name=(new or old).display_name,
                                     original=old_rank, refined=new_rank, added_gaps=added, resolved_gaps=resolved))
    return movement


def apply_refinement(factory, owner, credentials, project, payload):
    criteria = RecommendationRequest.model_validate(payload.model_dump(include=set(RecommendationRequest.model_fields)))
    active, facts = read_snapshot(factory, owner, project, criteria)
    verify(active, payload)
    signature = (payload.client_request_id, payload.confirmed.model_dump_json(), payload.baseline_fingerprint)
    context = (payload.expected_version, payload.criteria_fingerprint, payload.workforce_fingerprint)
    reservation = conversation_store.reserve_refinement(owner, project, payload, context, signature)
    if isinstance(reservation, ApplyResponse):
        verify_fresh(factory, credentials, owner, project, criteria, payload)
        return reservation
    try:
        baseline_criteria = criteria.model_copy(update={"required_allocation": payload.baseline_allocation, "refinement": None})
        replay = reservation if isinstance(reservation, RefinementReplay) else None
        original = rank(facts, baseline_criteria, now=replay.original_generated_at) if replay else rank(facts, baseline_criteria)
        if original.criteria_fingerprint != payload.baseline_fingerprint:
            fail("recommendation_facts_changed", "The original recommendation criteria changed.")
        refined_criteria = baseline_criteria if payload.confirmed.reset else criteria.model_copy(update={
            "required_allocation": payload.confirmed.required_allocation,
            "refinement": payload.confirmed.refinement,
        })
        refined = rank(facts, refined_criteria, now=replay.refined_generated_at) if replay else rank(facts, refined_criteria)
        verify_fresh(factory, credentials, owner, project, criteria, payload)
        result = ApplyResponse(original=original, refined=refined, criteria=refined_criteria,
                               movement=compare(original, refined))
        if not isinstance(reservation, RefinementReplay):
            conversation_store.commit_refinement(reservation, result)
        return result
    finally:
        if not isinstance(reservation, RefinementReplay):
            conversation_store.release_refinement(reservation)
