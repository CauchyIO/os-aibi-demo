"""The bounded loop and its budget: every cap stops the build, a low budget is said, tool errors go back."""

from __future__ import annotations

from typing import Any

import pytest

from bookdesk.agents.senior.loop import LOW_BUDGET, Budget, BuildError, ToolOutcome, run_loop
from bookdesk.dashboards.spec import BuildBudget
from bookdesk.model.tool_use import ToolSpec, ToolTurn

from .fakes import ReplayModel, turn

pytestmark = pytest.mark.unit

SPECS = [ToolSpec("look", "Look", {"type": "object"}), ToolSpec("done", "Finish", {"type": "object"})]


def look(_: dict[str, Any]) -> ToolOutcome:
    return ToolOutcome("rows")


def done(args: dict[str, Any]) -> ToolOutcome:
    return ToolOutcome("ok", done=True, value=args.get("v"))


def run(turns: list[ToolTurn], limits: BuildBudget | None = None, **tools: Any) -> tuple[Any, ReplayModel, Budget]:
    model = ReplayModel(turns)
    budget = Budget(limits or BuildBudget(), clock=lambda: 10.0)
    value = run_loop(
        name="test",
        model=model,
        system="system",
        opening="question",
        specs=SPECS,
        tools={"look": look, "done": done, **tools},
        finish="done",
        budget=budget,
        effort="low",
    )
    return value, model, budget


def test_runs_tools_until_the_finishing_tool_and_counts_what_it_spent() -> None:
    value, model, budget = run([turn(("look", {}), ("look", {})), turn(("done", {"v": 7}))])
    assert value == 7
    assert budget.cost().model_dump() == {"tool_calls": 3, "input_tokens": 2000, "output_tokens": 200, "seconds": 0.0}
    second = model.requests[1]
    assert second.effort == "low" and second.max_tokens == 8000
    results = second.messages[-1]["content"]
    assert [r["content"] for r in results] == ["rows", "rows"]  # both results in one user message


def test_stops_at_the_tool_call_cap_without_exceeding_it() -> None:
    with pytest.raises(BuildError, match="used its 2 tool calls"):
        run([turn(("look", {}), ("look", {})), turn(("look", {}))], BuildBudget(max_tool_calls=2))


def test_stops_when_the_output_budget_cannot_pay_for_a_turn() -> None:
    with pytest.raises(BuildError, match="too few for a proposal"):
        run([turn(("look", {}), output_tokens=2_000), turn(("done", {}))], BuildBudget(max_output_tokens=3_000))


def test_stops_when_the_input_budget_is_spent() -> None:
    with pytest.raises(BuildError, match="input tokens"):
        run([turn(("look", {}), input_tokens=6_000), turn(("done", {}))], BuildBudget(max_input_tokens=5_000))


def test_the_turn_cap_is_what_the_budget_still_holds() -> None:
    _, model, _ = run(
        [turn(("look", {}), output_tokens=1_000), turn(("done", {}))], BuildBudget(max_output_tokens=3_000)
    )
    assert model.requests[1].max_tokens == 2_000


def test_says_so_when_the_budget_runs_low() -> None:
    _, model, _ = run([turn(("look", {})), turn(("done", {}))], BuildBudget(max_tool_calls=5))
    assert model.requests[1].messages[-1]["content"][-1] == {"type": "text", "text": LOW_BUDGET}


def test_a_turn_without_a_tool_call_is_nudged_once_then_fails() -> None:
    value, model, _ = run([turn(), turn(("done", {"v": 1}))])
    assert value == 1 and "Call done now" in model.requests[1].messages[-1]["content"]
    with pytest.raises(BuildError, match="stopped without calling done"):
        run([turn(), turn()])


def test_a_reply_cut_at_its_cap_fails() -> None:
    cut = ToolTurn(content=[], text="", stop_reason="max_tokens", output_tokens=10)
    with pytest.raises(BuildError, match="cut at its output cap"):
        run([cut])


def test_an_unknown_tool_or_a_failing_tool_goes_back_as_an_error() -> None:
    def broken(_: dict[str, Any]) -> ToolOutcome:
        raise ValueError("no such column")

    _, model, _ = run([turn(("nope", {}), ("broken", {})), turn(("done", {}))], broken=broken)
    unknown, failed = model.requests[1].messages[-1]["content"]
    assert unknown["is_error"] and "There is no tool nope" in unknown["content"]
    assert failed["is_error"] and failed["content"] == "ValueError: no such column"


def test_a_finishing_turn_that_goes_over_the_budget_is_refused() -> None:
    with pytest.raises(BuildError, match="250,000 input tokens of 200,000"):
        run([turn(("done", {"v": 1}), input_tokens=250_000)])


def test_a_turn_without_a_tool_call_past_the_budget_is_refused_without_a_nudge() -> None:
    with pytest.raises(BuildError, match="input tokens"):
        run([turn(input_tokens=250_000), turn(("done", {}))])


# ---- OA-154 (CAU-2203): a cancel within one tool call, a turn within the wall time left ----------------------


class Clock:
    def __init__(self, now: float = 0.0) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now


def test_a_cancel_stops_at_the_next_tool_call_not_the_next_turn() -> None:
    from bookdesk.dashboards.builder import BuildCancelledError

    ran: list[str] = []
    cancel = {"now": False}

    def slow(_: dict[str, Any]) -> ToolOutcome:
        ran.append("slow")
        cancel["now"] = True  # the user cancels while this tool call runs
        return ToolOutcome("rows")

    def look_and_note(_: dict[str, Any]) -> ToolOutcome:
        ran.append("look")
        return ToolOutcome("rows")

    model = ReplayModel([turn(("slow", {}), ("look", {}), ("look", {})), turn(("done", {"v": 1}))])
    budget = Budget(BuildBudget(), clock=lambda: 0.0, stop=lambda: cancel["now"])
    with pytest.raises(BuildCancelledError):
        run_loop(
            name="test",
            model=model,
            system="s",
            opening="q",
            specs=SPECS,
            tools={"slow": slow, "look": look_and_note, "done": done},
            finish="done",
            budget=budget,
            effort=None,
        )
    assert ran == ["slow"] and budget.tool_calls == 1  # the two calls after the cancel never ran


def test_a_cancel_raised_inside_a_tool_is_not_turned_into_a_tool_error() -> None:
    from bookdesk.dashboards.builder import BuildCancelledError

    def stops(_: dict[str, Any]) -> ToolOutcome:
        raise BuildCancelledError("The build was cancelled")

    with pytest.raises(BuildCancelledError):
        run([turn(("stops", {})), turn(("done", {}))], stops=stops)


def test_the_turn_timeout_is_the_wall_time_left() -> None:
    clock = Clock(0.0)
    model = ReplayModel([turn(("look", {})), turn(("done", {"v": 1}))])

    def look_slowly(_: dict[str, Any]) -> ToolOutcome:
        clock.now += 70.0  # the tool takes 70 s of the build's 100
        return ToolOutcome("rows")

    run_loop(
        name="test",
        model=model,
        system="s",
        opening="q",
        specs=SPECS,
        tools={"look": look_slowly, "done": done},
        finish="done",
        budget=Budget(BuildBudget(max_seconds=100), clock=clock),
        effort=None,
    )
    assert [r.timeout for r in model.requests] == [100.0, 30.0]
    # a budget without wall time leaves the provider's own timeout; a child takes its parent's
    assert Budget(BuildBudget(), clock=clock).turn_seconds() is None
    parent = Budget(BuildBudget(max_seconds=50), clock=clock)
    assert Budget(BuildBudget(), clock=clock, parent=parent).turn_seconds() == 50.0
    clock.now += 49.5
    assert parent.turn_seconds() == 1.0  # never zero: the budget check refuses the turn after it


def test_a_turn_that_times_out_ends_the_build_on_its_budget() -> None:
    from bookdesk.model.tool_use import ToolRequest, TurnTimeoutError

    clock = Clock(0.0)

    class Hangs:
        provider = "anthropic"
        model = "hangs"

        def converse(self, req: ToolRequest) -> ToolTurn:
            assert req.timeout == 100.0
            clock.now += req.timeout  # the call is cut at its timeout, the build's wall time
            raise TurnTimeoutError("no answer")

    with pytest.raises(BuildError, match="over its budget") as err:
        run_loop(
            name="test",
            model=Hangs(),  # type: ignore[arg-type]
            system="s",
            opening="q",
            specs=SPECS,
            tools={"done": done},
            finish="done",
            budget=Budget(BuildBudget(max_seconds=100), clock=clock),
            effort=None,
        )
    assert "seconds of 100" in str(err.value)
    assert clock.now <= 100.0  # the build did not outlive its wall time
