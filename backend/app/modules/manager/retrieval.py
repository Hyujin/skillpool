"""Allowlisted projections over an authorized recommendation snapshot."""
import re
from dataclasses import replace
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.modules.manager.conversation_context import (
    AnalyticalContext, ComparisonSubject, ContextualAnswer, READINESS_PERSON, answer_candidate_operation,
    candidate_answer, candidate_references, capacity_answer, clarify_candidate, clarify_claim,
)
from app.modules.manager.execution_validation import plan
from app.modules.manager.recommendation_schemas import Candidate, RecommendationRequest, RecommendationResponse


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
COHORT_SCOPE = re.compile(r"\b(?:among|across)\s+(?:the\s+)?|\bfor\s+(?=(?:all|every)\b)|"
                          r"\b(?:for|of)\s+the\s+(?=(?:whole|entire) pool\b)|\bof\s+(?=(?:all|every)\b)", re.I)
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
    r"(?:give me|show(?: me)?)\s+(?:(?:a|the)\s+)?(?:role[- ])?readiness (?:brief|check) (?:for|on) "
    r"(?P<subject>[\w ’'\-\[\]:]+?)(?P<capacity> focused on capacity)?(?: in this search)?[?.! ]*", re.I,
)
TYPED_ROLE_COMMAND = re.compile(
    r"(?:what(?: is|['’]s)(?: the)?|(?:(?:can|could|would) you )?"
    r"(?:show(?: me)?|explain|describe|summarize|list|walk me through)(?: the)?)\s+"
    r"(?:entry bar|qualification checklist|role expectations|(?:saved |staffing )?role requirements)"
    r"(?: for (?P<role>[\w -]+?))?[?.! ]*", re.I,
)
TYPED_BLOCKER_COMMAND = re.compile(
    r"(?:break down|what are|list|explain|show(?: me)?)\s+(?:the\s+)?"
    r"(?:disqualifiers?|eligibility blockers?)"
    r"(?:\s+(?P<scope>in this search|(?:among|across|for)\s+[^?!.;]+))?[?.! ]*", re.I,
)


def covered_lookup_commands(question, role_label):
    """Recognize complete lookup commands before a tool or renderer is selected."""
    covered = set()
    text = question.strip()
    if role := TYPED_ROLE_COMMAND.fullmatch(text):
        target = (role["role"] or "").casefold()
        actual = role_label.casefold()
        if (target in {"", "this role", "the role", "the current role", "the selected role",
                       "this staffing role", "this project", actual}
                or (target.endswith(" role") and actual.startswith(target.removeprefix("the ").removesuffix(" role") + " "))):
            covered.add("role_requirements")
    if blockers := TYPED_BLOCKER_COMMAND.fullmatch(text):
        scope = blockers["scope"] or ""
        if (scope.casefold() in {"", "in this search"}
                or requested_cohort(text) == "mandatory_skills_met"
                or re.fullmatch(rf"(?:among|across|for)\s+(?:the\s+)?(?:{WHOLE_POOL.pattern})", scope, re.I)):
            covered.add("eligibility_blockers")
    if DIRECT_CANDIDATE.fullmatch(text):
        covered.add("candidate_role_evidence")
    return frozenset(covered)


def requested_cohort(question: str) -> Literal["evaluated_pool", "mandatory_skills_met", "unresolved"]:
    """Map only scopes equivalent to the populations represented by diagnostics."""
    restriction = RESTRICTED_POPULATION.search(question)
    if restriction:
        qualifier = question[restriction.start("qualifier"):].rstrip("?.! ").strip()
        # Full match prevents dropping an additional filter from a supported cohort.
        if (re.search(r"\b(?:among|across|for)\s+(?:(?:all|every|the)\s+)?$", question[:restriction.start()], re.I)
                and MANDATORY_SKILL_COHORT.fullmatch(qualifier)):
            return "mandatory_skills_met"
        return "unresolved"
    scope = COHORT_SCOPE.search(question)
    if scope:
        whole = WHOLE_POOL.fullmatch(question[scope.end():].rstrip("?.! "))
        return "evaluated_pool" if whole and not SCOPE_MARKER.search(question[:scope.start()]) else "unresolved"
    if SCOPE_MARKER.search(question):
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
    r"(?:and )?(?:what about|how about|what of|(?:give me|show(?: me)?) (?:(?:a|the) )?(?:role[- ])?readiness (?:brief|check) "
    r"(?:for|on)) (?:them|her|him|this candidate|that candidate)(?: focused on capacity)?(?: in this search)?[?.! ]*", re.I,
)


def lookup_references(question, result):
    if command := DIRECT_CANDIDATE.fullmatch(question.strip()):
        name = command["subject"].strip()
        if name.casefold() in {"them", "her", "him", "this candidate", "that candidate"}:
            return False, []
        return True, [evaluated_candidate(result, employee) for employee in evaluated_matches(result, name)]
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
    if command := DIRECT_CANDIDATE.fullmatch(question):
        section = "capacity" if command["capacity"] else "requirements"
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
):
    """Project from the snapshot after the caller revalidates authorization and freshness."""
    if not TOOL_CUES[tool.tool].search(question):
        return lookup_clarification(previous if previous_status == "answered" else None)
    if isinstance(tool, EligibilityBlockers) and tool.cohort != requested_cohort(question):
        return cohort_clarification()
    if isinstance(tool, CandidateRoleEvidence):
        command = DIRECT_CANDIDATE.fullmatch(question.strip())
        capacity_requested = command["capacity"] if command else CAPACITY.search(question)
        if tool.section != ("capacity" if capacity_requested else "requirements"):
            return lookup_clarification(previous if previous_status == "answered" else None)
    referenced, matches = lookup_references(question, result)
    candidate = None
    if isinstance(tool, CandidateRoleEvidence):
        if (tool.subject == "prior_candidate" and not referenced and previous_status == "answered"
                and previous is not None and previous.employee_id is not None
                and PRIOR_CANDIDATE.fullmatch(question.strip())):
            person = evaluated_candidate(result, previous.employee_id)
            matches = [person] if person else []
        elif tool.subject == "prior_candidate":
            matches = []
        if len(matches) != 1:
            return clarify_candidate(result, matches, "schedule" if tool.section == "capacity"
                                     else "candidate_requirements")
        candidate = matches[0]
    elif referenced:
        return ContextualAnswer("clarification", "Are you asking about the staffing role or the named candidate?",
                                [], "retrieval_clarification")
    objective = {"role_requirements": "role", "eligibility_blockers": "blockers",
                 "candidate_role_evidence": "capacity" if candidate and tool.section == "capacity" else "requirements"}[tool.tool]
    return plan(objective, tool.tool, result, DISPATCH[tool.tool], tool, result, facts, criteria, candidate,
                subjects=(candidate.employee_id,) if candidate else (),
                cohort=tool.cohort if isinstance(tool, EligibilityBlockers) else None, lookup=tool.tool)

# Employee discovery accepts a bounded reference extracted by Python. It never
# searches records that did not reach the evaluator.
DISCOVERY = re.compile(
    r"^(?:(?:(?:can|could|would) you |are you able to )?(?P<find>find|verify|look up|locate|identify|search for)\s+"
    r"(?:an? employee named\s+)?(?P<name>.+?)(?:\s+(?:in|within) (?:this|the) staffing (?:search|results))?"
    r"|why (?:isn['\u2019]t|is not) (?P<absent>.+?) (?:recommended|in (?:the )?recommendations)"
    r"|what are (?P<skills>(?!(?:the |this |our )?(?:role|project|workforce|pool)['\u2019]s\b).+?)"
    r"['\u2019]s (?:missing skills|(?:qualification |skill |role )?gaps)"
    r"|what should (?P<train>.+?) improve to qualify"
    r"|where would you start if we wanted to get (?P<readiness>.+?) ready"
    r"|(?:actually,? )?i meant (?:another|the other) employee named (?P<correction>.+?))[?.! ]*$", re.I,
)
PERSON_NAME = re.compile(r"[\w][\w .,'\u2019\-\[\]:]{0,99}")
PICK = re.compile(r"(?:option\s+)?([1-5])[?.! ]*", re.I)
NAMED_COMPARISON = re.compile(r"compare (.+?) with the first recommended candidate[?.! ]*", re.I)
PAIR_FIT = r"(?:\s*,)?\s+(?:by|on|in terms of)\s+(?:their\s+|the\s+(?:current|selected)\s+role['’]s\s+)?overall\s+(?:staffing\s+)?fit"
PAIR_ROLE = r"\s+for\s+(?:this\s+|the\s+(?:current\s+|selected\s+)?)(?:staffing\s+)?role"
PAIR_CRITERION = rf"(?:{PAIR_FIT}(?:{PAIR_ROLE})?|{PAIR_ROLE}(?:{PAIR_FIT})?)"
EXPLICIT_PAIR_CRITERION = re.compile(PAIR_CRITERION + r"[?.! ]*$", re.I)
PAIR_REQUEST = re.compile(
    r"^(?:(?:can|could|would) (?:you|we) )?compare\s+(.+?)\s+(?:and|with|against|to|versus|vs\.?)\s+(.+?)"
    + PAIR_CRITERION + r"?[?.! ]*$", re.I,
)
ASSIGNMENT_ACTION = re.compile(
    r"^(?:please\s+|(?:can|could|would|will) you\s+|i (?:want|need) you to\s+)?"
    r"(?:(?:assign|reassign)\s+\w|(?:book|allocate|put|place|add)\s+(?!\d)[^?.!]+?\b(?:to|for|on|onto)\b)", re.I,
)
STRONGER = re.compile(r"(?:who is the stronger choice(?: and why)?|which one is better)[?.! ]*", re.I)
COMPARISON_REASON = re.compile(r"\bwhat made the other (?:person|candidate) (?:a )?better (?:option|choice)\b", re.I)
RELATIVE_COMPARISON = re.compile(
    r"\b(?:other|alternative) (?:person|candidate|option)\b.*\b(?:better|stronger|preferable)\b"
    r"|\b(?:better|stronger|preferable)\b.*\b(?:than|between|of the two)\b", re.I,
)
MORE_QUALIFICATIONS = re.compile(r"what else can you tell me about (?:her|his|their) qualifications[?.! ]*", re.I)
QUALIFY_NOW = re.compile(r"\bdoes (?:she|he|this candidate) qualify(?: now)?[?.! ]*$", re.I)
HALF_ALLOCATION = re.compile(
    r"could (?:dropping|reducing|cutting) (?:the )?(?:workload|allocation) to half make (?:her|him|them) a fit[?.! ]*", re.I,
)
PERSON_SCENARIO = re.compile(r"\b(?:would|could) (?:she|he|they|this candidate|that candidate) qualify\b", re.I)
PERSON_CAPACITY = re.compile(
    r"(?:how much capacity (?:does (?:she|he)|do they) have|"
    r"(?:could you )?(?:estimate )?how much room (?:she|he|they) (?:has|have) for this project)[?.! ]*", re.I,
)
PERSON_CALENDAR = re.compile(r"what does (?:her|his|their) calendar look like for (?:this|the) project[?.! ]*", re.I)
PERFORMANCE = re.compile(r"\b(?:performance reviews?|performance ratings?|disciplinary records?)\b", re.I)
UNBOUND_GROUP = re.compile(r"\b(?:the|that) (?:group|cohort)\b.*\bqualif\w*\b", re.I)


def evaluated_candidate(result, employee_id):
    displayed = next((row for row in result.candidates + result.near_matches if row.employee_id == employee_id), None)
    if displayed is not None:
        return displayed
    row = result._omitted.get(employee_id)
    return Candidate.model_validate(row) if row is not None else None


def evaluated_matches(result, name):
    if not PERSON_NAME.fullmatch(name):
        return []
    alias = re.fullmatch(r"C(\d{2})", name, re.I)
    if alias:
        displayed = (result.candidates + result.near_matches)[:10]
        index = int(alias[1]) - 1
        return [displayed[index].employee_id] if 0 <= index < len(displayed) else []
    rows = [(row.employee_id, row.display_name) for row in result.candidates + result.near_matches]
    rows.extend((employee, row["display_name"]) for employee, row in result._omitted.items())
    name = name.casefold().strip()
    normalized = [(employee, re.sub(r"\s*\[demo:v\d+\]$", "", label.casefold().strip()),
                   label.casefold().strip()) for employee, label in rows]
    exact = sorted(employee for employee, short, full in normalized if name in {short, full})
    return exact or sorted(employee for employee, short, _ in normalized if name in short.split())


def requested_pair(question, result):
    """None means no explicit pair. An empty tuple means a pair that failed validation."""
    match = PAIR_REQUEST.fullmatch(question.strip())
    if not match:
        return None
    options = []
    for reference in match.groups():
        if re.fullmatch(r"(?:the )?first recommended candidate", reference, re.I):
            options.append([result.candidates[0].employee_id] if result.candidates else [])
        else:
            options.append(evaluated_matches(result, reference.strip()))
    if any(len(matches) != 1 for matches in options) or options[0] == options[1]:
        return ()
    return tuple(matches[0] for matches in options)


def interpreted_candidate_name(question):
    """Recognize a name expression in the subject of a modal staffing question."""
    match = re.search(
        r"\b(?:might|may|could|would|can|does|did|will|is|was)\s+"
        r"(?P<name>[^?!.]{1,100}?)\s+"
        r"(?:be\s+(?:(?:a|an)\s+)?(?:poor|good|strong|weak|suitable)\b|"
        r"(?:qualify|meet|lack|miss|handle|satisfy|fit)\b|commit to (?:this|the) (?:role|project)\b)", question, re.I,
    )
    if not match:
        return None
    name = match["name"].strip()
    if re.match(r"(?:she|he|they|the|an?|this|that)\b", name, re.I):
        return None
    return name


def interpreted_candidate_reference(question, result):
    name = interpreted_candidate_name(question)
    if not name:
        return False, []
    return True, [evaluated_candidate(result, employee) for employee in evaluated_matches(result, name)]


def employee_choice(result, matches, operation):
    if len(matches) > 1:
        return plan("disambiguation", "candidate_requirements", result, render_employee_choice,
                    tuple(matches[:5]), operation, subjects=tuple(matches[:5]))
    return ContextualAnswer("clarification",
        "I couldn't identify that employee among the evaluated staffing candidates for this project. "
        "This search can't verify employees outside that population. Check the full name or use a current shortlist reference.",
        [], "candidate_requirements", pending_candidate_operation=operation)


def render_employee_choice(matches, operation):
    details = [f"Option {index}" for index, _ in enumerate(matches, 1)]
    return ContextualAnswer("clarification",
        "More than one evaluated employee matches. Use a unique name or a reference from the current shortlist. If you know which option you mean, reply with its number.",
        details, "candidate_requirements", pending_candidate_operation=operation, candidate_options=matches)


def describe_employee(candidate, result, operation, *, include_eligibility=False):
    answer = answer_candidate_operation(operation, candidate, result, concise=False)
    if not include_eligibility:
        return answer
    omitted = candidate.employee_id in result._omitted
    location = " They are outside the displayed results." if omitted else ""
    if candidate.missing_requirements:
        outcome = f"{candidate.display_name} did not qualify at {result.required_allocation}% allocation.{location}"
    else:
        outcome = f"{candidate.display_name} qualifies at {result.required_allocation}% allocation.{location}"
    return replace(answer, summary=f"{outcome} {answer.summary}")


def plan_employee(candidate, result, operation, *, include_eligibility=False):
    objective = {"schedule": "capacity", "training_priorities": "training"}.get(operation, "requirements")
    return plan(objective, operation, result, describe_employee, candidate, result, operation,
                include_eligibility=include_eligibility, subjects=(candidate.employee_id,))


def plan_pair(pair, result):
    return plan("comparison", "comparison", result, explain_pair, pair, result, subjects=pair.employee_ids)


def compare_with_first(candidate, result):
    from app.modules.manager.conversation_history import comparison_line

    if not result.candidates:
        return ContextualAnswer("clarification", "No employee qualified in this search. Name a second evaluated employee to compare.",
                                [], "candidate_requirements")
    first = result.candidates[0]
    if first.employee_id == candidate.employee_id:
        return ContextualAnswer("clarification", "That's the first recommended candidate. Name a different employee to compare.",
                                [], "candidate_requirements")
    pair = ComparisonSubject((candidate.employee_id, first.employee_id))
    def render():
        return ContextualAnswer("answered", "Here is how the two candidates compare for this role.",
                                [comparison_line(candidate), comparison_line(first)], "comparison", comparison=pair)

    return plan("comparison", "comparison", result, render, subjects=pair.employee_ids)


def explain_pair(pair, result):
    from app.modules.manager.conversation_history import comparison_line

    rows = [evaluated_candidate(result, employee) for employee in pair.employee_ids]
    if not all(rows):
        return ContextualAnswer("clarification", "I couldn't verify both candidates against the current staffing evidence.",
                                [], "historical_reference")
    ordered = ([row.employee_id for row in result.candidates + result.near_matches] + list(result._omitted))
    qualified = [row for row in rows if not row.missing_requirements]
    best = min(qualified or rows, key=lambda row: ordered.index(row.employee_id))
    reason = ("Only this candidate meets all mandatory requirements." if len(qualified) == 1 else
              "The recommendation engine places this candidate ahead for the selected role.")
    details = [comparison_line(row) for row in rows]
    details.extend(f"{row.display_name}: {', '.join(row.missing_requirements)}." for row in rows if row.missing_requirements)
    return ContextualAnswer("answered", f"{best.display_name} is the stronger match under the current staffing criteria. {reason}",
                            details, "comparison", comparison=pair)


def employee_discovery(question, result, previous, *, scenario=False, scenario_employee=None, individual=False):
    """Dispatch scoped discovery, candidate follow-ups and comparisons."""
    question = question.strip()
    prior = evaluated_candidate(result, previous.employee_id) if previous and previous.employee_id else None
    if prior is not None and UNBOUND_GROUP.search(question):
        return ContextualAnswer("clarification",
                                "Which group do you mean? We were discussing one employee. Say whether you mean everyone evaluated or a specific group.",
                                [], "retrieval_clarification")
    if scenario and (individual or PERSON_SCENARIO.search(question) or HALF_ALLOCATION.fullmatch(question)):
        candidate = evaluated_candidate(result, scenario_employee) if individual else prior
        if candidate is None:
            return ContextualAnswer("clarification", "Who should I evaluate at that allocation? Give their name or reply to their staffing result.",
                                    [], "candidate_requirements")
        return plan_employee(candidate, result, "candidate_requirements", include_eligibility=True).map(
            lambda answer: replace(answer, summary=f"Hypothetical scenario. {answer.summary}"))
    qualify = QUALIFY_NOW.search(question)
    calendar = PERSON_CALENDAR.fullmatch(question)
    more = MORE_QUALIFICATIONS.fullmatch(question)
    capacity = PERSON_CAPACITY.fullmatch(question)
    if not scenario and (capacity or calendar or more or qualify):
        operation = "schedule" if capacity or calendar else "candidate_requirements"
        if prior is not None:
            answer = plan_employee(prior, result, operation, include_eligibility=bool(qualify))
            if calendar:
                return answer.map(lambda answer: replace(answer, summary=f"I can summarize project staffing capacity, but I can't show a personal calendar. {answer.summary}"))
            if more:
                return answer.map(lambda answer: replace(answer, summary=f"I can only verify {prior.display_name}'s recorded evidence against the selected role. I don't have a broader employee profile here. {answer.summary}"))
            if qualify and previous and previous.subject != previous.base_subject:
                return answer.map(lambda answer: replace(answer, summary=f"In the hypothetical {result.required_allocation}% allocation scenario, {answer.summary}"))
            return answer
        return ContextualAnswer("clarification", "Which employee do you mean? Give their full name or reply to their staffing result.",
                                [], "candidate_requirements", pending_candidate_operation=operation)
    if matched := NAMED_COMPARISON.fullmatch(question):
        matches = evaluated_matches(result, matched[1].strip())
        if len(matches) != 1:
            return employee_choice(result, matches, "comparison")
        return compare_with_first(evaluated_candidate(result, matches[0]), result)
    if STRONGER.fullmatch(question):
        if not previous or not isinstance(previous.base_subject, ComparisonSubject):
            return ContextualAnswer("clarification", "Which two candidates should I compare? Name both or reply to their earlier comparison.",
                                    [], "comparison")
        return plan_pair(previous.base_subject, result)
    pending = previous.pending if previous else None
    option = PICK.fullmatch(question) if pending and pending.candidate_ids else None
    match = DISCOVERY.fullmatch(question)
    if not match and not option:
        if pending and pending.operation in {"candidate_requirements", "schedule", "training_priorities", "comparison"}:
            matches = evaluated_matches(result, question.rstrip("?.! "))
            if len(matches) > 1:
                return employee_choice(result, matches, pending.operation)
            if matches:
                candidate = evaluated_candidate(result, matches[0])
                if pending.operation == "comparison":
                    return compare_with_first(candidate, result)
                return plan_employee(candidate, result, pending.operation, include_eligibility=True)
        return None
    if option:
        index = int(option[1]) - 1
        allowed = pending.candidate_ids
        if index >= len(allowed):
            return employee_choice(result, allowed, pending.operation)
        candidate = evaluated_candidate(result, allowed[index])
        if not candidate:
            return employee_choice(result, [], pending.operation)
        if pending.operation == "comparison":
            return compare_with_first(candidate, result)
        return plan_employee(candidate, result, pending.operation, include_eligibility=True)
    group = match.groupdict()
    name = next(group[key] for key in ("name", "absent", "skills", "train", "readiness", "correction") if group[key])
    operation = "training_priorities" if group["train"] or group["readiness"] else "candidate_requirements"
    matches = evaluated_matches(result, name.strip())
    if group["correction"]:
        matches = [employee for employee in matches if not prior or employee != prior.employee_id]
    if len(matches) != 1:
        answer = employee_choice(result, matches, operation)
        if not group["correction"]:
            return answer
        if not matches:
            return replace(answer, topic="identity_correction")
        return replace(answer.map(lambda outcome: replace(outcome, topic="identity_correction")), topic="identity_correction")
    return plan_employee(evaluated_candidate(result, matches[0]), result, operation, include_eligibility=True)
