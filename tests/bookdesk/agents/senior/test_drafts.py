"""A draft becomes a tile under every rule of the specification, and a tile is checked by running it once."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pytest
from pydantic import ValidationError

from bookdesk.agents.senior.drafts import (
    DashboardDraft,
    Facts,
    TileDraft,
    bank_refs,
    check_tile,
    schema_of,
    title_inventions,
)
from bookdesk.banks import okr_configs, query_catalog

from .fakes import RuleService

pytestmark = pytest.mark.unit

CLOCK = datetime(2026, 10, 20, tzinfo=UTC)
CONTEXT = {
    "computed": "Net flow per product per month",
    "columns": ["month", "product", "net_flow"],
    "window": "All months",
    "unit": "The bank's currency",
    "direction": "higher",
    "how_to_read": "Below zero is money leaving",
}


def draft(**over: Any) -> TileDraft:
    base: dict[str, Any] = {
        "tile_id": "flow",
        "title": "Savings lost money after the cut",
        "chart": "month_line",
        "query_key": "deposit_net_flow_by_product_month",
        "encoding": {"x": "month", "y": ["net_flow"], "series": "product"},
        "format": {"unit": "money"},
        "context": CONTEXT,
    }
    return TileDraft.model_validate({**base, **over})


def refs() -> Any:
    catalog = query_catalog()
    key = next(iter(catalog.by_bank))
    return key, bank_refs(catalog.for_bank(key), okr_configs(catalog).get(key))


def test_a_draft_becomes_a_tile_written_by_the_agent_naming_its_saved_query() -> None:
    t = draft(query_keys=["interest_rates"]).to_tile("deposits", "2026-10-20T07:00:00.000Z", "2026-09")
    assert t.provenance.written_by == "agent" and t.provenance.author == "deposits"
    assert t.provenance.query_keys == ["deposit_net_flow_by_product_month", "interest_rates"]
    assert t.provenance.built_as_of == "2026-09" and t.provenance.guard_note is None


@pytest.mark.parametrize(
    "sql",
    [
        "DROP TABLE accounts",
        "SELECT 1; DELETE FROM accounts",
        "SELECT * FROM accounts -- note",
        "UPDATE accounts SET x = 1",
    ],
)
def test_the_sql_guard_refuses_anything_but_one_read_only_select(sql: str) -> None:
    with pytest.raises(ValidationError, match="SQL guard"):
        draft(query_key=None, sql=sql).to_tile("deposits", "2026-10-20T07:00:00.000Z", "2026-09")


def test_a_draft_with_both_a_query_and_sql_or_a_model_set_threshold_is_refused() -> None:
    with pytest.raises(ValidationError, match="exactly one of query_key or sql"):
        draft(sql="SELECT 1").to_tile("deposits", "2026-10-20T07:00:00.000Z", "2026-09")
    with pytest.raises(ValidationError):
        draft(context={**CONTEXT, "thresholds": {"on_track_at": 1, "breached_at": 2, "given_by": "agent"}})


def test_check_tile_runs_it_once_and_names_what_would_stop_it_rendering() -> None:
    bank, bank_references = refs()
    tile = draft().to_tile("deposits", "2026-10-20T07:00:00.000Z", "2026-09")
    rows = [{"month": "2026-09", "product": "savings", "net_flow": -800}]
    facts = Facts()
    ok = RuleService(lambda kind, what, p: rows)
    assert check_tile(tile, bank, bank_references, ok, "2026-09", lambda: CLOCK, facts) == ([], rows)
    assert "-800" in facts.parts[0]
    wrong = RuleService(lambda kind, what, p: [{"month": "2026-09", "balance": 1}])
    problems, _ = check_tile(tile, bank, bank_references, wrong, "2026-09", lambda: CLOCK, Facts())
    assert problems and "no column ['net_flow', 'product']" in problems[0]
    empty = RuleService(lambda kind, what, p: [])
    assert "returns no rows" in check_tile(tile, bank, bank_references, empty, "2026-09", lambda: CLOCK, Facts())[0][0]


def test_check_tile_refuses_an_unknown_query_or_parameter_before_running_anything() -> None:
    bank, bank_references = refs()
    service = RuleService()
    unknown = draft(query_key="no_such_query").to_tile("deposits", "2026-10-20T07:00:00.000Z", "2026-09")
    assert (
        "no saved query no_such_query"
        in check_tile(unknown, bank, bank_references, service, "2026-09", lambda: CLOCK, Facts())[0][0]
    )
    extra = draft(parameters={"region": "x"}).to_tile("deposits", "2026-10-20T07:00:00.000Z", "2026-09")
    assert (
        "takes no parameter"
        in check_tile(extra, bank, bank_references, service, "2026-09", lambda: CLOCK, Facts())[0][0]
    )
    assert service.calls == []


def test_the_number_guard_names_each_title_with_a_figure_not_read() -> None:
    facts = Facts(['{"net_flow":-557117,"month":"2026-06"}'])
    found = title_inventions(
        {"dashboard": "Savings flow since 2025", "a": "Outflow of 557,117 in June", "b": "Outflow of 912,000"}, facts
    )
    assert found == {"b": ["912,000"]}


def test_the_tool_schemas_are_the_pydantic_models_the_engine_validates_with() -> None:
    schema = schema_of(DashboardDraft)
    assert set(schema["required"]) >= {"title", "question_reading", "tiles", "layout", "context"}
    assert "TileDraft" in schema["$defs"] and "TileRef" in schema["$defs"]
