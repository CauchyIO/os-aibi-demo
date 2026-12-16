"""
The builder without a model (CAU-2163): each bank's three prepared dashboards assemble into checked
specifications, match their own question and the words of it, say they were built without a model,
and refuse anything else with the questions they know; over the generated data every tile runs and
fits its row cap.
"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from bookdesk.banks import banks, okr_configs, query_catalog
from bookdesk.config import DATA_OUT_DIR
from bookdesk.dashboards.fixture_builder import AUTHOR, FixtureDashboardBuilder, NoBuildError, match_prepared
from bookdesk.dashboards.refresh import run_tile
from bookdesk.data import DuckDbQueryService, default_duckdb_paths

pytestmark = pytest.mark.unit

QUERIES = query_catalog()
NOW = datetime(2026, 10, 20, 8, 0, tzinfo=UTC)


@pytest.fixture(scope="module")
def builder() -> FixtureDashboardBuilder:
    return FixtureDashboardBuilder(
        {key: b.dashboards for key, b in banks().items()}, QUERIES, okr_configs(QUERIES), clock=lambda: NOW
    )


@pytest.mark.parametrize("bank", sorted(banks()))
def test_each_prepared_dashboard_builds_a_checked_specification(builder: FixtureDashboardBuilder, bank: str) -> None:
    prepared = banks()[bank].dashboards
    assert len(prepared) == 3 and builder.suggestions(bank) == [p.question for p in prepared]
    for p in prepared:
        result = builder.build(bank=bank, owner="ann@bank.example", question=p.question)
        spec = result.spec
        assert spec.profile == bank and spec.title == p.title and spec.question == p.question
        assert spec.provenance.author == AUTHOR and spec.provenance.model is None
        assert spec.provenance.built_at == "2026-10-20T08:00:00.000Z"
        assert all(t.query_key and t.provenance.query_keys == [t.query_key] for t in spec.tiles)
        assert result.note.startswith("Your question matches the prepared dashboard") and result.cost.tool_calls == 0
        assert spec.provenance.model is None
        assert result.cost.input_tokens == 0 and result.cost.output_tokens == 0
        # the user's own words find the same dashboard
        assert match_prepared(prepared, p.question.lower().rstrip("?") + " please") is p


def test_a_question_it_does_not_know_is_refused_with_the_ones_it_does(builder: FixtureDashboardBuilder) -> None:
    with pytest.raises(NoBuildError) as refused:
        builder.build(bank="cauchy", owner="ann@bank.example", question="What is the weather in Delft?")
    assert refused.value.suggestions == builder.suggestions("cauchy")
    first = builder.build(bank="cauchy", owner="ann@bank.example", question=builder.suggestions("cauchy")[0]).spec
    with pytest.raises(NoBuildError, match="a change can only switch"):
        builder.build(bank="cauchy", owner="ann@bank.example", question="make the bars red", previous=first)


def test_rebuilding_the_same_dashboard_returns_the_previous_specification(builder: FixtureDashboardBuilder) -> None:
    question = builder.suggestions("cauchy")[2]
    first = builder.build(bank="cauchy", owner="ann@bank.example", question=question).spec
    later = FixtureDashboardBuilder(builder.prepared, QUERIES, builder.okr, clock=lambda: NOW.replace(hour=9))
    again = later.build(bank="cauchy", owner="ann@bank.example", question=question.upper(), previous=first)
    assert again.spec is first  # same tiles, so nothing new to save
    other = later.build(
        bank="cauchy", owner="ann@bank.example", question=builder.suggestions("cauchy")[0], previous=first
    )
    assert other.spec.title != first.title


@pytest.mark.parametrize("bank", sorted(banks()))
def test_every_prepared_tile_runs_over_the_data_within_its_cap(
    builder: FixtureDashboardBuilder, bank: str, have_data: bool
) -> None:
    if not have_data:
        pytest.skip("no generated data under data/out")
    service = DuckDbQueryService(default_duckdb_paths(DATA_OUT_DIR), QUERIES)
    try:
        for question in builder.suggestions(bank):
            spec = builder.build(bank=bank, owner="ann@bank.example", question=question).spec
            for tile in spec.tiles:
                result = run_tile(service, bank, tile, "2026-09", lambda: NOW)
                where = f"{bank}/{tile.tile_id}"
                assert result["ok"], (where, result.get("error"))
                assert result["row_count"] > 0 and not result["truncated"], where
                columns = set(result["rows"][0])
                wanted = {
                    tile.encoding.x,
                    tile.encoding.value,
                    tile.encoding.series,
                    *tile.encoding.y,
                    *tile.encoding.columns,
                }
                named = {c for c in wanted if c is not None}
                assert named <= columns, (where, sorted(named - columns))
    finally:
        service.close()
