"""
The one seam between the app and a language model. On Databricks it is Databricks-hosted Claude
through Unity Gateway as the app's or job's own identity (`MODEL_PROVIDER=databricks`, CAU-2386),
on a laptop the same through a CLI profile or the Anthropic API with a key from `.env`; `NoModel`
when nothing is configured. Everything above this interface is identical.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Generic, Literal, Protocol, TypeVar

from pydantic import BaseModel

Provider = Literal["anthropic", "databricks", "none"]
T = TypeVar("T", bound=BaseModel)


@dataclass(frozen=True)
class ModelRequest:
    system: str
    user: str
    max_tokens: int = 1024
    # ask for a JSON object and nothing else; the caller parses it
    json: bool = False


@dataclass(frozen=True)
class ModelResponse:
    text: str
    input_tokens: int
    output_tokens: int


@dataclass(frozen=True)
class StructuredResponse(Generic[T]):
    value: T
    input_tokens: int
    output_tokens: int


class ModelError(Exception):
    pass


class ModelService(Protocol):
    @property
    def provider(self) -> Provider: ...

    @property
    def model(self) -> str:
        """The model name as the provider knows it; shown to the reader on everything it wrote."""
        ...

    def complete(self, req: ModelRequest) -> ModelResponse: ...

    def complete_json(self, req: ModelRequest, schema: type[T]) -> StructuredResponse[T]:
        """A reply that validates against `schema` (structured output where the provider has it)."""
        ...


NO_MODEL = "No model configured: set MODEL_PROVIDER=databricks (or ANTHROPIC_API_KEY in .env)"


class NoModel:
    """No model configured: the app runs on rules and the curated list, and says so."""

    provider: Provider = "none"
    model = "none"

    def complete(self, req: ModelRequest) -> ModelResponse:
        raise ModelError(NO_MODEL)

    def complete_json(self, req: ModelRequest, schema: type[T]) -> StructuredResponse[T]:
        raise ModelError(NO_MODEL)


def parse_json_object(text: str) -> dict[str, Any]:
    """Pull the first JSON object out of a model reply, tolerating fences, prose and a second object after it."""
    candidate = text
    fence_start = text.find("```")
    if fence_start != -1:
        fence_end = text.find("```", fence_start + 3)
        if fence_end != -1:
            inner = text[fence_start + 3 : fence_end]
            if inner.startswith("json"):
                inner = inner[4:]
            candidate = inner
    start = candidate.find("{")
    if start == -1:
        raise ModelError("The model did not return a JSON object")
    depth = 0
    in_string = False
    i = start
    while i < len(candidate):
        ch = candidate[i]
        if in_string:
            if ch == "\\":
                i += 1
            elif ch == '"':
                in_string = False
        elif ch == '"':
            in_string = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                parsed: dict[str, Any] = json.loads(candidate[start : i + 1])
                return parsed
        i += 1
    raise ModelError("The model's JSON object was not closed")
