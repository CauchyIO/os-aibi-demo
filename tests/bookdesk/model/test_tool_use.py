"""One tool-use turn through the Anthropic SDK, against a fake client: what is sent, what comes back."""

from __future__ import annotations

from typing import Any

import pytest
from anthropic.types import Message

from bookdesk.model import AnthropicModel, ModelError, NoModel
from bookdesk.model.tool_use import ToolRequest, ToolSpec, as_tool_model

pytestmark = pytest.mark.unit


class FakeMessages:
    def __init__(self, reply: dict[str, Any]) -> None:
        self.reply = reply
        self.sent: dict[str, Any] = {}

    def create(self, **kwargs: Any) -> Message:
        self.sent = kwargs
        return Message.model_validate(self.reply)


class FakeClient:
    def __init__(self, reply: dict[str, Any]) -> None:
        self.messages = FakeMessages(reply)
        self.options: dict[str, Any] = {}

    def with_options(self, **options: Any) -> FakeClient:
        self.options = options
        return self


def reply(stop_reason: str = "tool_use") -> dict[str, Any]:
    return {
        "id": "msg_1",
        "type": "message",
        "role": "assistant",
        "model": "claude-sonnet-5-5",
        "stop_reason": stop_reason,
        "content": [
            {"type": "thinking", "thinking": "", "signature": "sig"},
            {"type": "text", "text": "Looking."},
            {"type": "tool_use", "id": "toolu_1", "name": "run_sql", "input": {"sql": "SELECT 1"}},
        ],
        "usage": {
            "input_tokens": 100,
            "output_tokens": 40,
            "cache_read_input_tokens": 900,
            "cache_creation_input_tokens": 50,
        },
    }


def model_with(fake: FakeClient) -> AnthropicModel:
    model = AnthropicModel("test-key-not-real")
    model.client = fake  # type: ignore[assignment]
    return model


def test_converse_sends_the_cached_system_the_tools_and_the_history_and_reads_the_turn() -> None:
    fake = FakeClient(reply())
    history = [{"role": "user", "content": "How is savings?"}]
    turn = model_with(fake).converse(
        ToolRequest(
            system="brief",
            messages=history,
            tools=[ToolSpec("run_sql", "Run SQL", {"type": "object"})],
            max_tokens=4_000,
            effort="low",
        )
    )
    sent = fake.messages.sent
    assert sent["system"] == [{"type": "text", "text": "brief", "cache_control": {"type": "ephemeral"}}]
    assert sent["tools"] == [{"name": "run_sql", "description": "Run SQL", "input_schema": {"type": "object"}}]
    assert sent["messages"] == history and sent["max_tokens"] == 4_000
    assert sent["output_config"] == {"effort": "low"} and sent["cache_control"] == {"type": "ephemeral"}
    assert fake.options["timeout"] >= 120
    assert turn.text == "Looking." and turn.stop_reason == "tool_use"
    assert [(c.id, c.name, c.input) for c in turn.calls] == [("toolu_1", "run_sql", {"sql": "SELECT 1"})]
    # the thinking block goes back unchanged with its signature, for the next turn's history
    assert turn.content[0] == {"type": "thinking", "thinking": "", "signature": "sig"}
    # cached reads and writes count as input: the budget is what the turn read
    assert (turn.input_tokens, turn.output_tokens) == (1_050, 40)


def test_converse_without_effort_sends_none_and_a_refusal_is_an_error() -> None:
    fake = FakeClient(reply())
    model_with(fake).converse(ToolRequest(system="s", messages=[], tools=[]))
    assert "output_config" not in fake.messages.sent or not isinstance(fake.messages.sent["output_config"], dict)
    with pytest.raises(ModelError, match="declined"):
        model_with(FakeClient(reply("refusal"))).converse(ToolRequest(system="s", messages=[], tools=[]))


def test_only_a_configured_model_holds_a_tool_conversation() -> None:
    assert as_tool_model(NoModel()) is None
    model = AnthropicModel("test-key-not-real")
    assert as_tool_model(model) is model


# ---- the turn bound by the build's wall time (CAU-2203, OA-154) ---------------------------------------------


class Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


class Scripted(FakeClient):
    """Each call takes `seconds` of the clock, then raises or replies in order."""

    def __init__(self, clock: Clock, outcomes: list[Any], seconds: float = 1.0) -> None:
        super().__init__(reply())
        self.clock = clock
        self.outcomes = list(outcomes)
        self.seconds = seconds
        self.timeouts: list[float] = []
        outer = self

        class Messages:
            def create(self, **kwargs: Any) -> Message:
                outer.timeouts.append(outer.options["timeout"])
                assert outer.options["max_retries"] == 0  # the SDK's retries would each take the whole timeout
                outer.clock.now += outer.seconds
                out = outer.outcomes.pop(0)
                if isinstance(out, Exception):
                    raise out
                return Message.model_validate(reply())

        self.messages = Messages()  # type: ignore[assignment]


def _timeout_error() -> Exception:
    import anthropic
    import httpx2  # anthropic's own HTTP client since 1.x; the hook's mypy sees httpx too since CAU-2218 (mcp)

    return anthropic.APITimeoutError(request=httpx2.Request("POST", "https://api.example/v1/messages"))


def _overloaded() -> Exception:
    import anthropic
    import httpx2

    request = httpx2.Request("POST", "https://api.example/v1/messages")
    return anthropic.InternalServerError("overloaded", response=httpx2.Response(529, request=request), body=None)


def deadline_model(fake: Scripted, clock: Clock) -> AnthropicModel:
    model = AnthropicModel("test-key-not-real", monotonic=clock, sleep=lambda s: setattr(clock, "now", clock.now + s))
    model.client = fake  # type: ignore[assignment]
    return model


def test_a_turn_with_a_timeout_takes_at_most_the_time_left() -> None:
    from bookdesk.model.tool_use import TurnTimeoutError

    clock = Clock()
    fake = Scripted(clock, [_timeout_error()], seconds=40.0)
    with pytest.raises(TurnTimeoutError):
        deadline_model(fake, clock).converse(ToolRequest(system="s", messages=[], tools=[], timeout=40.0))
    assert fake.timeouts == [40.0] and clock.now <= 40.0


def test_a_busy_model_is_retried_only_inside_the_deadline() -> None:
    clock = Clock()
    fake = Scripted(clock, [_overloaded(), _reply_ok()], seconds=10.0)
    turn = deadline_model(fake, clock).converse(ToolRequest(system="s", messages=[], tools=[], timeout=60.0))
    assert turn.calls and len(fake.timeouts) == 2
    assert fake.timeouts[1] < fake.timeouts[0] and clock.now <= 60.0  # the retry had only what was left
    # with too little left for a retry, the error is the turn's
    clock2 = Clock()
    tight = Scripted(clock2, [_overloaded(), _reply_ok()], seconds=8.0)
    import anthropic

    with pytest.raises(anthropic.InternalServerError):
        deadline_model(tight, clock2).converse(ToolRequest(system="s", messages=[], tools=[], timeout=10.0))


def _reply_ok() -> str:
    return "ok"
