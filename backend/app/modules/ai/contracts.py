"""Language inference contracts shared by callers and providers."""
from typing import Any, Literal, Protocol, TypedDict, TypeVar

from pydantic import BaseModel


class Message(TypedDict):
    role: Literal["system", "user", "assistant"]
    content: str


OutputSchema = dict[str, Any]
Output = TypeVar("Output", bound=BaseModel)
Failure = Literal["busy", "timeout", "transport", "configuration", "input_limit",
                  "output_limit", "invalid_output", "invalid_structured_output"]


class InferenceError(Exception):
    def __init__(self, code: Failure):
        super().__init__(code)
        self.code = code


class AIService(Protocol):
    def complete(
        self, messages: list[Message], output: type[Output], *, schema: OutputSchema | None = None,
    ) -> Output: ...
