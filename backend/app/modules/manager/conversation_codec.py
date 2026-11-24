"""Version 1 wire records for future storage. No transcript or workforce payloads."""
from __future__ import annotations

from dataclasses import asdict
import hashlib
import json
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, TypeAdapter, model_validator

from app.modules.manager.conversation_context import (
    AnalyticalContext, CandidateSubject, Claim, ComparisonSubject, GapSubject, PendingQuestion,
    ScenarioSubject, WorkforceSubject,
)
from app.modules.manager.conversation_history import HistoryAnchor, MAX_CARRIED_ANCHORS
from app.modules.manager.conversation_store import MAX_REJECTED_DRAFTS, MAX_TURNS, RefinementSignature, StoredTurn

MAX_RECORD_BYTES = 16_384
VERSION = 1
Version = Annotated[int, Field(ge=VERSION, le=VERSION)]
Number = Annotated[int, Field(gt=0, le=2_147_483_647)]
Percent = Annotated[int, Field(ge=1, le=100)]
Digest = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
Label = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]{0,63}$")]
Outcome = Literal["answered", "clarification", "unsupported", "unavailable", "proposal"]
Identity = tuple[Number, Digest, Digest]


def nonnil(value: UUID) -> UUID:
    if not value.int:
        raise ValueError("Nil identifier")
    return value


Identifier = Annotated[UUID, AfterValidator(nonnil)]


class CodecError(ValueError):
    """The record cannot be read by this codec."""


class StrictRecord(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", frozen=True)


class WorkforceData(StrictRecord):
    kind: Literal["workforce"]


class CandidateData(StrictRecord):
    kind: Literal["candidate"]
    employee_id: Number


class ComparisonData(StrictRecord):
    kind: Literal["comparison"]
    employee_ids: tuple[Number, Number]

    @model_validator(mode="after")
    def distinct_candidates(self):
        if self.employee_ids[0] == self.employee_ids[1]:
            raise ValueError("Comparison subjects must be distinct")
        return self


class GapData(StrictRecord):
    kind: Literal["gap"]
    skill_id: Number


BaseSubjectData = Annotated[WorkforceData | CandidateData | ComparisonData | GapData, Field(discriminator="kind")]


class ScenarioData(StrictRecord):
    kind: Literal["scenario"]
    allocation: Percent
    subject: BaseSubjectData


SubjectData = Annotated[
    WorkforceData | CandidateData | ComparisonData | GapData | ScenarioData, Field(discriminator="kind"),
]


def subject_data(subject) -> SubjectData:
    if isinstance(subject, WorkforceSubject):
        return WorkforceData(kind="workforce")
    if isinstance(subject, CandidateSubject):
        return CandidateData(kind="candidate", employee_id=subject.employee_id)
    if isinstance(subject, ComparisonSubject):
        return ComparisonData(kind="comparison", employee_ids=subject.employee_ids)
    if isinstance(subject, GapSubject):
        return GapData(kind="gap", skill_id=subject.skill_id)
    if isinstance(subject, ScenarioSubject):
        return ScenarioData(kind="scenario", allocation=subject.allocation, subject=subject_data(subject.subject))
    raise CodecError("Unsupported conversation subject")


def runtime_subject(subject):
    if isinstance(subject, CandidateData):
        return CandidateSubject(subject.employee_id)
    if isinstance(subject, ComparisonData):
        return ComparisonSubject(subject.employee_ids)
    if isinstance(subject, GapData):
        return GapSubject(subject.skill_id)
    if isinstance(subject, ScenarioData):
        return ScenarioSubject(subject.allocation, runtime_subject(subject.subject))
    return WorkforceSubject()


class PendingData(StrictRecord):
    operation: Literal["candidate_requirements", "schedule", "training_priorities", "comparison", "scenario", "workforce_blockers"]
    message_ids: Annotated[tuple[Identifier, ...], Field(max_length=MAX_TURNS + MAX_CARRIED_ANCHORS)] = ()
    position: Annotated[int, Field(ge=0, le=1)] | None = None
    candidate_ids: Annotated[tuple[Number, ...], Field(max_length=5)] = ()

    @model_validator(mode="after")
    def choices_are_distinct(self):
        if len(set(self.message_ids)) != len(self.message_ids) or len(set(self.candidate_ids)) != len(self.candidate_ids):
            raise ValueError("Duplicate clarification choices")
        if self.position is not None and self.operation in {"comparison", "scenario", "workforce_blockers"}:
            raise ValueError("Only candidate operations can select a comparison position")
        return self


class ContextData(StrictRecord):
    intent: Label
    scope: Literal["workforce", "candidate"]
    topic: Label
    evidence_identity: Identity
    subject: SubjectData
    claims: Annotated[tuple[Claim, ...], Field(max_length=5)]
    pending: PendingData | None = None
    source_message_id: Identifier | None = None
    source_conversation_id: Identifier | None = None

    @model_validator(mode="after")
    def claims_are_distinct(self):
        if len(set(self.claims)) != len(self.claims):
            raise ValueError("Duplicate claims")
        if self.source_conversation_id and not self.source_message_id:
            raise ValueError("A source segment requires a source message")
        return self

    @classmethod
    def capture(cls, context: AnalyticalContext):
        return cls(intent=context.intent, scope=context.scope, topic=context.topic,
                   evidence_identity=context.evidence_identity, subject=subject_data(context.subject),
                   claims=context.claims, pending=PendingData(**asdict(context.pending)) if context.pending else None,
                   source_message_id=context.source_message_id, source_conversation_id=context.source_conversation_id)

    def restore(self) -> AnalyticalContext:
        return AnalyticalContext(
            intent=self.intent, scope=self.scope, topic=self.topic, evidence_identity=self.evidence_identity,
            subject=runtime_subject(self.subject), claims=self.claims,
            pending=PendingQuestion(**self.pending.model_dump()) if self.pending else None,
            source_message_id=self.source_message_id, source_conversation_id=self.source_conversation_id,
        )


class AnchorData(StrictRecord):
    conversation_id: Identifier
    message_id: Identifier
    status: Outcome
    context: ContextData

    @classmethod
    def capture(cls, anchor: HistoryAnchor):
        return cls(conversation_id=anchor.conversation_id, message_id=anchor.message_id,
                   status=anchor.status, context=ContextData.capture(anchor.context))

    def restore(self) -> HistoryAnchor:
        return HistoryAnchor(self.conversation_id, self.message_id, self.status, self.context.restore())


class VersionedRecord(StrictRecord):
    version: Version = VERSION


class ContextRecord(VersionedRecord):
    record_type: Literal["context"] = "context"
    context: ContextData


class AnchorsRecord(VersionedRecord):
    record_type: Literal["anchors"] = "anchors"
    anchors: Annotated[tuple[AnchorData, ...], Field(max_length=MAX_CARRIED_ANCHORS)]

    @model_validator(mode="after")
    def validate_anchors(self):
        ids = {anchor.message_id for anchor in self.anchors}
        if len(ids) != len(self.anchors):
            raise ValueError("Duplicate anchor message")
        pending = [anchor.context.pending for anchor in self.anchors if anchor.context.pending]
        if len(pending) > 1 or any(not set(item.message_ids) <= ids for item in pending):
            raise ValueError("Unresolved carried dependencies")
        return self


class TurnRecord(VersionedRecord):
    record_type: Literal["turn"] = "turn"
    conversation_id: Identifier
    client_turn_id: Identifier
    message_id: Identifier
    ordinal: Annotated[int, Field(ge=1, le=MAX_TURNS)]
    request_digest: Digest
    outcome: Outcome
    context: ContextData

    @classmethod
    def capture(cls, turn: StoredTurn, ordinal: int):
        return cls(conversation_id=turn.conversation_id, client_turn_id=turn.response.client_turn_id,
                   message_id=turn.message_id, ordinal=ordinal, request_digest=turn.signature.hex(),
                   outcome=turn.status, context=ContextData.capture(turn.context))


class RejectedDraft(StrictRecord):
    client_turn_id: Identifier
    request_digest: Digest


class RejectedRecord(VersionedRecord):
    record_type: Literal["rejected_drafts"] = "rejected_drafts"
    conversation_id: Identifier
    drafts: Annotated[tuple[RejectedDraft, ...], Field(max_length=MAX_REJECTED_DRAFTS)]

    @model_validator(mode="after")
    def validate_drafts(self):
        if len({draft.client_turn_id for draft in self.drafts}) != len(self.drafts):
            raise ValueError("Duplicate rejected draft")
        return self


class ContinuationRecord(VersionedRecord):
    record_type: Literal["continuation_retry"] = "continuation_retry"
    source_conversation_id: Identifier
    successor_conversation_id: Identifier
    client_turn_id: Identifier
    message_id: Identifier
    request_digest: Digest

    @classmethod
    def capture(cls, source: Identifier, successor_turn: TurnRecord):
        return cls(source_conversation_id=source, successor_conversation_id=successor_turn.conversation_id,
                   client_turn_id=successor_turn.client_turn_id, message_id=successor_turn.message_id,
                   request_digest=successor_turn.request_digest)

    @model_validator(mode="after")
    def different_segments(self):
        if self.source_conversation_id == self.successor_conversation_id:
            raise ValueError("Continuation must identify a successor")
        return self


class RefinementRecord(VersionedRecord):
    record_type: Literal["refinement_retry"] = "refinement_retry"
    conversation_id: Identifier
    proposal_id: Identifier
    client_request_id: Identifier
    confirmed_digest: Digest
    baseline_fingerprint: Digest

    @classmethod
    def capture(cls, segment: Identifier, proposal: Identifier, signature: RefinementSignature):
        client, confirmed, baseline = signature
        return cls(conversation_id=segment, proposal_id=proposal, client_request_id=client,
                   confirmed_digest=hashlib.sha256(confirmed.encode("utf-8")).hexdigest(),
                   baseline_fingerprint=baseline)


Record = Annotated[
    ContextRecord | AnchorsRecord | TurnRecord | RejectedRecord | ContinuationRecord | RefinementRecord,
    Field(discriminator="record_type"),
]
_codec = TypeAdapter(Record)


def encode_record(record: Record) -> bytes:
    payload = record.model_dump_json().encode("utf-8")
    decode_record(payload)
    return payload


def decode_record(payload: bytes) -> Record:
    if not isinstance(payload, bytes) or len(payload) > MAX_RECORD_BYTES:
        raise CodecError("Conversation record exceeds its wire limit or is not bytes")
    try:
        def unique_fields(fields):
            result = dict(fields)
            if len(result) != len(fields):
                raise ValueError("Duplicate JSON field")
            return result

        json.loads(payload, object_pairs_hook=unique_fields)
        # The version must be present on the wire, even though constructors default it.
        raw = _codec.validate_json(payload)
        if "version" not in raw.model_fields_set:
            raise CodecError("Conversation record has no version")
        return raw
    except (ValueError, RecursionError):
        raise CodecError("Invalid or unsupported conversation record") from None
