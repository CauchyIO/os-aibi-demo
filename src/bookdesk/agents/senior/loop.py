"""
The bounded tool loop the senior analyst and its domain sub-agents run, and the one budget they share.

A build may spend `BUILD_BUDGET` (`bookdesk/dashboards/spec.py`: tool calls, input and output tokens,
and wall time when it names one) across every model turn of the senior and of the sub-agents it asks.
Each turn's output is capped at what is left; when little is left the tool results say so, so the agent
proposes with what it has; beyond the budget the build fails with `BuildError` rather than spend more.
A budget may have a `parent` (CAU-2184: each agent of the team has its own caps inside the build's
total, and every charge counts against both) and a `stop` hook asked before every turn and every tool call,
which ends a cancelled build with `BuildCancelledError` (CAU-2203: a cancel stops the build within one tool
call). A budget with wall time gives each turn the seconds it has left as the model call's timeout, so a turn
cannot outlive the budget by more than that call (a timeout ends the build on its budget). Each tool call is
an MLflow `TOOL` span with its input and the text the model got back.
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

import mlflow
from mlflow.entities import SpanType

from bookdesk.dashboards.builder import BuildCancelledError, BuildCost
from bookdesk.dashboards.spec import BUILD_BUDGET, BuildBudget
from bookdesk.jsonish import plain
from bookdesk.model.tool_use import Effort, ToolModel, ToolRequest, ToolSpec, TurnTimeoutError

# what one turn may write at most, whatever the budget still holds (a dashboard proposal fits in it)
MAX_TURN_TOKENS = 8_000
# below this, a turn cannot write a useful proposal: the build stops instead
MIN_TURN_TOKENS = 1_200
# the shortest timeout a turn is given when the wall time is nearly spent (the budget check refuses past it)
MIN_TURN_SECONDS = 1.0


class BuildError(Exception):
    """A build that cannot finish: no model, the budget spent, the guard refusing twice, the model stopping."""


@dataclass
class Budget:
    """What a build has spent, against its limits; shared by the senior and every sub-agent it asks."""

    limits: BuildBudget = BUILD_BUDGET
    clock: Callable[[], float] = time.monotonic
    tool_calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    model_turns: int = 0
    started: float = field(default=0.0)
    parent: Budget | None = None  # the build's total, charged with every charge of this budget
    stop: Callable[[], bool] | None = None  # asked before every turn: true ends the build as cancelled
    name: str = ""  # whose cap this is, as a refusal says it ("the designer's budget"); empty for the build's

    def __post_init__(self) -> None:
        self.started = self.clock()

    def charge_turn(self, input_tokens: int, output_tokens: int) -> None:
        self.model_turns += 1
        self.input_tokens += input_tokens
        self.output_tokens += output_tokens
        if self.parent is not None:
            self.parent.charge_turn(input_tokens, output_tokens)

    def charge_tool_call(self) -> None:
        """One more tool call, or BuildError when this budget or its parent has used its last."""
        for b in self._chain():
            if b.tool_calls >= b.limits.max_tool_calls:
                raise BuildError(f"The build has used its {b.limits.max_tool_calls} tool calls")
        for b in self._chain():
            b.tool_calls += 1

    def cancelled(self) -> bool:
        return any(b.stop is not None and b.stop() for b in self._chain())

    def check_cancelled(self) -> None:
        if self.cancelled():
            raise BuildCancelledError("The build was cancelled")

    def seconds_spent(self) -> str:
        """The wall time spent against the tightest limit, as the budget's stops say it."""
        timed = [b for b in self._chain() if b.limits.max_seconds]
        if not timed:
            return f"{round(self.clock() - self.started)} seconds"
        b = min(timed, key=lambda t: (t.limits.max_seconds or 0) - (t.clock() - t.started))
        return f"{round(b.clock() - b.started)} seconds of {b.limits.max_seconds:g}"

    def turn_seconds(self) -> float | None:
        """The wall time the next turn may take: what is left of the tightest budget with a limit, or None."""
        left = [b.limits.max_seconds - (b.clock() - b.started) for b in self._chain() if b.limits.max_seconds]
        return max(MIN_TURN_SECONDS, min(left)) if left else None

    def turn_tokens(self) -> int:
        """The output cap of the next turn, or BuildError when the build cannot afford one."""
        self.check_cancelled()
        over = self.over()
        if over:
            raise BuildError(f"The build is over its budget: {over}")
        left = min(MAX_TURN_TOKENS, *(b.limits.max_output_tokens - b.output_tokens for b in self._chain()))
        if left < MIN_TURN_TOKENS:
            raise BuildError(
                f"The build has {left} output tokens left of {self.limits.max_output_tokens}, too few for a proposal"
            )
        return left

    def over(self) -> str | None:
        for b in self._chain():
            found = b._over_own()
            if found:
                return found
        return None

    def _over_own(self) -> str | None:
        whose = f"{self.name}: " if self.name else ""  # an agent's own cap is named as the agent's (CAU-2203)
        if self.tool_calls > self.limits.max_tool_calls:
            return f"{whose}{self.tool_calls:,} tool calls of {self.limits.max_tool_calls:,}"
        if self.input_tokens > self.limits.max_input_tokens:
            return f"{whose}{self.input_tokens:,} input tokens of {self.limits.max_input_tokens:,}"
        if self.output_tokens > self.limits.max_output_tokens:
            return f"{whose}{self.output_tokens:,} output tokens of {self.limits.max_output_tokens:,}"
        if self.limits.max_seconds and self.clock() - self.started > self.limits.max_seconds:
            return f"{round(self.clock() - self.started)} seconds of {self.limits.max_seconds:g}"
        return None

    def low(self) -> bool:
        """Little enough left that the agent should propose now."""
        return any(
            b.tool_calls >= b.limits.max_tool_calls - 4
            or b.input_tokens >= 0.75 * b.limits.max_input_tokens
            or b.output_tokens >= 0.7 * b.limits.max_output_tokens
            or bool(b.limits.max_seconds and b.clock() - b.started >= 0.8 * b.limits.max_seconds)
            for b in self._chain()
        )

    def _chain(self) -> list[Budget]:
        out: list[Budget] = []
        b: Budget | None = self
        while b is not None:
            out.append(b)
            b = b.parent
        return out

    def cost(self) -> BuildCost:
        return BuildCost(
            tool_calls=self.tool_calls,
            input_tokens=self.input_tokens,
            output_tokens=self.output_tokens,
            seconds=round(self.clock() - self.started, 1),
        )


@dataclass(frozen=True)
class ToolOutcome:
    """What a tool hands back: the text the model reads, and for a finishing tool the value the loop returns."""

    text: str
    error: bool = False
    done: bool = False
    value: Any = None


Tool = Callable[[dict[str, Any]], ToolOutcome]

LOW_BUDGET = "The build budget is nearly spent: make your proposal now with what you have."


def run_loop(
    *,
    name: str,
    model: ToolModel,
    system: str,
    opening: str,
    specs: list[ToolSpec],
    tools: Mapping[str, Tool],
    finish: str,
    budget: Budget,
    effort: Effort | None,
) -> Any:
    """
    Runs the conversation until the `finish` tool succeeds and returns its value. Tool errors go back
    to the model as `is_error` results, so it can correct itself within the budget; a turn without a
    tool call is nudged once to call `finish`, a second one fails the build.
    """
    messages: list[dict[str, Any]] = [{"role": "user", "content": opening}]
    nudged = False
    while True:
        request = ToolRequest(
            system=system,
            messages=list(messages),
            tools=specs,
            max_tokens=budget.turn_tokens(),
            effort=effort,
            timeout=budget.turn_seconds(),
        )
        try:
            turn = model.converse(request)
        except TurnTimeoutError as err:  # the wall time ran out inside the turn: the budget's stop, said as one
            raise BuildError(f"The build is over its budget: {budget.over() or budget.seconds_spent()}") from err
        budget.charge_turn(turn.input_tokens, turn.output_tokens)
        messages.append({"role": "assistant", "content": turn.content})
        if turn.stop_reason == "max_tokens":
            raise BuildError(f"The {name} agent's reply was cut at its output cap")
        if not turn.calls:
            over = budget.over()
            if over:
                raise BuildError(f"The build is over its budget: {over}")
            if nudged:
                raise BuildError(f"The {name} agent stopped without calling {finish}")
            nudged = True
            messages.append({"role": "user", "content": f"Call {finish} now with your result."})
            continue
        results: list[dict[str, Any]] = []
        finished: ToolOutcome | None = None
        for call in turn.calls:
            budget.check_cancelled()  # a cancel stops the build at its next tool call, not its next turn
            budget.charge_tool_call()
            outcome = _call(tools, call.name, call.input)
            results.append(
                {"type": "tool_result", "tool_use_id": call.id, "content": outcome.text, "is_error": outcome.error}
            )
            if outcome.done and not outcome.error:
                finished = outcome
        over = budget.over()
        if over:  # also when the finishing turn is the one that went over: a result beyond the budget is refused
            raise BuildError(f"The build is over its budget: {over}")
        if finished is not None:
            return finished.value
        if budget.low():
            results.append({"type": "text", "text": LOW_BUDGET})
        messages.append({"role": "user", "content": results})


def _call(tools: Mapping[str, Tool], name: str, arguments: dict[str, Any]) -> ToolOutcome:
    with mlflow.start_span(name=name, span_type=SpanType.TOOL) as span:
        span.set_inputs(arguments)
        tool = tools.get(name)
        if tool is None:
            outcome = ToolOutcome(f"There is no tool {name}; use one of {', '.join(tools)}.", error=True)
        else:
            try:
                outcome = tool(arguments)
            except (BuildError, BuildCancelledError):
                raise
            except Exception as err:  # a tool's failure is the model's to correct, not the build's end
                outcome = ToolOutcome(f"{type(err).__name__}: {str(err)[:800]}", error=True)
        span.set_outputs({"text": outcome.text[:4_000], "error": outcome.error})
        return outcome


def compact(value: Any) -> str:
    """JSON for the model: no spaces, integral doubles as integers, non-ASCII kept, dates and decimals as text."""
    return json.dumps(plain(value), ensure_ascii=False, separators=(",", ":"), default=str)
