"""Manager-owned reservation and commit boundary for conversational state."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from threading import Lock
from time import monotonic
from typing import TYPE_CHECKING, Collection, Protocol
from uuid import UUID, uuid4

from fastapi import HTTPException

from app.modules.manager.conversation_context import AnalyticalContext, ScenarioSubject
from app.modules.manager.conversation_history import HistoryAnchor, carry_anchors

if TYPE_CHECKING:
    from app.modules.manager.conversation import ApplyRequest, ApplyResponse, TurnRequest, TurnResponse

EvidenceIdentity = tuple[int, str, str]
RefinementSignature = tuple[UUID, str, str]


def fail(code, message, status=409):
    raise HTTPException(status, detail={"code": code, "message": message})


TTL_SECONDS = 1800
MAX_CONVERSATIONS = 128
MAX_TURNS = 20
ROLLOVER_RETRY_SECONDS = 300
MAX_REJECTED_DRAFTS = 4


@dataclass(frozen=True)
class StoredTurn:
    signature: bytes
    response: TurnResponse
    context: AnalyticalContext

    @property
    def message_id(self) -> UUID:
        return self.response.message_id

    @property
    def conversation_id(self) -> UUID:
        return self.response.conversation_id

    @property
    def status(self) -> str:
        return self.response.status

    def anchor(self):
        return HistoryAnchor(self.response.conversation_id, self.message_id, self.status, self.context)

    @property
    def scenario_allocation(self) -> int | None:
        subject = self.context.subject
        return subject.allocation if isinstance(subject, ScenarioSubject) else None


@dataclass
class Conversation:
    owner: int
    project: int
    first_turn: UUID
    context: EvidenceIdentity
    expires: float
    reservation_id: UUID | None = None
    turns: dict[UUID, StoredTurn] = field(default_factory=dict)
    applied: dict[UUID, tuple[RefinementSignature, ApplyResponse | RefinementReplay]] = field(default_factory=dict)
    active_turn: StoredTurn | HistoryAnchor | None = None
    anchors: tuple[HistoryAnchor, ...] = ()
    continued_from: UUID | None = None
    rejected: dict[UUID, bytes] = field(default_factory=dict)
    receipt: tuple[bytes, TurnResponse] | None = None



    @property
    def busy(self) -> bool:
        return self.reservation_id is not None


@dataclass(frozen=True)
class TurnReservation:
    key: UUID
    conversation: Conversation
    token: UUID
    related: StoredTurn | HistoryAnchor | None
    predecessor: UUID | None = None


@dataclass(frozen=True)
class RefinementReservation:
    key: UUID
    token: UUID
    proposal_id: UUID
    signature: RefinementSignature


@dataclass(frozen=True)
class RefinementReplay:
    """Recalculate an already confirmed operation from freshly authorized evidence."""

    original_generated_at: datetime
    refined_generated_at: datetime


class ConversationStore(Protocol):
    """Reserve and commit are separate operations; no lock spans inference."""

    def reserve_turn(self, owner: int, project: int, payload: TurnRequest, context: EvidenceIdentity,
                     signature: bytes, non_analytical_intents: Collection[str]) -> TurnReservation | TurnResponse: ...
    def commit_turn(self, reservation: TurnReservation, stored: StoredTurn, *, make_active: bool) -> None: ...
    def release_turn(self, reservation: TurnReservation) -> None: ...
    def reserve_refinement(self, owner: int, project: int, payload: ApplyRequest, context: EvidenceIdentity,
                           signature: RefinementSignature) -> RefinementReservation | RefinementReplay | ApplyResponse: ...
    def commit_refinement(self, reservation: RefinementReservation, result: ApplyResponse) -> None: ...
    def release_refinement(self, reservation: RefinementReservation) -> None: ...


class InMemoryConversationStore:
    def __init__(self):
        self._records: dict[UUID, Conversation] = {}
        self._lock = Lock()

    def _owned_reservation(self, key, token):
        conversation = self._records.get(key)
        if conversation is None or conversation.reservation_id != token:
            fail("chat_busy", "This operation no longer owns the conversation.")
        return conversation

    def reserve_turn(self, owner, project, payload, context, signature, non_analytical_intents):
        with self._lock:
            now = monotonic()
            for key in [key for key, value in self._records.items() if not value.busy and value.expires <= now]:
                del self._records[key]
            key = payload.conversation_id
            if payload.continue_at_limit and key is None:
                fail("invalid_continuation", "Choose the conversation to continue.", 422)
            if key is None:
                key = next((key for key, value in self._records.items()
                            if (value.owner, value.project, value.first_turn) == (owner, project, payload.client_turn_id)), None)
            if key is None:
                if payload.reply_to_message_id is not None:
                    fail("invalid_reply", "Choose a reply from this conversation.", 422)
                if len(self._records) >= MAX_CONVERSATIONS:
                    fail("chat_busy", "Chat is busy. Try again shortly.", 503)
                key = uuid4()
                self._records[key] = Conversation(owner, project, payload.client_turn_id, context, now + TTL_SECONDS)
            conversation = self._records.get(key)
            if conversation is None:
                fail("conversation_expired", "This conversation expired. Start a new conversation.", 410)
            if (conversation.owner, conversation.project) != (owner, project):
                raise HTTPException(404, "Conversation not found")
            if conversation.context != context:
                fail("recommendation_facts_changed", "Recommendations changed. Refresh before continuing.")
            if conversation.receipt:
                saved_signature, response = conversation.receipt
                if payload.continue_at_limit and payload.client_turn_id == response.client_turn_id:
                    if signature != saved_signature:
                        fail("duplicate_turn", "This turn ID was already used for a different question.")
                    return response
                fail("conversation_expired", "This conversation segment is closed.", 410)
            previous = conversation.turns.get(payload.client_turn_id)
            if previous:
                if previous.signature != signature:
                    fail("duplicate_turn", "This turn ID was already used for a different question.")
                if payload.continue_at_limit:
                    fail("invalid_continuation", "Only a rejected draft can continue a conversation.", 422)
                return previous.response
            if conversation.busy:
                fail("chat_busy", "A question is already being answered.")
            related = next((entry for entry in conversation.turns.values()
                            if entry.response.message_id == payload.reply_to_message_id), None)
            if payload.reply_to_message_id and related is None:
                fail("invalid_reply", "Choose a reply from this conversation.", 422)
            if related is None and not payload.reply_to_message_id and conversation.turns:
                related = list(conversation.turns.values())[-1]
            if len(conversation.turns) >= MAX_TURNS:
                rejected_signature = conversation.rejected.get(payload.client_turn_id)
                if rejected_signature is not None and rejected_signature != signature:
                    fail("duplicate_turn", "This turn ID was already used for a different question.")
                if not payload.continue_at_limit:
                    if rejected_signature is None:
                        if len(conversation.rejected) >= MAX_REJECTED_DRAFTS:
                            conversation.rejected.pop(next(iter(conversation.rejected)))
                        conversation.rejected[payload.client_turn_id] = signature
                    fail("conversation_limit_reached", "This conversation reached its turn limit. Continue with context or start fresh.", 410)
                if rejected_signature is None:
                    fail("invalid_continuation", "Submit this draft to the current conversation before continuing it.", 422)
                if len(self._records) >= MAX_CONVERSATIONS:
                    fail("chat_busy", "Chat is busy. Try again shortly.", 503)
                turns = (*conversation.anchors, *(turn.anchor() for turn in conversation.turns.values()))
                active = conversation.active_turn
                if isinstance(active, StoredTurn):
                    active = active.anchor()
                meaningful = next((turn for turn in reversed(turns)
                                   if turn.context.intent not in non_analytical_intents), None)
                pending = meaningful if meaningful and meaningful.context.pending else None
                explicit = related.anchor() if payload.reply_to_message_id else None
                anchors = carry_anchors(turns, active, explicit, pending)
                successor_id, token = uuid4(), uuid4()
                successor = Conversation(owner, project, payload.client_turn_id, context, now + TTL_SECONDS,
                                         reservation_id=token, active_turn=active, anchors=anchors, continued_from=key)
                self._records[successor_id] = successor
                conversation.reservation_id = token
                return TurnReservation(successor_id, successor, token, explicit or (pending if pending in anchors else active), key)
            if payload.continue_at_limit:
                fail("invalid_continuation", "Only a conversation at its turn limit can continue.", 422)
            token = conversation.reservation_id = uuid4()
            if related is None and conversation.anchors:
                related = next((anchor for anchor in reversed(conversation.anchors) if anchor.context.pending),
                               conversation.active_turn)
            return TurnReservation(key, conversation, token, related)



    def commit_turn(self, reservation, stored, *, make_active):
        with self._lock:
            conversation = self._owned_reservation(reservation.key, reservation.token)
            predecessor = self._owned_reservation(reservation.predecessor, reservation.token) if reservation.predecessor else None
            conversation.turns[stored.response.client_turn_id] = stored
            if make_active:
                conversation.active_turn = stored
            if predecessor:
                predecessor.receipt = (stored.signature, stored.response)
                predecessor.turns.clear()
                predecessor.applied.clear()
                predecessor.rejected.clear()
                predecessor.anchors = ()
                predecessor.active_turn = None
                predecessor.expires = monotonic() + ROLLOVER_RETRY_SECONDS

    def release_turn(self, reservation):
        with self._lock:
            conversation = self._records.get(reservation.key)
            if not conversation or conversation.reservation_id != reservation.token:
                return
            if reservation.predecessor:
                predecessor = self._records.get(reservation.predecessor)
                if predecessor and predecessor.reservation_id == reservation.token:
                    predecessor.reservation_id = None
                if not conversation.turns:
                    del self._records[reservation.key]
            conversation.reservation_id = None
            conversation.expires = monotonic() + TTL_SECONDS

    def reserve_refinement(self, owner, project, payload, context, signature):
        with self._lock:
            conversation = self._records.get(payload.conversation_id)
            if not conversation or conversation.expires <= monotonic():
                fail("conversation_expired", "This proposal expired. Ask for a new proposal.", 410)
            if (conversation.owner, conversation.project) != (owner, project):
                raise HTTPException(404, "Conversation not found")
            if conversation.context != context:
                fail("recommendation_facts_changed", "This proposal belongs to different evidence.")
            response = next((entry.response for entry in conversation.turns.values()
                             if entry.response.message_id == payload.proposal_id), None)
            if not response or not response.proposal:
                fail("invalid_proposal", "Choose a refinement from this conversation.", 422)
            if response.proposal.reset != payload.confirmed.reset:
                fail("invalid_proposal", "Ask for a separate reset proposal.", 422)
            previous = conversation.applied.get(payload.proposal_id)
            if previous:
                if previous[0] == signature:
                    return previous[1]
                fail("duplicate_turn", "This proposal was already applied.")
            if conversation.applied:
                fail("recommendation_facts_changed", "A refinement has already changed this conversation's criteria.")
            if conversation.busy:
                fail("chat_busy", "Wait for the current turn to finish.")
            token = conversation.reservation_id = uuid4()
            return RefinementReservation(payload.conversation_id, token, payload.proposal_id, signature)

    def commit_refinement(self, reservation, result):
        with self._lock:
            conversation = self._owned_reservation(reservation.key, reservation.token)
            if any(previous[0][0] == reservation.signature[0] for previous in conversation.applied.values()):
                fail("duplicate_turn", "This request ID was already used for another proposal.")
            conversation.applied[reservation.proposal_id] = (reservation.signature, result)

    def release_refinement(self, reservation):
        with self._lock:
            conversation = self._records.get(reservation.key)
            if conversation and conversation.reservation_id == reservation.token:
                conversation.reservation_id = None
