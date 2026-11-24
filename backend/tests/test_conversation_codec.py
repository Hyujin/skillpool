import json
from uuid import UUID, uuid4

import pytest

from app.modules.manager.conversation_codec import (
    MAX_RECORD_BYTES, AnchorData, AnchorsRecord, CodecError, ContextData, ContextRecord, ContinuationRecord,
    RefinementRecord, RejectedDraft, RejectedRecord, TurnRecord, decode_record, encode_record,
)
from app.modules.manager.conversation_context import (
    AnalyticalContext, CandidateSubject, ComparisonSubject, GapSubject, PendingQuestion, ScenarioSubject,
    WorkforceSubject,
)
from app.modules.manager.conversation_history import HistoryAnchor

IDENTITY = (1, "a" * 64, "b" * 64)


def analytical(subject, **kwargs):
    return AnalyticalContext("comparison", "workforce", "comparison", IDENTITY, subject, **kwargs)


@pytest.mark.parametrize("subject", [
    WorkforceSubject(), CandidateSubject(17), ComparisonSubject((31, 11)), GapSubject(5),
    ScenarioSubject(50, ComparisonSubject((31, 11))), ScenarioSubject(65, CandidateSubject(17)),
    ScenarioSubject(25, WorkforceSubject()), ScenarioSubject(75, GapSubject(5)),
])
def test_context_round_trip_keeps_subject_claim_order_and_provenance(subject):
    context = analytical(subject, claims=("mandatory_gap", "eligibility_count"),
                         source_message_id=uuid4(), source_conversation_id=uuid4())
    result = decode_record(encode_record(ContextRecord(context=ContextData.capture(context))))
    assert result.context.restore() == context


def test_carried_pending_choices_and_anchor_provenance_round_trip():
    segment, first, second, pending_id = uuid4(), uuid4(), uuid4(), uuid4()
    choices = PendingQuestion("schedule", (second, first), 1, (31, 11))
    anchors = (
        HistoryAnchor(segment, first, "answered", analytical(ComparisonSubject((31, 11)))),
        HistoryAnchor(segment, second, "answered", analytical(ScenarioSubject(50, ComparisonSubject((11, 31))))),
        HistoryAnchor(uuid4(), pending_id, "clarification",
                      analytical(WorkforceSubject(), pending=choices, source_message_id=second, source_conversation_id=segment)),
    )
    encoded = encode_record(AnchorsRecord(anchors=tuple(AnchorData.capture(anchor) for anchor in anchors)))
    assert tuple(anchor.restore() for anchor in decode_record(encoded).anchors) == anchors


def test_retry_metadata_round_trip_without_raw_questions_or_answers():
    segment, draft, message, predecessor, proposal = (uuid4() for _ in range(5))
    turn = TurnRecord(conversation_id=segment, client_turn_id=draft, message_id=message, ordinal=1,
                      request_digest="d" * 64, outcome="answered",
                      context=ContextData.capture(analytical(ComparisonSubject((31, 11)))))
    records = (
        turn, ContinuationRecord.capture(predecessor, turn),
        RejectedRecord(conversation_id=predecessor, drafts=(RejectedDraft(client_turn_id=draft, request_digest="d" * 64),)),
        RefinementRecord.capture(segment, proposal, (uuid4(), '{"required_allocation":50}', "e" * 64)),
    )
    for record in records:
        encoded = encode_record(record)
        assert decode_record(encoded) == record
        assert b"required_allocation" not in encoded and b"summary" not in encoded and b"question" not in encoded


@pytest.mark.parametrize("mutate", [
    lambda wire: wire.update(version=2),
    lambda wire: wire.update(version=True),
    lambda wire: wire.pop("version"),
    lambda wire: wire["context"].update(subject={"kind": "unknown"}),
    lambda wire: wire["context"].update(subject={"kind": "candidate", "employee_id": "42"}),
    lambda wire: wire["context"].update(subject={"kind": "candidate", "employee_id": -1}),
    lambda wire: wire["context"].update(subject={"kind": "comparison", "employee_ids": [42, 42]}),
    lambda wire: wire["context"].update(subject={"kind": "comparison", "employee_ids": [42, 43, 44]}),
    lambda wire: wire["context"].update(subject={"kind": "scenario", "allocation": 101, "subject": {"kind": "workforce"}}),
    lambda wire: wire["context"].update(source_message_id="not-a-uuid"),
    lambda wire: wire["context"].update(source_message_id=str(UUID(int=0))),
    lambda wire: wire["context"].update(source_conversation_id=str(uuid4())),
    lambda wire: wire["context"].update(claims=["mandatory_gap", "mandatory_gap"]),
    lambda wire: wire["context"].update(pending={"operation": "schedule", "message_ids": [str(uuid4())] * 27}),
    lambda wire: wire.update(raw_question="sensitive"),
])
def test_invalid_records_fail_closed(mutate):
    original = ContextRecord(context=ContextData.capture(analytical(WorkforceSubject())))
    wire = json.loads(encode_record(original))
    mutate(wire)
    with pytest.raises(CodecError):
        decode_record(json.dumps(wire).encode())


def test_rejects_oversized_wire_duplicate_keys_and_duplicate_retry_identity():
    with pytest.raises(CodecError):
        decode_record(b" " * (MAX_RECORD_BYTES + 1))
    with pytest.raises(CodecError):
        decode_record(b'{"version":2,"version":1,"record_type":"anchors","anchors":[]}')
    draft = {"client_turn_id": str(uuid4()), "request_digest": "a" * 64}
    wire = {"version": 1, "record_type": "rejected_drafts", "conversation_id": str(uuid4()), "drafts": [draft, draft]}
    with pytest.raises(CodecError):
        decode_record(json.dumps(wire).encode())


def test_rejects_missing_carried_dependencies_and_anchor_overflow():
    anchor = HistoryAnchor(uuid4(), uuid4(), "clarification",
                           analytical(WorkforceSubject(), pending=PendingQuestion("comparison", (uuid4(),))))
    data = AnchorData.capture(anchor).model_dump(mode="json")
    wire = {"version": 1, "record_type": "anchors", "anchors": [data]}
    with pytest.raises(CodecError):
        decode_record(json.dumps(wire).encode())
    wire["anchors"] = [{
        **data, "message_id": str(uuid4()), "context": {**data["context"], "pending": None},
    } for _ in range(7)]
    with pytest.raises(CodecError):
        decode_record(json.dumps(wire).encode())
