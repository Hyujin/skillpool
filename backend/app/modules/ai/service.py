"""Structured inference composition for the in-process, local-only provider."""
import logging
from threading import BoundedSemaphore
from time import monotonic

from pydantic import ValidationError

from app.modules.ai import ollama
from app.modules.ai.contracts import AIService, InferenceError, Message, Output, OutputSchema

logger = logging.getLogger(__name__)


def parse_output(raw: str, output: type[Output]) -> Output:
    try:
        return output.model_validate_json(raw)
    except (ValidationError, ValueError, TypeError):
        raise InferenceError("invalid_structured_output") from None


class LocalAIService:
    def __init__(self):
        self._slot = BoundedSemaphore(1)

    def complete(
        self, messages: list[Message], output: type[Output], *, schema: OutputSchema | None = None,
    ) -> Output:
        start = monotonic()
        try:
            if not self._slot.acquire(blocking=False):
                raise InferenceError("busy")
            try:
                raw = ollama.chat_local(messages, output.model_json_schema() if schema is None else schema)
            finally:
                self._slot.release()
            parsed = parse_output(raw, output)
        except InferenceError as failure:
            logger.debug("ai inference outcome=%s elapsed_ms=%.1f", failure.code, (monotonic() - start) * 1000)
            raise
        logger.debug("ai inference outcome=success elapsed_ms=%.1f", (monotonic() - start) * 1000)
        return parsed


ai: AIService = LocalAIService()
