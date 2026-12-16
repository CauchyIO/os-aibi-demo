"""
The senior analyst over a replayed model: the recorded live build gives the same valid specification;
an invented figure in a title is sent back once, then fails; DDL never reaches a tile; an edit keeps
the dashboard's tiles and question; without a model nothing is called.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pytest

from bookdesk.agents.senior import BuildError
from bookdesk.agents.senior.analyst import GUARD_NOTE
from bookdesk.banks import query_catalog
from bookdesk.dashboards.spec import BUILD_BUDGET, canonical_json, parse_spec
from bookdesk.model import NoModel

from .fakes import ReplayModel, ReplayService, RuleService, analyst, book_rule, recorded, recorded_turns, turn

pytestmark = pytest.mark.unit

QUESTION = "Show me deposit outflow by product since the rate cut, and which customers left"
CLOCK = datetime(2026, 10, 20, 7, 0, tzinfo=UTC)
FLOW_SQL = "SELECT month, net_flow FROM account_balances_monthly WHERE month >= :month_from"
FLOW_ROWS = [{"month": "2026-08", "net_flow": -1200}, {"month": "2026-09", "net_flow": -800}]


def flow_rule(kind: str, what: str, parameters: dict[str, Any]) -> list[dict[str, Any]] | None:
    return FLOW_ROWS if kind == "sql" and "net_flow FROM account_balances_monthly" in what else None


def tile(title: str, sql: str = FLOW_SQL, tile_id: str = "flow") -> dict[str, Any]:
    return {
        "tile_id": tile_id,
        "title": title,
        "chart": "month_bars",
        "sql": sql,
        "parameters": {"month_from": "{as_of-1}"},
        "encoding": {"x": "month", "y": ["net_flow"]},
        "format": {"unit": "money"},
        "query_keys": ["deposit_net_flow_by_product_month"],
        "context": {
            "computed": "Net flow per month",
            "columns": ["month", "net_flow"],
            "window": "The last two months",
            "unit": "The bank's currency",
            "direction": "higher",
            "how_to_read": "Below zero is money leaving",
        },
    }


def proposal(title: str, tiles: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "title": title,
        "question_reading": "Read as the last two months of savings flow.",
        "tiles": tiles,
        "layout": [{"tiles": [t.get("tile_id") or t.get("use") for t in tiles]}],
        "context": {"purpose": "For the treasurer", "how_to_read": "Read the flow"},
    }


def test_the_recorded_build_replays_into_the_same_valid_specification() -> None:
    data = recorded()
    service = ReplayService(data["queries"])
    model = ReplayModel(recorded_turns(data), model=data["model"])
    clock = datetime.fromisoformat(data["clock"])
    result = analyst(service, model, clock).build(bank="cauchy", owner="ann@bank.example", question=data["question"])

    assert result.spec == parse_spec(data["result"]["spec"])
    assert canonical_json(result.spec) == canonical_json(parse_spec(data["result"]["spec"]))
    assert result.note == data["result"]["note"]
    assert not model.turns and not service.queries  # every recorded turn and statement was used, in order
    # AC1: at least two tiles, each naming the saved queries it reads or derives from, all of them the bank's
    assert len(result.spec.tiles) >= 2
    bank_queries = query_catalog().for_bank("cauchy")
    for t in result.spec.tiles:
        assert t.provenance.query_keys and set(t.provenance.query_keys) <= set(bank_queries)
        assert t.provenance.written_by == "agent" and t.provenance.built_as_of == "2026-09"
    assert result.spec.provenance.question_reading == result.note
    # AC4: what the build cost is the sum of what the turns read and wrote, within the budget
    assert result.cost.input_tokens == sum(t["input_tokens"] for t in data["turns"])
    assert result.cost.output_tokens == sum(t["output_tokens"] for t in data["turns"])
    assert result.cost.tool_calls == sum(len(t["calls"]) for t in data["turns"])
    assert result.cost.tool_calls <= BUILD_BUDGET.max_tool_calls
    assert result.cost.input_tokens <= BUILD_BUDGET.max_input_tokens
    assert result.cost.output_tokens <= BUILD_BUDGET.max_output_tokens
    # the senior's system prompt carries the bank, the schema and the domains; the sub-agent's its queries
    senior_system, domain_system = model.requests[0].system, model.requests[2].system
    assert "account_balances_monthly:\n- account_id varchar" in senior_system and "- deposits:" in senior_system
    assert "outflow_customers:" in domain_system and "deposit_net_flow_by_product_month:" in domain_system


def test_without_a_model_the_builder_refuses_before_any_call() -> None:
    service = RuleService()
    with pytest.raises(BuildError, match="No model is configured"):
        analyst(service, NoModel(), CLOCK).build(bank="cauchy", owner="ann@bank.example", question=QUESTION)
    assert service.calls == []


def test_an_invented_figure_in_a_title_is_sent_back_once_and_the_rewrite_carries_the_guard_note() -> None:
    model = ReplayModel(
        [
            turn(("propose_dashboard", proposal("Savings flow", [tile("Savings fell by 987654 last month")]))),
            turn(
                ("propose_dashboard", proposal("Savings flow", [tile("Savings kept leaving in the last two months")]))
            ),
        ]
    )
    result = analyst(RuleService(book_rule, flow_rule), model, CLOCK).build(
        bank="cauchy", owner="ann@bank.example", question="How is savings flowing?"
    )
    first_reply = model.requests[1].messages[-1]["content"][0]
    assert first_reply["is_error"] and "987654" in first_reply["content"] and "only retry" in first_reply["content"]
    assert result.spec.tile("flow").provenance.guard_note == GUARD_NOTE
    assert result.spec.tile("flow").title == "Savings kept leaving in the last two months"


def test_a_figure_from_the_data_is_allowed_in_a_title() -> None:
    model = ReplayModel([turn(("propose_dashboard", proposal("Savings flow", [tile("Savings lost 1,200 in August")])))])
    result = analyst(RuleService(book_rule, flow_rule), model, CLOCK).build(
        bank="cauchy", owner="ann@bank.example", question="How is savings flowing?"
    )
    assert result.spec.tile("flow").provenance.guard_note is None


def test_a_second_invented_figure_fails_the_build() -> None:
    model = ReplayModel(
        [
            turn(("propose_dashboard", proposal("Savings flow", [tile("Savings fell by 987654")]))),
            turn(("propose_dashboard", proposal("Savings flow", [tile("Savings fell by 876543")]))),
        ]
    )
    with pytest.raises(BuildError, match="number guard refused the titles twice"):
        analyst(RuleService(book_rule, flow_rule), model, CLOCK).build(
            bank="cauchy", owner="ann@bank.example", question="How is savings flowing?"
        )


def test_ddl_in_a_tile_is_refused_and_never_runs() -> None:
    service = RuleService(book_rule, flow_rule)
    model = ReplayModel(
        [
            turn(("propose_dashboard", proposal("Savings flow", [tile("Savings flow", sql="DROP TABLE accounts")]))),
            turn(("run_sql", {"sql": "DELETE FROM accounts"})),
            turn(("propose_dashboard", proposal("Savings flow", [tile("Savings kept leaving")]))),
        ]
    )
    result = analyst(service, model, CLOCK).build(bank="cauchy", owner="ann@bank.example", question="How is savings?")
    refused = model.requests[1].messages[-1]["content"][0]
    assert refused["is_error"] and "SQL guard" in refused["content"]
    deleted = model.requests[2].messages[-1]["content"][0]
    assert deleted["is_error"] and "Only SELECT" in deleted["content"]
    assert not any("DROP" in what or "DELETE" in what for _, what, _ in service.calls)
    assert result.spec.tiles[0].sql is not None and result.spec.tiles[0].sql.startswith("SELECT")


def test_an_edit_keeps_the_dashboard_s_tiles_and_its_question() -> None:
    first = ReplayModel([turn(("propose_dashboard", proposal("Savings flow", [tile("Savings kept leaving")])))])
    service = RuleService(book_rule, flow_rule)
    previous = analyst(service, first, CLOCK).build(bank="cauchy", owner="ann@bank.example", question="How is savings?")
    edit = ReplayModel(
        [
            turn(
                (
                    "propose_dashboard",
                    proposal("Savings flow, retitled", [{"use": "flow", "title": "Savings still leaves"}]),
                )
            )
        ]
    )
    result = analyst(service, edit, CLOCK).build(
        bank="cauchy", owner="ann@bank.example", question="Give the chart a sharper title", previous=previous.spec
    )
    assert "keep a tile" in edit.requests[0].messages[0]["content"]
    assert result.spec.question == "How is savings?"
    assert result.spec.tile("flow").title == "Savings still leaves"
    assert result.spec.tile("flow").sql == previous.spec.tile("flow").sql


def test_a_reference_to_an_unknown_tile_comes_back_as_a_problem() -> None:
    model = ReplayModel(
        [
            turn(("propose_dashboard", proposal("Savings flow", [{"use": "nowhere"}]))),
            turn(("propose_dashboard", proposal("Savings flow", [tile("Savings kept leaving")]))),
        ]
    )
    analyst(RuleService(book_rule, flow_rule), model, CLOCK).build(
        bank="cauchy", owner="ann@bank.example", question="?"
    )
    reply = model.requests[1].messages[-1]["content"][0]
    assert reply["is_error"] and "nowhere: no such tile" in reply["content"]
