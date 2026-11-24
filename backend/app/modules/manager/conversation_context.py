"""Resolve follow-ups against verified shortlist and aggregate evidence."""
from dataclasses import dataclass
import re
from typing import Literal
from uuid import UUID

from app.modules.manager.execution_validation import NEGATED_TRAINING, plan

Claim = Literal["eligibility_count", "mandatory_gap", "other_blockers", "candidate_requirements", "schedule"]
CandidateOperation = Literal["candidate_requirements", "schedule", "training_priorities"]


@dataclass(frozen=True)
class WorkforceSubject:
    pass


@dataclass(frozen=True)
class CandidateSubject:
    employee_id: int


@dataclass(frozen=True)
class ComparisonSubject:
    employee_ids: tuple[int, ...]


@dataclass(frozen=True)
class GapSubject:
    skill_id: int


BaseSubject = WorkforceSubject | CandidateSubject | ComparisonSubject | GapSubject


@dataclass(frozen=True)
class ScenarioSubject:
    allocation: int
    subject: BaseSubject


@dataclass(frozen=True)
class PendingQuestion:
    operation: CandidateOperation | Literal["comparison", "scenario", "workforce_blockers"]
    message_ids: tuple[UUID, ...] = ()
    position: int | None = None
    candidate_ids: tuple[int, ...] = ()


@dataclass(frozen=True)
class AnalyticalContext:
    intent: str
    scope: Literal["workforce", "candidate"]
    topic: str
    evidence_identity: tuple[int, str, str]
    subject: BaseSubject | ScenarioSubject = WorkforceSubject()
    claims: tuple[Claim, ...] = ()
    pending: PendingQuestion | None = None
    source_message_id: UUID | None = None
    source_conversation_id: UUID | None = None

    @property
    def base_subject(self) -> BaseSubject:
        return self.subject.subject if isinstance(self.subject, ScenarioSubject) else self.subject

    @property
    def employee_id(self) -> int | None:
        return self.base_subject.employee_id if isinstance(self.base_subject, CandidateSubject) else None

    @property
    def skill_id(self) -> int | None:
        return self.base_subject.skill_id if isinstance(self.base_subject, GapSubject) else None

    @property
    def pending_candidate_operation(self) -> CandidateOperation | None:
        if self.pending and self.pending.operation in {"candidate_requirements", "schedule", "training_priorities"}:
            return self.pending.operation
        return None


@dataclass(frozen=True)
class ContextualAnswer:
    status: Literal["answered", "clarification"]
    summary: str
    details: list[str]
    topic: str
    employee_id: int | None = None
    skill_id: int | None = None
    pending_candidate_operation: CandidateOperation | Literal["comparison"] | None = None
    comparison: ComparisonSubject | None = None
    candidate_options: tuple[int, ...] = ()


SIMPLIFY = re.compile(r"\b(simplif\w*|in plain language|more simply|in simpler (?:terms|words))\b", re.I)
GAP_ORDER = re.compile(r"\b(next|subsequent|following|previous|prior|before|after|first|second|third|fourth|fifth|\d{1,3}(?:st|nd|rd|th))\b", re.I)
ORDINALS = {"first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5}
PERSON_QUESTION = re.compile(
    r"\b(?:does|did)\s+([^?.!]+?)\s+(?:have|match|meet|miss|lack|know|qualify)\b"
    r"|\b(?:is|was)\s+([^?.!]+?)\s+(?:missing|lacking|eligible|a near match)\b"
    r"|\b(?:whether|if)\s+([^?.!]+?)\s+qualifies\b",
    re.I,
)
CONDITIONAL_PERSON = re.compile(
    r"\b(?:would|could)(?:n['’]t)?\s+([^?.!]+?)\s+(?:work out|be a (?:good|poor) fit)\b", re.I,
)
POSSESSIVE_PERSON = re.compile(r"\b(?:for|about|explain|summarize|assess|describe|outline|show(?: me)?)\s+([^?.!]+?)['’]s\s+"
                               r"(?:role\s+)?(?:skills?|gaps?|matches?|qualifications?)\b", re.I)
SKILLS_PERSON = re.compile(r"\bskills?\s+([^?.!]+?)\s+(?:has|meets|matches|lacks)\b", re.I)
GAP_PERSON = re.compile(r"\b(?:missing|unmet) with ([^?.!]+?)(?=\s+for (?:the|this) (?:project|role)\b|[?.!]|$)", re.I)
TRAINING_PERSON = re.compile(r"\b(?:should|could|can|does)\s+([^?.!]+?)\s+(?:need to\s+)?"
                             r"(?:train|learn|upskill|practice)\b", re.I)
SCHEDULE_PERSON = re.compile(r"\b(?:for|about|is|show(?: me)?)\s+([^?.!]+?)['\u2019]s\s+"
                             r"(?:schedul\w*|capacity|availability|conflicts?|leave)\b", re.I)
READINESS_PERSON = re.compile(r"\b(?:role[- ]readiness (?:brief|check)|readiness (?:brief|check)) "
                              r"(?:for|on) ([^?.!]+?)(?=\s+focused on capacity[?.! ]*$|[?.!]|$)", re.I)
PRONOUN = re.compile(r"^(?:it|they|them|he|him|she|her|this|that|the)\b", re.I)
CANDIDATE_INTENT = re.compile(r"\b(?:skills?|match(?:es)?|meet(?:s)?|miss(?:es|ing)?|lack(?:s|ing)?|"
                              r"qualif\w*|requirements?|know(?:s)?)\b", re.I)
REQUIREMENTS_REQUEST = re.compile(
    r"(?:^|[?!.])\s*(?:(?:and|so)\s+)?(?:what|which|how (?:well|closely)|does|did|is|was|might|may|assess|explain|show|"
    r"why\b[^?!.]*\b(?:fit|match\w*|qualif\w*|eligib\w*|miss\w*|lack\w*)|"
    r"(?:can|could|would)(?:n['\u2019]t)? (?:you (?:check|explain|show|outline|describe|summarize|assess|walk me through|tell me)|(?!(?:you|we)\b)\S+))\b", re.I,
)
PERSON_ANAPHOR = re.compile(r"\b(?:she|her|he|him|his|they|them|their|this candidate|that candidate)\b", re.I)
TRAINING = re.compile(r"\b(?:train(?:ing)?|upskill\w*|learn|practice|develop)\b", re.I)
CANDIDATE_SCHEDULE = re.compile(r"\b(?:capacity|availability|schedul\w*|allocation)\b", re.I)
CAPACITY_LANGUAGE = re.compile(
    r"\b(?:workload|bandwidth|calendar|work(?:ing)? window)\b|"
    r"\b(?:time|room)\b.*\b(?:spare|staff|project|assignment)\b|\bcommit to (?:this|the) (?:role|project)\b",
    re.I,
)
NAME_REPAIR = re.compile(r"^(?:i mean|i meant|the candidate is|what about|how about)\s+", re.I)


def candidate_requirements_requested(question):
    return bool(CONDITIONAL_PERSON.search(question) or (
        REQUIREMENTS_REQUEST.search(question)
        and (CANDIDATE_INTENT.search(question) or re.search(r"\b(?:fit|eligib\w*|qualifications?)\b", question, re.I))
    ))


def ranked_gaps(result):
    diagnostics = result.eligibility_diagnostics
    if not diagnostics:
        return []
    return list(zip(diagnostics.mandatory_skill_gap_ids, diagnostics.mandatory_skill_gaps))


def response_claims(topic, employee_id, skill_id):
    claims: list[Claim] = []
    if topic == "eligibility_count":
        claims.append("eligibility_count")
    if topic == "mandatory_skill_gaps" and skill_id is not None:
        claims.append("mandatory_gap")
    if topic == "other_blockers":
        claims.append("other_blockers")
    if employee_id is not None and topic in {"candidate_requirements", "eligibility", "training_priorities"}:
        claims.append("candidate_requirements")
    if topic in {"schedule", "schedule_pool", "scenario"}:
        claims.append("schedule")
    return tuple(claims)


OTHER_BLOCKERS = re.compile(
    r"\b(?:(?:an)?other|remaining|non[- ]skill)\s+(?:requirements?|blockers?|reasons?|gaps?)\b"
    r"|\bwhich requirements?\b.*\b(?:did you mean|were unmet)\b"
    r"|\b(?:those|these|they)\b.*\b(?:still ineligible|not eligible|didn['’]t qualify)\b", re.I,
)
EXPLAIN_PART = re.compile(
    r"(?:can|could) you (?:(?:explain|clarify) (?:that|this) (?:part|point)|elaborate(?: on (?:that|this))?"
    r"|unpack (?:what you meant|your point))[?.! ]*",
    re.I,
)
CLAIM_POINT = re.compile(r"\b(first|second|third|fourth|fifth) (?:point|claim)\b", re.I)
SCHEDULE_CLAIM = re.compile(r"\b(?:the|that|this) (?:schedul\w*|availability|allocation) "
                            r"(?:issue|problem|constraint|blocker)\b", re.I)
CLAIM_LABELS = {
    "eligibility_count": "how many employees qualified",
    "mandatory_gap": "the mandatory skill gap",
    "other_blockers": "other requirements employees missed",
    "candidate_requirements": "the candidate’s role requirements",
    "schedule": "the scheduling or allocation constraint",
}
COHORT = re.compile(
    r"\b(?:those|these|that group of|the group of) "
    r"(\d{1,6}|zero|one|two|three|four|five|six|seven|eight|nine|ten|"
    r"eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|twenty)\b", re.I,
)
CONTRAST = re.compile(r"\b(?:besides|apart from|other than)\b", re.I)
PRIOR_POINT = re.compile(r"\b(?:that|this|the) (?:skills?|availability|eligibility|requirements?) "
                         r"(?:issue|problem|constraint|blocker|point)\b", re.I)
GROUP_ELIGIBILITY = re.compile(
    r"\b(?:they|them)\b.*\b(?:make the cut|qualify\w*|rejected|ineligible)\b", re.I,
)
SMALL_COUNTS = "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen twenty".split()


def claim_followup(question):
    return any(pattern.search(question) for pattern in (
        CLAIM_POINT, COHORT, CONTRAST, SCHEDULE_CLAIM, PRIOR_POINT,
    ))


def cohort_claim_options(question, result, previous):
    """Disambiguate an explicit cohort size using verified counts, without sending them."""
    match = COHORT.search(question)
    if not match or not previous or not previous.claims:
        return None
    token = match.group(1).lower()
    count = int(token) if token.isdigit() else SMALL_COUNTS.index(token)
    diagnostics = result.eligibility_diagnostics
    counts = {
        "eligibility_count": result.eligible_count,
        "mandatory_gap": next((gap_count for skill_id, (_, gap_count) in ranked_gaps(result)
                               if skill_id == previous.skill_id), None),
        "other_blockers": diagnostics.skills_met_but_blocked if diagnostics else None,
    }
    matches = tuple(claim for claim in previous.claims if counts.get(claim) == count)
    return matches if len(matches) == 1 else ()


def clarify_claim(previous):
    choices = [CLAIM_LABELS[claim] for claim in previous.claims] if previous else []
    summary = ("Which point should I explain? You can ask about " + "; ".join(choices) + "."
               if len(choices) > 1 else "Which point should I explain? Name the staffing requirement or result you mean.")
    return ContextualAnswer("clarification", summary, [], "claim_reference")


def claim_answer(question, result, previous):
    if previous is None:
        return None
    other = OTHER_BLOCKERS.search(question)
    explain = EXPLAIN_PART.fullmatch(question.strip())
    if re.match(r"\s*what about\b", question, re.I):
        options = cohort_claim_options(question, result, previous)
        if options is not None:
            return plan_claim(options[0], result, previous) if options else clarify_claim(previous)
    if "other_blockers" in previous.claims and other:
        options = cohort_claim_options(question, result, previous)
        if options is not None:
            return plan_claim(options[0], result, previous) if options else clarify_claim(previous)
        return plan_claim("other_blockers", result, previous)
    if (len(previous.claims) > 1 and GROUP_ELIGIBILITY.search(question)
            and not claim_followup(question)):
        return clarify_claim(previous)
    if explain and previous.claims:
        if len(previous.claims) != 1:
            return clarify_claim(previous)
        return plan_claim(previous.claims[0], result, previous)
    return None


CAPACITY_FLAGS = frozenset({
    "Unknown overlapping assignment dates, status or allocation",
    "Existing allocations exceed 100%",
    "Project has no working days under the weekday calendar",
    "Availability declaration is missing",
    "Availability declaration is older than seven days; refresh before staffing",
    "Availability needs confirmation",
    "Declared availability starts after the project",
})


def scheduling_caveat(warnings):
    return " Scheduling caveat: " + ". ".join(warning.rstrip(".") for warning in warnings) + "." if warnings else ""


def capacity_answer(candidate, result):
    warnings = list(dict.fromkeys([
        *candidate.scheduling_warnings,
        *(flag for flag in candidate.data_quality_flags + candidate.missing_requirements if flag in CAPACITY_FLAGS),
    ]))
    summary = (f"{candidate.display_name} had {candidate.availability.minimum_percent:g}% calculated minimum "
               f"available capacity. The selected staffing search requires {result.required_allocation}% allocation."
               + scheduling_caveat(warnings))
    return ContextualAnswer("answered", summary, warnings, "schedule", employee_id=candidate.employee_id)


def resolve_claim(claim: Claim, result, previous):
    if previous is None or claim not in previous.claims:
        return clarify_claim(previous)
    if claim == "other_blockers":
        diagnostics = result.eligibility_diagnostics
        categories = diagnostics.blockers_when_skills_met if diagnostics else {}
        if not categories:
            summary = ("The earlier count refers to employees who met every mandatory skill. "
                       "The current evidence does not identify which other requirements they missed.")
            return ContextualAnswer("answered", summary, [], "other_blockers", skill_id=previous.skill_id)
        count = diagnostics.skills_met_but_blocked
        summary = (f"Among the {count} who met every mandatory skill, the recorded blockers were "
                   + ", ".join(f"{name} ({affected})" for name, affected in
                               sorted(categories.items(), key=lambda item: (-item[1], item[0]))) + ".")
        return ContextualAnswer("answered", summary, ["An employee can appear in more than one category."],
                                "other_blockers", skill_id=previous.skill_id)
    from app.modules.manager.retrieval import evaluated_candidate

    candidate = evaluated_candidate(result, previous.employee_id)
    if claim == "candidate_requirements":
        return candidate_answer(candidate, concise=True) if candidate else clarify_claim(previous)
    if claim == "schedule":
        if candidate:
            return capacity_answer(candidate, result)
        if previous.employee_id is not None:
            return clarify_claim(previous)
        if previous.topic == "schedule_pool" and result.eligibility_diagnostics:
            count = result.eligibility_diagnostics.blockers.get("allocation capacity", 0)
            summary = (f"At {result.required_allocation}% allocation, {count} fell below the required "
                       "capacity on at least one working day.")
        else:
            summary = f"At {result.required_allocation}% required allocation, {result.eligible_count} qualified."
        return ContextualAnswer("answered", summary, [], previous.topic)
    if claim == "mandatory_gap":
        if not any(skill_id == previous.skill_id for skill_id, _ in ranked_gaps(result)):
            return clarify_claim(previous)
        return gap_answer("", result, previous, concise=True)
    return ContextualAnswer("answered", f"{result.eligible_count} of {result.evaluated_count} evaluated employees "
                            "met every mandatory requirement.", [], "eligibility_count")


def candidate_references(question, result):
    """Return whether a person was referenced and the matching authorized candidates."""
    from app.modules.manager.retrieval import evaluated_candidate, evaluated_matches, interpreted_candidate_name

    candidates = result.candidates + result.near_matches
    aliases = re.findall(r"\bC(\d{2,})\b", question, flags=re.I)
    indexes = dict.fromkeys(int(alias) - 1 for alias in aliases)
    if any(index < 0 or index >= len(candidates[:10]) for index in indexes):
        return True, []
    matches = list(PERSON_QUESTION.finditer(question))
    names = [next(group for group in match.groups() if group is not None) for match in matches]
    names.extend(POSSESSIVE_PERSON.findall(question))
    names.extend(SKILLS_PERSON.findall(question))
    names.extend(GAP_PERSON.findall(question))
    names.extend(TRAINING_PERSON.findall(question))
    names.extend(SCHEDULE_PERSON.findall(question))
    names.extend(READINESS_PERSON.findall(question))
    names.extend(CONDITIONAL_PERSON.findall(question))
    names = [name.strip() for name in names if not PRONOUN.match(name.strip())]
    if aliases and not names and (modal_name := interpreted_candidate_name(question)):
        names.append(modal_name)
    resolved = {candidates[index].employee_id: candidates[index] for index in indexes}
    for name in names:
        exact = evaluated_matches(result, name)
        references = [exact] if exact else [
            evaluated_matches(result, part.strip()) for part in re.split(r"\s+(?:and|or)\s+|,\s*", name, flags=re.I)
        ]
        for matches in references:
            if len(matches) != 1:
                # A choice for one ambiguous name cannot stand in for a compound subject.
                return True, [] if resolved or len(references) > 1 else [
                    evaluated_candidate(result, employee) for employee in matches
                ]
            resolved[matches[0]] = evaluated_candidate(result, matches[0])
    return bool(aliases or names), list(resolved.values())


def match_candidate_name(name, candidates):
    name = name.casefold().strip()
    normalized = [(row, re.sub(r"\s*\[demo:v\d+\]$", "", row.display_name.casefold().strip()))
                  for row in candidates]
    exact = [row for row, label in normalized if name in {label, row.display_name.casefold().strip()}]
    return exact or [row for row, label in normalized if name in label.split()]


def clarify_candidate(result, matches, operation: CandidateOperation):
    if len(matches) > 1:
        return plan("disambiguation", "candidate_requirements", result,
                    render_candidate_choices, matches[:5], operation,
                    subjects=tuple(row.employee_id for row in matches[:5]))
    return render_candidate_choices(matches, operation)


def render_candidate_choices(matches, operation: CandidateOperation):
    summary = "Which candidate do you mean? Use a unique shortlist name or candidate reference."
    if len(matches) > 1:
        summary += " More than one candidate matches."
    return ContextualAnswer("clarification", summary, [], "candidate_requirements",
                            pending_candidate_operation=operation,
                            candidate_options=tuple(row.employee_id for row in matches[:5]))


def training_answer(candidate):
    from app.modules.manager.recommendations import LEVEL

    priorities, details = [], []
    for skill in candidate.matched_skills:
        if skill.priority != "mandatory" or skill.meets_requirement:
            continue
        actual = LEVEL.get(skill.actual_proficiency)
        target = LEVEL.get(skill.required_proficiency)
        if target is not None and (actual is None or actual < target):
            priorities.append(f"{skill.name} at {skill.required_proficiency} level")
            if actual is None:
                details.append(f"{skill.name}: recorded proficiency is unknown. SkillPool cannot verify this target.")
            else:
                details.append(f"{skill.name}: recorded {skill.actual_proficiency}, below the {skill.required_proficiency} target.")
        if skill.minimum_years is not None and (skill.years_experience is None or skill.years_experience < skill.minimum_years):
            recorded = f"{skill.years_experience:g} years recorded" if skill.years_experience is not None else "experience unrecorded"
            details.append(f"{skill.name}: requires at least {skill.minimum_years:g} years of experience ({recorded}).")
    summary = (f"Training priorities for {candidate.display_name} in this role: {', '.join(priorities)}."
               if priorities else f"No unmet proficiency targets were identified in the recorded mandatory role skills for {candidate.display_name}.")
    details.extend(gap for gap in candidate.missing_requirements if not gap.startswith("Mandatory skill gap:"))
    summary += " Meeting the skill targets alone does not guarantee project eligibility."
    return ContextualAnswer("answered", summary, details, "training_priorities", employee_id=candidate.employee_id)


def answer_candidate_operation(operation, candidate, result, concise=False):
    if operation == "schedule":
        return capacity_answer(candidate, result)
    if operation == "training_priorities":
        return training_answer(candidate)
    return candidate_answer(candidate, concise)


def plan_candidate(operation, candidate, result, concise=False):
    return plan({"schedule": "capacity", "training_priorities": "training"}.get(operation, "requirements"),
                operation, result, answer_candidate_operation, operation, candidate, result, concise,
                subjects=(candidate.employee_id,))


def plan_claim(claim, result, previous):
    subjects = (previous.employee_id,) if previous.employee_id is not None else ()
    cohort = ("mandatory_skills_met" if claim == "other_blockers" else "evaluated_pool") if not subjects else None
    return plan("claim", previous.topic, result, resolve_claim, claim, result, previous,
                subjects=subjects, cohort=cohort)


def plan_gap(question, result, previous, concise=False):
    return plan("blockers", "mandatory_skill_gaps", result, gap_answer, question, result, previous, concise,
                cohort="evaluated_pool")


def candidate_continuation(question, result, previous, pending, concise):
    from app.modules.manager.retrieval import evaluated_candidate, evaluated_matches

    if READINESS_PERSON.search(question):
        return None
    referenced, matches = candidate_references(question, result)
    pronoun = PERSON_ANAPHOR.search(question)
    repair = NAME_REPAIR.search(question.strip())
    name = NAME_REPAIR.sub("", question.strip()).rstrip("?.! ")
    name = re.sub(r"\s+bruh$", "", name, flags=re.I)
    if repair and re.search(r"\bC\d{2,}\b", name, re.I) and not re.fullmatch(r"C\d{2,}", name, re.I):
        return clarify_candidate(result, matches, pending or "candidate_requirements")
    bare_reference = not referenced and not pronoun and bool(re.fullmatch(r"[\w \-’'\[\]:]{1,100}", name))
    if bare_reference:
        matches = [evaluated_candidate(result, employee) for employee in evaluated_matches(result, name)]
        referenced = bool(matches) or bool(repair and repair[0].casefold().startswith("i "))
    candidate_context = previous and previous.scope == "candidate" and previous.employee_id is not None
    if TRAINING.search(NEGATED_TRAINING.sub("", question)) and (referenced or pronoun):
        operation = "training_priorities"
    elif CANDIDATE_SCHEDULE.search(question) and (referenced or pronoun):
        operation = "schedule"
    elif CONDITIONAL_PERSON.search(question) or (CANDIDATE_INTENT.search(question) and candidate_requirements_requested(question)):
        operation = "candidate_requirements"
    elif repair or bare_reference:
        operation = pending or (previous.topic if candidate_context and previous.topic in {"schedule", "training_priorities"}
                                else "candidate_requirements")
    else:
        return None
    if referenced:
        if len(matches) == 1:
            return plan_candidate(operation, matches[0], result, concise)
        return clarify_candidate(result, matches, operation)
    if pronoun and (pending or candidate_context or operation == "training_priorities"):
        candidate = evaluated_candidate(result, previous.employee_id) if candidate_context else None
        if candidate and not pending:
            return plan_candidate(operation, candidate, result, concise)
        return clarify_candidate(result, [], pending or operation)
    if pending and bare_reference and not CANDIDATE_INTENT.search(question):
        # Preserve operation across explicit but unresolved name corrections.
        if repair:
            return clarify_candidate(result, [], pending)
    return None
def candidate_answer(candidate, concise=False):
    # The engine already checks the role's minimum proficiency and experience.
    met = [item.name for item in candidate.matched_skills if item.meets_requirement]
    unmet = [item for item in candidate.matched_skills if not item.meets_requirement]
    other_gaps = [gap for gap in candidate.missing_requirements if not gap.startswith("Mandatory skill gap:")]
    if concise:
        required = [item.name for item in unmet if item.priority == "mandatory"]
        preferred = [item.name for item in unmet if item.priority != "mandatory"]
        summary = f"For this role, {candidate.display_name} "
        summary += f"meets {', '.join(met)}." if met else "has no verified skill matches."
        if required:
            summary += " Required skills still unmet: " + ", ".join(required) + "."
        if preferred:
            summary += " Preferred skills still unmet: " + ", ".join(preferred) + "."
        if other_gaps:
            summary += " Other requirements are unmet too."
        return ContextualAnswer("answered", summary, other_gaps, "candidate_requirements", employee_id=candidate.employee_id)
    missing = [f"{item.name} ({'required' if item.priority == 'mandatory' else 'preferred'}, "
               f"target {item.required_proficiency}, recorded {item.actual_proficiency or 'unknown'}"
               + (f", minimum {item.minimum_years:g} years, "
                  + (f"recorded {item.years_experience:g} years" if item.years_experience is not None else "experience unrecorded")
                  if item.minimum_years is not None else "") + ")"
               for item in unmet]
    summary = f"For this staffing role, {candidate.display_name} "
    summary += f"meets {', '.join(met)}." if met else "has no verified matches among the recorded role skill targets."
    if missing:
        summary += " Unmet skill targets: " + ", ".join(missing) + "."
    if other_gaps:
        summary += " Other hard gaps: " + "; ".join(other_gaps) + "."
    if not missing and not other_gaps:
        summary += " No eligibility gaps were recorded."
    return ContextualAnswer("answered", summary, [], "candidate_requirements", employee_id=candidate.employee_id)


def gap_answer(question, result, previous, concise=False):
    gaps = ranked_gaps(result)
    if not gaps:
        return ContextualAnswer("answered", "No mandatory skill gaps were recorded in the evaluated workforce.", [], "mandatory_skill_gaps")
    order = GAP_ORDER.search(question)
    named = [i for i, (_, (name, _)) in enumerate(gaps)
             if re.search(r"(?<!\w)" + re.escape(name) + r"(?!\w)", question, re.I)]
    if len(named) > 1:
        return ContextualAnswer("clarification", "Which mandatory skill should I start from?", [], "mandatory_skill_gaps")
    anchor = named[0] if named else next((i for i, (skill_id, _) in enumerate(gaps)
                                        if previous and skill_id == previous.skill_id), None)
    word = order.group().lower() if order else ""
    named_after = re.search(r"\b(?:after|before)\s+([^?.!]+)", question, re.I)
    if named_after and not named and not PRONOUN.match(named_after.group(1)):
        return ContextualAnswer("clarification", "That skill is outside the current mandatory gap list. Which listed skill do you mean?",
                                [], "mandatory_skill_gaps", skill_id=previous.skill_id if previous else None)
    if word in ORDINALS or word[:1].isdigit():
        index = (ORDINALS[word] if word in ORDINALS else int(word[:-2])) - 1
    elif word:
        if anchor is None:
            return ContextualAnswer("clarification", "Which mandatory skill should I start from?", [], "mandatory_skill_gaps")
        index = anchor + (-1 if word in {"previous", "prior", "before"} else 1)
    else:
        index = anchor if anchor is not None else 0
    if not 0 <= index < len(gaps):
        message = ("There is no subsequent mandatory skill gap in the evaluated workforce."
                   if index >= len(gaps) and word in {"next", "subsequent", "following", "after"}
                   else "There is no mandatory skill gap at that position in the evaluated workforce.")
        return ContextualAnswer("answered", message,
                                [], "mandatory_skill_gaps", skill_id=gaps[anchor][0] if anchor is not None else None)
    skill_id, (name, count) = gaps[index]
    tied_skills = [other_name for other_id, (other_name, other_count) in gaps
                   if other_id != skill_id and other_count == count]
    if concise:
        summary = f"{count} {'employee does' if count == 1 else 'employees do'} not meet the {name} requirement."
        if tied_skills:
            summary += f" The same number fell short on {', '.join(tied_skills)}."
        return ContextualAnswer("answered", summary, [], "mandatory_skill_gaps", skill_id=skill_id)
    summary = (f"{name} is #{index + 1} in the mandatory skill gap list. "
               f"{count} {'employee fell' if count == 1 else 'employees fell'} short of the requirement "
               "across the evaluated workforce.")
    if tied_skills:
        summary += " This count is tied with another skill. The list orders ties by skill ID."
    return ContextualAnswer("answered", summary, [], "mandatory_skill_gaps", skill_id=skill_id)


def contextual_answer(question, result, previous, pending=None):
    concise = bool(SIMPLIFY.search(question))
    order = GAP_ORDER.search(question)
    previous_gap_topic = previous and (previous.topic == "mandatory_skill_gaps" or "mandatory_gap" in previous.claims)
    explicit_gap_topic = re.search(r"\b(?:mandatory|most common|workforce|overall|pool)\b", question, re.I)
    gap_language = re.search(r"\b(?:skills?|gaps?|employees|candidates)\b", question, re.I)
    new_topic = re.search(r"\b(?:schedul\w*|capacity|availability|conflicts?|leave|compare|comparison|closest|rank)\b",
                          question, re.I)
    named_gap = any(re.search(r"(?<!\w)" + re.escape(name) + r"(?!\w)", question, re.I)
                    for _, (name, _) in ranked_gaps(result)) if order or previous_gap_topic else False
    candidate_request = CANDIDATE_INTENT.search(question) and candidate_requirements_requested(question)
    candidate = candidate_continuation(question, result, previous, pending, concise)
    if candidate:
        return candidate
    if previous and previous.claims and claim_followup(question):
        return claim_answer(question, result, previous)
    # Action-seeking questions about what to do next do not navigate the gap list.
    action_request = re.search(r"\b(?:what|where) should (?:i|we)\b", question, re.I)
    if order and (named_gap or (explicit_gap_topic and gap_language)
                  or (previous_gap_topic and not new_topic and not action_request)):
        return plan_gap(question, result, previous, concise)
    if previous_gap_topic and named_gap and not new_topic:
        return plan_gap(question, result, previous, concise)
    if explicit_gap_topic and gap_language and not new_topic:
        return plan_gap(question, result, None, concise)
    if not new_topic:
        claim = claim_answer(question, result, previous)
        if claim:
            return claim
    candidate_followup = re.search(r"\b(?:they|he|she|this candidate|that candidate)\b", question, re.I) and candidate_request
    short_followup = re.fullmatch(r"(?:and )?what about (?:her|him|them)[?.! ]*", question.strip(), re.I)
    if previous and not new_topic and (concise or candidate_followup or short_followup):
        if previous.scope == "candidate":
            candidate = next((person for person in result.candidates + result.near_matches
                              if person.employee_id == previous.employee_id), None)
            if candidate:
                return plan_candidate("candidate_requirements", candidate, result, concise)
            return ContextualAnswer("clarification", "That candidate is outside the current shortlist. Choose a candidate from the current results.",
                                    [], "candidate_requirements")
        if previous_gap_topic and not short_followup:
            return plan_gap(question, result, previous, concise)
    return None
