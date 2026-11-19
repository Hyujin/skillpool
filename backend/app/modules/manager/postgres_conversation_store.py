"""PostgreSQL storage for manager conversation references and retry receipts."""

from contextlib import contextmanager
from functools import wraps
import json
import logging
from time import monotonic, perf_counter

from fastapi import HTTPException
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, TimeoutError as PoolTimeout

from app.modules.manager.conversation_codec import (
    AnchorData, AnchorsRecord, CodecError, ContinuationRecord, RejectedDraft,
    RejectedRecord, RefinementRecord, TurnRecord, decode_record, encode_record,
)
from app.modules.manager.conversation_store import (
    MAX_CONVERSATIONS, ROLLOVER_RETRY_SECONDS, TTL_SECONDS, Conversation,
    InMemoryConversationStore, RefinementReservation, RefinementReplay,
    StoredTurn, TurnReservation, fail,
)

# Two inference calls can each use the provider's configured maximum of 120 seconds.
LEASE_SECONDS = 300
ADMISSION_LOCK = 1729304378
MAX_RESPONSE_BYTES = 65536
CLEANUP_BATCH = 32
logger = logging.getLogger(__name__)
DURABLE_OUTCOMES = frozenset({
    "chat_busy", "conversation_expired", "conversation_limit_reached", "conversation_store_unavailable",
    "duplicate_turn", "invalid_conversation_state", "recommendation_facts_changed",
})


def store_event(event, *, warning=False, **fields):
    level = logging.WARNING if warning else logging.INFO
    logger.log(level, "%s", json.dumps({"event": event, "store": "postgres", **fields}))


def measure(operation):
    """Emit bounded log-based counters and duration samples without recording request data."""
    def decorate(method):
        @wraps(method)
        def measured(*args, **kwargs):
            started = perf_counter()
            outcome = "ok"
            fields = {}
            try:
                result = method(*args, **kwargs)
                if operation == "cleanup":
                    fields["segments_deleted"] = result
                elif operation.startswith("reserve") and not isinstance(result, (TurnReservation, RefinementReservation)):
                    outcome = "receipt_hit"
                return result
            except HTTPException as error:
                code = error.detail.get("code") if isinstance(error.detail, dict) else None
                outcome = code if code in DURABLE_OUTCOMES else "rejected"
                raise
            except Exception:
                outcome = "failure"
                raise
            finally:
                store_event("conversation_store_operation",
                            warning=outcome in {"conversation_store_unavailable", "invalid_conversation_state", "failure"},
                            operation=operation, outcome=outcome, duration_ms=round((perf_counter() - started) * 1000, 3),
                            **fields)
        return measured
    return decorate


def record(payload, expected):
    value = decode_record(payload)
    if not isinstance(value, expected):
        raise CodecError("Unexpected conversation record type")
    return value


def response_bytes(response):
    payload = response.model_dump_json().encode("utf-8")
    if len(payload) > MAX_RESPONSE_BYTES:
        raise CodecError("Conversation response exceeds its retry receipt limit")
    return payload


def read_response(payload, segment, client, message, storage, predecessor):
    from app.modules.manager.conversation import TurnResponse

    if not isinstance(payload, bytes) or len(payload) > MAX_RESPONSE_BYTES:
        raise CodecError("Invalid response receipt size")
    try:
        response = TurnResponse.model_validate_json(payload)
    except ValueError:
        raise CodecError("Invalid response receipt") from None
    identity = (response.project_version, response.criteria_fingerprint, response.workforce_fingerprint)
    if (response.conversation_id, response.client_turn_id, response.message_id,
        response.project_id, identity, response.continued_from_conversation_id) != (
        segment, client, message, storage.project, storage.context, predecessor
    ):
        raise CodecError("Response receipt does not match the conversation")
    return response


class PostgresConversationStore:
    def __init__(self, engine):
        self.engine = engine

    @contextmanager
    def _transaction(self):
        try:
            with self.engine.begin() as db:
                db.execute(text("SET LOCAL lock_timeout = '5s'"))
                db.execute(text("SET LOCAL statement_timeout = '15s'"))
                yield db
        except CodecError:
            fail("invalid_conversation_state", "This conversation could not be restored. Start a new conversation.")
        except (DBAPIError, PoolTimeout) as error:
            store_event("conversation_store_error", warning=True,
                        reason="pool_timeout" if isinstance(error, PoolTimeout) else "database_error",
                        sqlstate=getattr(getattr(error, "orig", None), "sqlstate", None))
            fail("conversation_store_unavailable", "Conversation storage is temporarily unavailable.", 503)

    @measure("cleanup")
    def cleanup_expired(self):
        with self._transaction() as db:
            return db.execute(text("""
                WITH expired AS (
                    SELECT id FROM public.analyst_segments
                    WHERE expires_at <= clock_timestamp()
                      AND (lease_until IS NULL OR lease_until <= clock_timestamp())
                    ORDER BY expires_at, id LIMIT :limit FOR UPDATE SKIP LOCKED
                )
                DELETE FROM public.analyst_segments AS segment USING expired
                WHERE segment.id = expired.id
            """), {"limit": CLEANUP_BATCH}).rowcount

    def _lock_segment(self, db, key):
        return db.execute(text("""
            SELECT *, EXTRACT(EPOCH FROM expires_at - clock_timestamp()) AS remaining,
                   lease_until > clock_timestamp() AS leased
            FROM public.analyst_segments WHERE id = :key FOR UPDATE
        """), {"key": key}).mappings().one_or_none()

    def _owned_segment(self, db, key, owner, project, context):
        row = self._lock_segment(db, key)
        if row is None:
            fail("conversation_expired", "This conversation expired. Start a new conversation.", 410)
        if (row["owner_id"], row["project_id"]) != (owner, project):
            raise HTTPException(404, "Conversation not found")
        if row["remaining"] <= 0 and not row["leased"]:
            fail("conversation_expired", "This conversation expired. Start a new conversation.", 410)
        if (row["project_version"], row["criteria_fingerprint"], row["workforce_fingerprint"]) != context:
            fail("recommendation_facts_changed", "Recommendations changed. Refresh before continuing.")
        return row

    def _restore(self, db, row, context):
        key = row["id"]
        state = Conversation(row["owner_id"], row["project_id"], row["first_client_id"], context,
                             monotonic() + float(row["remaining"]),
                             reservation_id=row["lease_token"] if row["leased"] else None,
                             continued_from=row["predecessor_id"])
        if row["anchors"] is not None:
            state.anchors = tuple(anchor.restore() for anchor in record(row["anchors"], AnchorsRecord).anchors)
        active = row["active_message_id"]
        state.active_turn = next((anchor for anchor in state.anchors if anchor.message_id == active), None)
        for item in db.execute(text("""
            SELECT * FROM public.analyst_turns WHERE segment_id = :key ORDER BY ordinal
        """), {"key": key}).mappings():
            turn = record(item["context"], TurnRecord)
            if (turn.conversation_id, turn.client_turn_id, turn.message_id, turn.ordinal) != (
                key, item["client_id"], item["message_id"], len(state.turns) + 1
            ):
                raise CodecError("Turn identity mismatch")
            response = read_response(item["response"], key, turn.client_turn_id, turn.message_id,
                                     state, state.continued_from if turn.ordinal == 1 else None)
            if response.status != turn.outcome:
                raise CodecError("Turn outcome mismatch")
            stored = StoredTurn(bytes.fromhex(turn.request_digest), response, turn.context.restore())
            state.turns[turn.client_turn_id] = stored
            if stored.message_id == active:
                state.active_turn = stored
        if active is not None and state.active_turn is None:
            raise CodecError("Missing active context")
        receipts = {item["kind"]: item for item in db.execute(text("""
            SELECT * FROM public.analyst_operation_receipts WHERE segment_id = :key
        """), {"key": key}).mappings()}
        if item := receipts.get("rejected"):
            rejected = record(item["metadata"], RejectedRecord)
            if rejected.conversation_id != key or item["operation_id"] != key:
                raise CodecError("Rejected draft identity mismatch")
            state.rejected = {draft.client_turn_id: bytes.fromhex(draft.request_digest) for draft in rejected.drafts}
        if item := receipts.get("continuation"):
            retry = record(item["metadata"], ContinuationRecord)
            if retry.source_conversation_id != key or item["operation_id"] != retry.client_turn_id:
                raise CodecError("Continuation identity mismatch")
            response = read_response(item["response"], retry.successor_conversation_id, retry.client_turn_id,
                                     retry.message_id, state, key)
            state.receipt = bytes.fromhex(retry.request_digest), response
        return state, receipts.get("refinement")

    def _insert_segment(self, db, key, state, lease):
        version, criteria, workforce = state.context
        db.execute(text("""
            INSERT INTO public.analyst_segments
                (id, owner_id, project_id, first_client_id, project_version, criteria_fingerprint,
                 workforce_fingerprint, predecessor_id, expires_at, lease_token, lease_until, anchors)
            VALUES (:key, :owner, :project, :first_client, :version, :criteria, :workforce, :previous,
                    clock_timestamp() + :ttl * interval '1 second', CAST(:token AS uuid),
                    CASE WHEN CAST(:token AS uuid) IS NOT NULL
                         THEN clock_timestamp() + :lease * interval '1 second' END, :anchors)
        """), dict(key=key, owner=state.owner, project=state.project, first_client=state.first_turn,
                   version=version, criteria=criteria, workforce=workforce, previous=state.continued_from,
                   ttl=TTL_SECONDS, lease=LEASE_SECONDS, token=lease,
                   anchors=encode_record(AnchorsRecord(anchors=tuple(
                       AnchorData.capture(anchor) for anchor in state.anchors))) if state.anchors else None))

    def _set_lease(self, db, key, token):
        db.execute(text("""
            UPDATE public.analyst_segments SET lease_token = :token,
                lease_until = clock_timestamp() + :lease * interval '1 second' WHERE id = :key
        """), dict(key=key, token=token, lease=LEASE_SECONDS))

    def _write_receipt(self, db, key, kind, operation, metadata, response=None, *, timestamps=(None, None)):
        db.execute(text("""
            INSERT INTO public.analyst_operation_receipts
                (segment_id, kind, operation_id, metadata, response, original_generated_at, refined_generated_at)
            VALUES (:key, :kind, :operation, :metadata, :response, :original, :refined)
            ON CONFLICT (segment_id, kind) DO UPDATE
            SET operation_id = EXCLUDED.operation_id, metadata = EXCLUDED.metadata, response = EXCLUDED.response,
                original_generated_at = EXCLUDED.original_generated_at, refined_generated_at = EXCLUDED.refined_generated_at
        """), dict(key=key, kind=kind, operation=operation, metadata=encode_record(metadata), response=response,
                   original=timestamps[0], refined=timestamps[1]))

    def _lock_admission(self, db):
        db.execute(text("SELECT pg_advisory_xact_lock(:scope)"), {"scope": ADMISSION_LOCK})

    def _check_capacity(self, db):
        if db.scalar(text("SELECT count(*) FROM public.analyst_segments")) >= MAX_CONVERSATIONS:
            fail("chat_busy", "Chat is busy. Try again shortly.", 503)

    def _first_segment(self, db, owner, project, client):
        return db.scalar(text("""
            SELECT id FROM public.analyst_segments
            WHERE owner_id = :owner AND project_id = :project AND first_client_id = :client
        """), dict(owner=owner, project=project, client=client))

    def _check_successor(self, db, conversation):
        if self._first_segment(db, conversation.owner, conversation.project, conversation.first_turn) is not None:
            fail("duplicate_turn", "This turn ID already started a conversation.")
        self._check_capacity(db)

    @measure("reserve_turn")
    def reserve_turn(self, owner, project, payload, context, signature, non_analytical_intents):
        self.cleanup_expired()
        limit_error = None
        reclaimed = False
        with self._transaction() as db:
            # Serialize admissions and source selection for identical first requests.
            # Existing ordinary turns still lock only their segment.
            admission = payload.conversation_id is None or payload.continue_at_limit
            if admission:
                self._lock_admission(db)
            key = payload.conversation_id
            if key is None:
                key = self._first_segment(db, owner, project, payload.client_turn_id)
            # Reuse the existing lifecycle policy on a detached working view.
            policy = InMemoryConversationStore()
            if key is not None:
                row = self._owned_segment(db, key, owner, project, context)
                state, _ = self._restore(db, row, context)
                policy._records[key] = state
            try:
                result = policy.reserve_turn(owner, project, payload, context, signature, non_analytical_intents)
            except HTTPException as error:
                code = error.detail.get("code") if isinstance(error.detail, dict) else None
                if code == "chat_busy" and key is not None and row["leased"]:
                    store_event("conversation_lease_contended", operation="reserve_turn")
                if code != "conversation_limit_reached":
                    raise
                drafts = tuple(RejectedDraft(client_turn_id=client, request_digest=digest.hex())
                               for client, digest in state.rejected.items())
                self._write_receipt(db, key, "rejected", key, RejectedRecord(conversation_id=key, drafts=drafts))
                limit_error = error
            else:
                if isinstance(result, TurnReservation):
                    if key is None:
                        self._check_capacity(db)
                        self._insert_segment(db, result.key, result.conversation, result.token)
                    else:
                        if result.predecessor:
                            self._check_successor(db, result.conversation)
                        self._set_lease(db, key, result.token)
                        reclaimed = row["lease_token"] is not None and not row["leased"]
        if limit_error is not None:
            raise limit_error
        if reclaimed:
            store_event("conversation_lease_reclaimed", operation="reserve_turn")
        return result

    def _require_lease(self, db, key, token):
        row = self._lock_segment(db, key)
        if row is None or row["lease_token"] != token or not row["leased"]:
            store_event("conversation_lease_fenced")
            fail("chat_busy", "This operation no longer owns the conversation.")
        return row

    def _finish(self, db, key, token, seconds=None, *, required=True):
        result = db.execute(text("""
            UPDATE public.analyst_segments SET lease_token = NULL, lease_until = NULL,
                expires_at = COALESCE(clock_timestamp() + CAST(:seconds AS integer) * interval '1 second', expires_at)
            WHERE id = :key AND lease_token = :token AND lease_until > clock_timestamp()
        """), dict(key=key, token=token, seconds=seconds))
        if required and result.rowcount != 1:
            store_event("conversation_lease_fenced")
            fail("chat_busy", "This operation no longer owns the conversation.")

    @measure("commit_turn")
    def commit_turn(self, reservation, stored, *, make_active):
        with self._transaction() as db:
            key = reservation.key
            state = reservation.conversation
            predecessor = reservation.predecessor
            if predecessor:
                self._lock_admission(db)
            self._require_lease(db, predecessor or key, reservation.token)
            if predecessor:
                self._check_successor(db, state)
                self._insert_segment(db, key, state, None)
            turn = TurnRecord.capture(stored, len(state.turns) + 1)
            if turn.conversation_id != key:
                raise CodecError("Turn reservation mismatch")
            payload = response_bytes(stored.response)
            db.execute(text("""
                INSERT INTO public.analyst_turns (segment_id, client_id, message_id, ordinal, context, response)
                VALUES (:key, :client, :message, :ordinal, :context, :response)
            """), dict(key=key, client=turn.client_turn_id, message=turn.message_id, ordinal=turn.ordinal,
                       context=encode_record(turn), response=payload))
            active = stored if make_active else state.active_turn
            db.execute(text("UPDATE public.analyst_segments SET active_message_id = :active WHERE id = :key"),
                       dict(key=key, active=active.message_id if active else None))
            if predecessor:
                db.execute(text("DELETE FROM public.analyst_turns WHERE segment_id = :key"), {"key": predecessor})
                db.execute(text("DELETE FROM public.analyst_operation_receipts WHERE segment_id = :key"),
                           {"key": predecessor})
                db.execute(text("""
                    UPDATE public.analyst_segments SET anchors = NULL, active_message_id = NULL WHERE id = :key
                """), {"key": predecessor})
                self._write_receipt(db, predecessor, "continuation", turn.client_turn_id,
                                    ContinuationRecord.capture(predecessor, turn), payload)
                self._finish(db, predecessor, reservation.token, ROLLOVER_RETRY_SECONDS)
            else:
                self._finish(db, key, reservation.token, TTL_SECONDS)

    def _release(self, key, token, refresh):
        with self._transaction() as db:
            self._finish(db, key, token, TTL_SECONDS if refresh else None, required=False)

    def release_turn(self, reservation):
        self._release(reservation.predecessor or reservation.key, reservation.token, not reservation.predecessor)

    @measure("reserve_refinement")
    def reserve_refinement(self, owner, project, payload, context, signature):
        self.cleanup_expired()
        key = payload.conversation_id
        with self._transaction() as db:
            row = self._owned_segment(db, key, owner, project, context)
            state, previous = self._restore(db, row, context)
            policy = InMemoryConversationStore()
            policy._records[key] = state
            if previous:
                saved = record(previous["metadata"], RefinementRecord)
                if saved.conversation_id != key or saved.client_request_id != previous["operation_id"]:
                    raise CodecError("Refinement identity mismatch")
                saved_signature = signature if saved == RefinementRecord.capture(key, payload.proposal_id, signature) else (
                    saved.client_request_id, "", saved.baseline_fingerprint,
                )
                state.applied[saved.proposal_id] = (
                    saved_signature, RefinementReplay(previous["original_generated_at"], previous["refined_generated_at"]),
                )
            try:
                reservation = policy.reserve_refinement(owner, project, payload, context, signature)
            except HTTPException as error:
                if isinstance(error.detail, dict) and error.detail.get("code") == "chat_busy" and row["leased"]:
                    store_event("conversation_lease_contended", operation="reserve_refinement")
                raise
            if isinstance(reservation, RefinementReplay):
                return reservation
            self._set_lease(db, key, reservation.token)
        if row["lease_token"] is not None and not row["leased"]:
            store_event("conversation_lease_reclaimed", operation="reserve_refinement")
        return reservation

    @measure("commit_refinement")
    def commit_refinement(self, reservation: RefinementReservation, result):
        key = reservation.key
        with self._transaction() as db:
            self._require_lease(db, key, reservation.token)
            metadata = RefinementRecord.capture(key, reservation.proposal_id, reservation.signature)
            self._write_receipt(db, key, "refinement", metadata.client_request_id, metadata,
                                timestamps=(result.original.generated_at, result.refined.generated_at))
            self._finish(db, key, reservation.token)

    def release_refinement(self, reservation):
        self._release(reservation.key, reservation.token, False)
