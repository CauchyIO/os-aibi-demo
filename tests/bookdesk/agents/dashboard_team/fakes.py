"""
Fakes for the dashboard team's tests: scripted conversations (each agent's turns, in the order the
orchestrator asks them) over a query service that answers from rules, and the recorded live builds under
tests/fixtures/dashboard_team/ replayed turn by turn and statement by statement. No fake reaches a model,
a workspace or the generated data.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from bookdesk.agents.dashboard_team import DashboardTeam, team_from_banks
from bookdesk.dashboards.builder import BuildEvent
from bookdesk.model.tool_use import ToolTurn

from ..senior.fakes import ReplayModel, RuleService, book_rule, turn

__all__ = ["RecordedService", "ReplayModel", "RuleService", "book_rule", "turn"]


class RecordedStatementError(Exception):
    """A statement that failed when the build was recorded fails the same way when it is replayed."""


class RecordedService:
    """Replays the recorded statements in order, checking each is the one the team sent then; a recorded
    failure is raised again, so the agent reads the same error it read live."""

    source = "duckdb"

    def __init__(self, statements: list[dict[str, Any]]) -> None:
        self.statements = list(statements)
        self.calls = 0

    def _next(self, kind: str, what: str, parameters: dict[str, Any] | None) -> list[dict[str, Any]]:
        if not self.statements:
            raise AssertionError(f"more statements than recorded: {what[:80]}")
        s = self.statements.pop(0)
        recorded = s["key"] if s["kind"] == "query" else s["sql"]
        assert (s["kind"], recorded, s["parameters"]) == (kind, what, dict(parameters or {})), what[:120]
        self.calls += 1
        if "error" in s:
            raise RecordedStatementError(s["error"])
        rows: list[dict[str, Any]] = s["rows"]
        return rows

    def run_query(self, profile: str, query_key: str, parameters: dict[str, Any] | None = None) -> list[dict[str, Any]]:
        return self._next("query", query_key, parameters)

    def run_sql(self, profile: str, sql: str, parameters: dict[str, Any] | None = None) -> list[dict[str, Any]]:
        return self._next("sql", sql, parameters)

    def close(self) -> None:
        pass


RECORDED = Path(__file__).resolve().parents[3] / "fixtures" / "dashboard_team"
CLOCK = datetime(2026, 10, 15, 9, 0, tzinfo=UTC)  # a refresh now reads 2026-09

FLOW_ROWS = [
    {"month": m, "product": p, "net_flow": v, "end_balance": 1_000_000.0, "accounts": 10}
    for m, vals in (("2026-07", (-120.0, 40.0)), ("2026-08", (-300.0, 35.0)), ("2026-09", (-260.0, 20.0)))
    for p, v in zip(("savings", "investment"), vals, strict=True)
]
PERCENT_ROWS = [
    {"month": m, "competitor_share": v} for m, v in (("2026-07", 12.5), ("2026-08", 18.0), ("2026-09", 16.4))
]
SHARE_ROWS = [
    {"month": m, "competitor_share": v} for m, v in (("2026-07", 0.125), ("2026-08", 0.18), ("2026-09", 0.164))
]
EIGHT_PRODUCTS = [
    {"month": m, "product": f"product_{i}", "net_flow": float(i * 10), "end_balance": 1.0, "accounts": 1}
    for m in ("2026-08", "2026-09")
    for i in range(8)
]

PERCENT_SQL = "SELECT month, ROUND(100.0 * moved / book, 1) AS competitor_share FROM shares"
YEAR_SHARE_SQL = (
    "SELECT month, ROUND(moved / book, 3) AS competitor_share, prior AS competitor_share_year_earlier FROM shares"
)
SHARE_SQL = "SELECT month, ROUND(moved / book, 3) AS competitor_share FROM shares"


def flow_rule(
    rows: list[dict[str, Any]] = FLOW_ROWS,
) -> Callable[[str, str, dict[str, Any]], list[dict[str, Any]] | None]:
    def rule(kind: str, what: str, parameters: dict[str, Any]) -> list[dict[str, Any]] | None:
        if kind == "query" and what == "deposit_net_flow_by_product_month":
            return rows
        if kind == "sql" and "100.0 * moved" in what:
            return PERCENT_ROWS
        if kind == "sql" and "competitor_share_year_earlier" in what:
            return [{**r, "competitor_share_year_earlier": 0.1} for r in SHARE_ROWS]
        if kind == "sql" and "ROUND(moved / book, 3)" in what:
            return SHARE_ROWS
        return None

    return rule


def service(rows: list[dict[str, Any]] = FLOW_ROWS) -> RuleService:
    return RuleService(book_rule, flow_rule(rows))


def team(svc: Any, model: Any, **options: Any) -> DashboardTeam:
    return team_from_banks(svc, model, clock=lambda: CLOCK, **options)


# ---- scripted turns ------------------------------------------------------------------------------

FLOW = {
    "key": "flow",
    "name": "Net flow by product",
    "definition": "Money in minus money out per product and month",
    "window": "The last three months",
    "unit": "money",
    "grain": "month",
    "saved_query": "deposit_net_flow_by_product_month",
}
SHARE = {
    "key": "share",
    "name": "Share of outflow to competitors",
    "definition": "Money moved to other banks over all money that left",
    "window": "The last three months",
    "unit": "share",
    "grain": "month",
}
BRIEF = {
    "purpose": "Where deposits leave and how much goes to competitors",
    "audience": "The head of deposits",
    "decision": "Whether to reprice savings",
    "reading": "Read as the last three months of net flow by product and the competitor share of outflow.",
    "metrics": [FLOW, SHARE],
}


def brief_turn(brief: dict[str, Any] = BRIEF) -> ToolTurn:
    return turn(("write_brief", brief), input_tokens=4_000, output_tokens=300)


def queries_turn(
    share_sql: str = PERCENT_SQL, only: tuple[str, ...] = ("flow", "share"), flow_sql: str | None = None
) -> ToolTurn:
    flow_source: dict[str, Any] = (
        {"sql": flow_sql, "query_keys": ["deposit_net_flow_by_product_month"]}
        if flow_sql
        else {"query_key": "deposit_net_flow_by_product_month"}
    )
    queries = {
        "flow": {
            "metric": "flow",
            **flow_source,
            "columns": ["month", "product", "net_flow"],
            "value_columns": ["net_flow"],
        },
        "share": {
            "metric": "share",
            "sql": share_sql,
            "columns": ["month", "competitor_share"],
            "value_columns": ["competitor_share"],
            "query_keys": ["outflow_summary"],
        },
    }
    return turn(("submit_queries", {"queries": [queries[k] for k in only]}), input_tokens=6_000, output_tokens=400)


def _context(unit: str) -> dict[str, Any]:
    return {
        "computed": "As the query computes it",
        "columns": ["month"],
        "window": "The last three months",
        "unit": unit,
        "direction": "higher",
        "how_to_read": "Read left to right",
    }


def design_turn(
    flow_title: str = "Savings lose money every month while investment holds steady",
    flow_chart: str = "month_line",
    share_title: str = "A growing part of the outflow goes to competitors",
    one_row: bool = True,
    flow_max_rows: int | None = None,
    share_chart: str = "month_line",
) -> ToolTurn:
    flow_tile: dict[str, Any] = {
        "tile_id": "flow_by_product",
        "metric": "flow",
        "title": flow_title,
        "chart": flow_chart,
        "encoding": {"x": "month", "y": ["net_flow"], "series": "product"}
        if flow_chart != "table"
        else {"columns": ["month", "product", "net_flow"]},
        "format": {"unit": "money"},
        "context": _context("euros"),
        **({"max_rows": flow_max_rows} if flow_max_rows else {}),
    }
    share_tile = {
        "tile_id": "competitor_share",
        "metric": "share",
        "title": share_title,
        "chart": share_chart,
        "encoding": {"x": "month", "y": ["competitor_share"]}
        if share_chart != "kpi"
        else {"value": "competitor_share"},
        "format": {"unit": "share"},
        "context": _context("a share"),
    }
    layout = (
        [{"tiles": ["flow_by_product", "competitor_share"]}]
        if one_row
        else [{"tiles": ["flow_by_product"]}, {"tiles": ["competitor_share"]}]
    )
    return turn(
        (
            "submit_design",
            {
                "title": "Savings outflow and where it goes",
                "tiles": [flow_tile, share_tile],
                "layout": layout,
                "context": {"purpose": "The deposits outflow", "how_to_read": "Flow first, then the share"},
            },
        ),
        input_tokens=8_000,
        output_tokens=1_500,
    )


def review_turn(*findings: dict[str, Any], summary: str = "The dashboard answers the question.") -> ToolTurn:
    return turn(
        ("submit_review", {"findings": list(findings), "summary": summary}), input_tokens=5_000, output_tokens=200
    )


def model_finding(
    topic: str, severity: str = "blocking", owner: str = "designer", tile: str | None = "flow_by_product"
) -> dict[str, Any]:
    return {"owner": owner, "severity": severity, "tile_id": tile, "text": f"Fix {topic}.", "topic": topic}


def agents_asked(model: ReplayModel) -> list[str]:
    """Which agent each model turn served, read from the first words of its system prompt."""
    out = []
    for r in model.requests:
        for name, word in (
            ("interpreter", "You are the interpreter"),
            ("sql_engineer", "You are the SQL engineer"),
            ("designer", "You are the designer"),
            ("reviewer", "You are the reviewer"),
        ):
            if r.system.startswith(word):
                out.append(name)
    return out


class Lines:
    """Collects the status lines a build emits."""

    def __init__(self) -> None:
        self.events: list[BuildEvent] = []

    def __call__(self, event: BuildEvent) -> None:
        self.events.append(event)

    @property
    def texts(self) -> list[str]:
        return [e.text for e in self.events]


def recorded(name: str) -> dict[str, Any]:
    data: dict[str, Any] = json.loads((RECORDED / name).read_text(encoding="utf-8"))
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


# ---- a book with an acquired bank (CAU-2203): its arrival month is read once per build ------------------------

ARRIVAL = "2026-08"  # inside FLOW_ROWS' months (2026-07 to 2026-09), so a series over them crosses it
SPLIT_SQL = (
    "SELECT month, product, SUM(net_flow) AS net_flow FROM v_monthly_deposits "
    "WHERE origin NOT LIKE 'acquired:%' GROUP BY ALL ORDER BY 1, 2"
)


def acquired_book_rule(kind: str, what: str, parameters: dict[str, Any]) -> list[dict[str, Any]] | None:
    """A book whose accounts include an acquired bank's, arriving in `ARRIVAL`; the split query answers too."""
    if "information_schema" in what:
        return [
            {"table_name": "accounts", "column_name": "account_id", "data_type": "VARCHAR"},
            {"table_name": "accounts", "column_name": "product", "data_type": "VARCHAR"},
            {"table_name": "accounts", "column_name": "origin", "data_type": "VARCHAR"},
            {"table_name": "v_monthly_deposits", "column_name": "month", "data_type": "VARCHAR"},
            {"table_name": "v_monthly_deposits", "column_name": "origin", "data_type": "VARCHAR"},
        ]
    if "AS hints" in what:
        return [
            {"t": "accounts", "c": "origin", "v": "acquired:Old Bank"},
            {"t": "accounts", "c": "origin", "v": "legacy"},
        ]
    if "first_month" in what:
        return [{"origin": "acquired:Old Bank", "first_month": ARRIVAL}]
    if kind == "sql" and SPLIT_SQL in what:
        return FLOW_ROWS
    return None


def acquired_service() -> RuleService:
    return RuleService(acquired_book_rule, flow_rule())
