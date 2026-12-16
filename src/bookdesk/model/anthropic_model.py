"""
Claude through the official Anthropic SDK: the Anthropic API with a key, or Databricks-hosted Claude through
Unity Gateway's native Messages API with the client `bookdesk/model/gateway.py` builds (provider `databricks`,
CAU-2386). The system prompt is sent as a cached block (it is the stable part of every call: the agent's brief,
the bank's schema); structured replies go through `messages.parse` so the JSON validates against the caller's
pydantic schema; `converse` is one turn of a tool conversation (`bookdesk/model/tool_use.py`).
"""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import Any, cast

import anthropic
from anthropic import Omit, omit
from anthropic.types import MessageParam, OutputConfigParam, TextBlockParam, ToolParam

from bookdesk.model.model_service import ModelError, ModelRequest, ModelResponse, Provider, StructuredResponse, T
from bookdesk.model.tool_use import ToolCall, ToolRequest, ToolTurn, TurnTimeoutError

DEFAULT_ANTHROPIC_MODEL = "claude-sonnet-5-5"
# a tool turn may write a whole dashboard; the client's 60 s suits the one-shot calls only
TOOL_TURN_TIMEOUT_S = 300.0
# a turn bound by the build's wall time (`ToolRequest.timeout`) retries a busy or failed call itself, inside its
# deadline: the SDK's own retries would each take the whole timeout again (CAU-2203)
DEADLINE_RETRIES = 2
MIN_RETRY_SECONDS = 5.0


def _retryable(err: Exception) -> bool:
    """What the SDK itself retries: a connection that failed (not one that timed out), 408, 409, 429 and 5xx."""
    if isinstance(err, anthropic.APITimeoutError):
        return False
    if isinstance(err, anthropic.APIConnectionError):
        return True
    return isinstance(err, anthropic.APIStatusError) and (err.status_code in (408, 409, 429) or err.status_code >= 500)


class AnthropicModel:
    def __init__(
        self,
        api_key: str | None = None,
        model: str = DEFAULT_ANTHROPIC_MODEL,
        monotonic: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
        *,
        client: anthropic.Anthropic | None = None,
        provider: Provider = "anthropic",
    ) -> None:
        """With `api_key`, the Anthropic API; with `client`, the client given (Unity Gateway's, `gateway.py`)."""
        if client is None:
            if not api_key:
                raise ModelError("AnthropicModel needs an API key or a client")
            client = anthropic.Anthropic(api_key=api_key, max_retries=2, timeout=60.0)
        self.client = client
        self.provider: Provider = provider
        self.model = model
        self._monotonic = monotonic
        self._sleep = sleep

    def _system(self, req: ModelRequest) -> list[dict[str, Any]]:
        text = f"{req.system}\n\nReply with one JSON object and nothing else." if req.json else req.system
        return [{"type": "text", "text": text, "cache_control": {"type": "ephemeral"}}]

    def complete(self, req: ModelRequest) -> ModelResponse:
        res = self.client.messages.create(
            model=self.model,
            max_tokens=req.max_tokens,
            system=self._system(req),  # type: ignore[arg-type]
            messages=[{"role": "user", "content": req.user}],
        )
        text = "".join(block.text for block in res.content if block.type == "text")
        if not text:
            raise ModelError(f"The model returned no text (stop reason {res.stop_reason})")
        return ModelResponse(text=text, input_tokens=res.usage.input_tokens, output_tokens=res.usage.output_tokens)

    def complete_json(self, req: ModelRequest, schema: type[T]) -> StructuredResponse[T]:
        res = self.client.messages.parse(
            model=self.model,
            max_tokens=req.max_tokens,
            system=self._system(req),  # type: ignore[arg-type]
            messages=[{"role": "user", "content": req.user}],
            output_format=schema,
        )
        if res.parsed_output is None:
            raise ModelError(f"The model returned no structured reply (stop reason {res.stop_reason})")
        return StructuredResponse(
            value=res.parsed_output, input_tokens=res.usage.input_tokens, output_tokens=res.usage.output_tokens
        )

    def converse(self, req: ToolRequest) -> ToolTurn:
        """One turn: the cached system block and tools, the append-only history, and an automatic cache point
        on the history's last block, so each turn of a loop pays for its new blocks only."""
        system: list[TextBlockParam] = [{"type": "text", "text": req.system, "cache_control": {"type": "ephemeral"}}]
        tools: list[ToolParam] = [
            {"name": t.name, "description": t.description, "input_schema": t.input_schema} for t in req.tools
        ]
        output_config: OutputConfigParam | Omit = {"effort": req.effort} if req.effort else omit

        def create(timeout: float, retries: int) -> Any:
            return self.client.with_options(timeout=timeout, max_retries=retries).messages.create(
                model=self.model,
                max_tokens=req.max_tokens,
                system=system,
                tools=tools,
                messages=cast(list[MessageParam], req.messages),
                cache_control={"type": "ephemeral"},
                output_config=output_config,
            )

        res = create(TOOL_TURN_TIMEOUT_S, 2) if req.timeout is None else self._within(req.timeout, create)
        if res.stop_reason == "refusal":
            raise ModelError("The model declined the request")
        usage = res.usage
        read = usage.input_tokens + (usage.cache_read_input_tokens or 0) + (usage.cache_creation_input_tokens or 0)
        return ToolTurn(
            content=[block.model_dump(mode="json", exclude_none=True) for block in res.content],
            text="".join(block.text for block in res.content if block.type == "text"),
            calls=[
                ToolCall(id=block.id, name=block.name, input=dict(cast(dict[str, Any], block.input)))
                for block in res.content
                if block.type == "tool_use"
            ],
            stop_reason=str(res.stop_reason),
            input_tokens=read,
            output_tokens=usage.output_tokens,
        )

    def _within(self, seconds: float, create: Callable[[float, int], Any]) -> Any:
        """
        One turn that ends by its deadline: each attempt's timeout is the time left, and a busy or failed call
        is tried again only while enough is left. A timeout is `TurnTimeoutError`: the build's wall time is spent.
        """
        deadline = self._monotonic() + max(1.0, min(seconds, TOOL_TURN_TIMEOUT_S))
        attempt = 0
        while True:
            left = deadline - self._monotonic()
            if left <= 0:
                raise TurnTimeoutError(f"The model did not answer within {seconds:.0f} seconds")
            try:
                return create(left, 0)
            except anthropic.APITimeoutError as err:
                raise TurnTimeoutError(f"The model did not answer within {seconds:.0f} seconds") from err
            except Exception as err:
                pause = min(2.0**attempt, 8.0)
                left = deadline - self._monotonic()
                if not _retryable(err) or attempt >= DEADLINE_RETRIES or left - pause < MIN_RETRY_SECONDS:
                    raise
                attempt += 1
                self._sleep(pause)
