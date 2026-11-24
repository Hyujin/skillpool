"""Resolve an explicit callback over the conversation's bounded, verified turns."""
from dataclasses import dataclass
import re
from typing import Protocol
from uuid import UUID

from app.modules.manager.conversation_context import (
    AnalyticalContext, CandidateSubject, ComparisonSubject, ContextualAnswer,
    PendingQuestion, ScenarioSubject,
    plan_candidate, candidate_references,
)
from app.modules.manager.retrieval import COMPARISON_REASON, PAIR_REQUEST, evaluated_candidate, plan_pair

from app.modules.manager.execution_validation import HISTORICAL_SCENARIO, THRESHOLD, analyze_question, named_reference_text, plan

class TurnReference(Protocol):
    @property
    def conversation_id(self) -> UUID: ...
    @property
    def message_id(self) -> UUID: ...
    @property
    def context(self) -> AnalyticalContext: ...
    @property
    def status(self) -> str: ...
    @property
    def scenario_allocation(self) -> int | None: ...


@dataclass(frozen=True)
class HistoryAnchor:
    conversation_id: UUID
    message_id: UUID
    status: str
    context: AnalyticalContext

    @property
    def scenario_allocation(self):
        subject = self.context.subject
        return subject.allocation if isinstance(subject, ScenarioSubject) else None


COMPARATIVE_REQUEST = re.compile(r"\b(?:compare|compared|comparing|versus|vs|relative to|between)\b|"
                                 r"\bthan\s+(?!half\b)(?=[^\d.+\-\s])", re.I)
PAIR = re.compile(r"\b(?:compar\w*|review)\b.*\b(?:those two|the same (?:pair|two)|that comparison)\b", re.I)
EARLIER_COMPARISON = re.compile(r"\b(?:earlier|previous|prior) (?:comparison|candidate pair)\b", re.I)
EARLIER_CANDIDATE = re.compile(r"\b(?:earlier|previous) (?:candidate|person)\b", re.I)
EARLIER_BLOCKERS = re.compile(r"\b(?:earlier|previous) (?:workforce |eligibility )?blockers\b", re.I)
CHOICE = re.compile(r"(?:the\s+)?(?:option\s+)?(\d{1,2}|first|second|third|fourth|fifth)(?:\s+(?:comparison|scenario))?[?.! ]*", re.I)


@dataclass(frozen=True)
class HistoryResolution:
    request: PendingQuestion
    source: TurnReference | None = None
    choices: tuple[TurnReference, ...] = ()
    clarification: str | None = None


def resolve_history(question, turns, baseline_identity, *, explicit=None, pending=None, result=None, contract=None):
    """Select one source, or return ordered choices. No staffing facts are read here."""
    contract = contract or analyze_question(question)
    position = contract.ordinals[0] if contract.ordinals else None
    choice = CHOICE.fullmatch(question.strip()) if pending and pending.message_ids else None
    operation = "training_priorities" if "training" in contract.objectives else (
        "schedule" if "capacity" in contract.objectives else "candidate_requirements"
    )
    comparative_position = position is not None and COMPARATIVE_REQUEST.search(THRESHOLD.sub("", question))
    if choice:
        request = pending
    elif position is not None:
        if position > 1:
            return HistoryResolution(PendingQuestion(operation), clarification="This comparison has two candidates. Which one do you mean?")
        request = PendingQuestion(operation, position=position)
    elif PAIR.search(question) or COMPARISON_REASON.search(question) or EARLIER_COMPARISON.search(question):
        request = PendingQuestion("comparison")
    elif HISTORICAL_SCENARIO.search(question):
        request = PendingQuestion("scenario")
    elif EARLIER_CANDIDATE.search(question):
        request = PendingQuestion(operation)
    elif EARLIER_BLOCKERS.search(question):
        request = PendingQuestion("workforce_blockers")
    else:
        return None

    named_employee = None
    if result is not None and position is not None and not comparative_position and not explicit and not re.search(r"\bC\d{2,}\b", question, re.I):
        _, matches = candidate_references(named_reference_text(question), result)
        if len(matches) == 1:
            named_employee = matches[0].employee_id
    candidates = (explicit,) if explicit and not (choice and explicit.context.pending == pending) else turns
    distinct = {}
    by_message = {}
    for turn in candidates:
        context = turn.context
        version, criteria, workforce = context.evidence_identity
        if turn.status != "answered" or (version, workforce) != (baseline_identity[0], baseline_identity[2]):
            continue
        allocation = context.subject.allocation if isinstance(context.subject, ScenarioSubject) else None
        if allocation is None and criteria != baseline_identity[1]:
            continue
        if request.operation == "scenario":
            if allocation is None or context.topic != "scenario":
                continue
            key = allocation,
        elif request.operation == "workforce_blockers":
            if context.intent != "blockers":
                continue
            key = allocation,
        elif request.operation == "comparison" or request.position is not None:
            if not isinstance(context.base_subject, ComparisonSubject):
                continue
            if (not explicit and not choice and named_employee is not None and request.position is not None
                    and context.base_subject.employee_ids[request.position] != named_employee):
                continue
            key = allocation, context.base_subject.employee_ids
        else:
            if not isinstance(context.base_subject, CandidateSubject):
                continue
            key = allocation, context.base_subject.employee_id
        distinct[key] = turn
        by_message[turn.message_id] = turn
    if choice:
        word = choice.group(1).lower()
        index = int(word) - 1 if word.isdigit() else ("first", "second", "third", "fourth", "fifth").index(word)
        if 0 <= index < len(request.message_ids) and (selected := by_message.get(request.message_ids[index])):
            return HistoryResolution(request, selected)
        return HistoryResolution(request, clarification="That earlier option is unavailable. Reply directly to a verified result.")
    options = tuple(distinct.values())
    if comparative_position and not PAIR_REQUEST.fullmatch(question.strip()):
        return HistoryResolution(
            request, options[0] if len(options) == 1 else None,
            clarification="Name both evaluated candidates for the comparison, or ask about one candidate's capacity separately.",
        )
    return HistoryResolution(request, options[0]) if len(options) == 1 else HistoryResolution(request, choices=options)


def history_choices(resolution):
    if resolution.clarification:
        return ContextualAnswer("clarification", resolution.clarification, [], "historical_reference")
    # Options refer to previously displayed messages. Subject names and old
    # scenario facts are only rendered after an option is selected and verified.
    choices = [f"Option {index}" for index, _ in enumerate(resolution.choices, 1)]
    summary = ("Which earlier result do you mean? Reply with an option number or reply directly to that message."
               if choices else "I couldn?t identify an earlier result for that reference. Name the candidates or reply directly to their comparison.")
    return ContextualAnswer("clarification", summary, choices, "historical_reference")


def replay_subject(resolution, question, result):
    subject = resolution.source.context.base_subject
    employees = subject.employee_ids if isinstance(subject, ComparisonSubject) else (subject.employee_id,)
    rows = {employee: evaluated_candidate(result, employee) for employee in employees}
    if not all(rows.values()):
        return ContextualAnswer("clarification", "I couldn't verify a candidate from that earlier result in the current staffing search.",
                                [], "historical_reference")
    referenced, matches = candidate_references(named_reference_text(question), result)
    position = resolution.request.position
    if position is not None or isinstance(subject, CandidateSubject):
        employee = employees[position or 0]
        if referenced and [row.employee_id for row in matches] != [employee]:
            return ContextualAnswer("clarification", "The named candidate does not match that position. Which reference should I use?",
                                    [], "historical_reference")
        return plan_candidate(resolution.request.operation, rows[employee], result)
    if referenced and tuple(row.employee_id for row in matches) != employees:
        return ContextualAnswer("clarification", "The named candidates do not match that earlier comparison.",
                                [], "historical_reference")
    if COMPARISON_REASON.search(question):
        return plan_pair(subject, result)
    def render():
        return ContextualAnswer("answered", f"Here is the same candidate pair at {result.required_allocation}% required allocation.",
                                [comparison_line(rows[employee]) for employee in employees],
                                "comparison", comparison=subject)

    return plan("comparison", "comparison", result, render, subjects=employees)


def comparison_line(candidate, label=None):
    return (f"{label or candidate.display_name}: score {candidate.score:g}, "
            f"minimum available capacity {candidate.availability.minimum_percent:g}%.")


MAX_CARRIED_ANCHORS = 6


def carry_anchors(turns, active, reply, pending):
    """Select a bounded handoff from transient turn metadata, with no response text."""
    by_id = {turn.message_id: turn for turn in turns}
    selected = {}
    subjects = set()

    def add(turn, *, required=False):
        if turn is None or turn.message_id in selected or len(selected) >= MAX_CARRIED_ANCHORS:
            return
        context = turn.context
        identity = (context.topic, context.subject, context.claims, context.evidence_identity)
        if required or identity not in subjects:
            selected[turn.message_id] = turn
            subjects.add(identity)

    add(active, required=True)
    if reply and reply.context.pending:
        pending = reply
    elif reply:
        add(reply, required=True)
    if pending:
        dependencies = pending.context.pending.message_ids
        needed = {pending.message_id, *dependencies}
        if needed <= by_id.keys() and len(selected.keys() | needed) <= MAX_CARRIED_ANCHORS:
            for message_id in (*dependencies, pending.message_id):
                add(by_id[message_id], required=True)
    answered = [turn for turn in reversed(turns) if turn.status == "answered" and turn.context.pending is None]
    for predicate in (
        lambda turn: isinstance(turn.context.base_subject, ComparisonSubject),
        lambda turn: turn.scenario_allocation is not None and turn.context.topic == "scenario",
    ):
        add(next((turn for turn in answered if predicate(turn)), None))
    for turn in answered:
        if turn.context.claims or isinstance(turn.context.base_subject, (CandidateSubject, ComparisonSubject)):
            add(turn)
    return tuple(turn for turn in turns if turn.message_id in selected)
