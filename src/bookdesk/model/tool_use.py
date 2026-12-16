"""
One tool-use turn with a model, beside the `ModelService` seam (which answers in one call): the
caller keeps the conversation, sends it with the tools it offers, and gets back the model's blocks to
append, the tool calls to run and what the turn cost. The senior analytical agent and its domain
sub-agents (CAU-2162) loop over it. The history is append-only, as the Anthropic API wants it for the
model's thinking blocks; `AnthropicModel.converse` is the one implementation, `NoModel` has none.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal, Protocol, runtime_checkable

from bookdesk.model.model_service import ModelService, Provider

Effort = Literal["low", "medium", "high"]


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    input_schema: dict[str, Any]


@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    input: dict[str, Any]


@dataclass(frozen=True)
class ToolRequest:
    system: str
    # the conversation so far, in the provider's message shape: user turns, the assistant's blocks as
    # `ToolTurn.content` returned them, tool results; never edited, only appended to
    messages: list[dict[str, Any]]
    tools: list[ToolSpec]
    max_tokens: int = 8_000
    effort: Effort | None = None
    # the most seconds the turn may take: the build's wall time left (CAU-2203), or the provider's default
    timeout: float | None = None


@dataclass(frozen=True)
class ToolTurn:
    content: list[dict[str, Any]]  # the assistant's blocks, to append to the history as they are
    text: str
    calls: list[ToolCall] = field(default_factory=list)
    stop_reason: str = "end_turn"
    # every input token the turn read, cached or not, and every output token it wrote (thinking included)
    input_tokens: int = 0
    output_tokens: int = 0


class TurnTimeoutError(Exception):
    """The model did not answer within the turn's `timeout`: the build's wall time is spent."""


@runtime_checkable
class ToolModel(Protocol):
    @property
    def provider(self) -> Provider: ...

    @property
    def model(self) -> str: ...

    def converse(self, req: ToolRequest) -> ToolTurn: ...


def as_tool_model(model: ModelService) -> ToolModel | None:
    """The model when it can hold a tool conversation; None for `NoModel` and the Databricks stub."""
    if model.provider == "none" or not isinstance(model, ToolModel):
        return None
    return model
