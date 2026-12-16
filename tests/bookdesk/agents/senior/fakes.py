"""
Fakes for the senior analyst's tests: a model that replays tool turns, a query service that replays
recorded rows (or answers from a table of rules), and the recorded live conversation under
tests/bookdesk/agents/fixtures/senior/. No fake reaches a model, a workspace or the generated data.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any, Literal

from bookdesk.agents.senior import SeniorAnalyst, senior_from_banks
from bookdesk.model.tool_use import ToolCall, ToolRequest, ToolTurn

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "senior"
RECORDED = FIXTURES / "cauchy_deposit_outflow.json"


def turn(*calls: tuple[str, dict[str, Any]], input_tokens: int = 1_000, output_tokens: int = 100) -> ToolTurn:
    made = [ToolCall(id=f"toolu_{i}_{name}", name=name, input=args) for i, (name, args) in enumerate(calls)]
    return ToolTurn(
        content=[{"type": "tool_use", "id": c.id, "name": c.name, "input": c.input} for c in made],
        text="",
        calls=made,
        stop_reason="tool_use" if made else "end_turn",
        input_tokens=input_tokens,
        output_tokens=output_tokens,
    )


class ReplayModel:
    """Hands back the given turns in order and keeps every request it was sent."""

    provider: Literal["anthropic"] = "anthropic"

    def __init__(self, turns: list[ToolTurn], model: str = "fake-model") -> None:
        self.model = model
        self.turns = list(turns)
        self.requests: list[ToolRequest] = []

    def converse(self, req: ToolRequest) -> ToolTurn:
        self.requests.append(req)
        if not self.turns:
            raise AssertionError("the agent asked for more turns than were recorded")
        return self.turns.pop(0)

    # the ModelService half, which the analyst never calls
    def complete(self, req: Any) -> Any:
        raise AssertionError("complete is not used")

    def complete_json(self, req: Any, schema: Any) -> Any:
        raise AssertionError("complete_json is not used")


Rule = Callable[[str, str, dict[str, Any]], list[dict[str, Any]] | None]


class RuleService:
    """Answers each statement with the first rule that returns rows; keeps every call."""

    source: Literal["duckdb"] = "duckdb"

    def __init__(self, *rules: Rule) -> None:
        self.rules = rules
        self.calls: list[tuple[str, str, dict[str, Any]]] = []

    def _answer(self, kind: str, what: str, parameters: dict[str, Any] | None) -> list[dict[str, Any]]:
        self.calls.append((kind, what, dict(parameters or {})))
        for rule in self.rules:
            rows = rule(kind, what, dict(parameters or {}))
            if rows is not None:
                return rows
        raise AssertionError(f"no rule answers {kind} {what[:80]}")

    def run_query(self, profile: str, query_key: str, parameters: dict[str, Any] | None = None) -> list[dict[str, Any]]:
        return self._answer("query", query_key, parameters)

    def run_sql(self, profile: str, sql: str, parameters: dict[str, Any] | None = None) -> list[dict[str, Any]]:
        return self._answer("sql", sql, parameters)

    def close(self) -> None:
        pass


def book_rule(kind: str, what: str, parameters: dict[str, Any]) -> list[dict[str, Any]] | None:
    """The two statements `read_book` sends: a few columns and no hinted values."""
    if "information_schema" in what:
        return [
            {"table_name": "accounts", "column_name": "product", "data_type": "VARCHAR"},
            {"table_name": "account_balances_monthly", "column_name": "month", "data_type": "VARCHAR"},
            {"table_name": "account_balances_monthly", "column_name": "net_flow", "data_type": "DOUBLE"},
        ]
    if "UNION ALL" in what or "AS hints" in what:
        return [{"t": "accounts", "c": "product", "v": "savings"}]
    return None


class ReplayService:
    """Replays the recorded statements in order, checking each is the one the agent sent then."""

    source: Literal["duckdb"] = "duckdb"

    def __init__(self, queries: list[dict[str, Any]]) -> None:
        self.queries = list(queries)
        self.calls = 0

    def _next(self, kind: str, what: str, parameters: dict[str, Any] | None) -> list[dict[str, Any]]:
        if not self.queries:
            raise AssertionError(f"more statements than recorded: {what[:80]}")
        q = self.queries.pop(0)
        recorded = q["key"] if q["kind"] == "query" else q["sql"]
        assert (q["kind"], recorded, q["parameters"]) == (kind, what, dict(parameters or {}))
        self.calls += 1
        rows: list[dict[str, Any]] = q["rows"]
        return rows

    def run_query(self, profile: str, query_key: str, parameters: dict[str, Any] | None = None) -> list[dict[str, Any]]:
        return self._next("query", query_key, parameters)

    def run_sql(self, profile: str, sql: str, parameters: dict[str, Any] | None = None) -> list[dict[str, Any]]:
        return self._next("sql", sql, parameters)

    def close(self) -> None:
        pass


def recorded() -> dict[str, Any]:
    data: dict[str, Any] = json.loads(RECORDED.read_text(encoding="utf-8"))
    return data


def recorded_turns(data: dict[str, Any]) -> list[ToolTurn]:
    return [
        turn(
            *((c["name"], c["input"]) for c in t["calls"]),
            input_tokens=t["input_tokens"],
            output_tokens=t["output_tokens"],
        )
        for t in data["turns"]
    ]


def analyst(service: Any, model: Any, clock: datetime, **options: Any) -> SeniorAnalyst:
    return senior_from_banks(service, model, clock=lambda: clock, **options)
