"""The dashboard specification: the three examples validate and run, and the rules refuse what the design forbids."""

from __future__ import annotations

import json
from typing import Any

import pytest
from pydantic import ValidationError

from bookdesk.banks import okr_configs, query_catalog
from bookdesk.dashboards.spec import (
    BUILD_BUDGET,
    MAX_TILES,
    DashboardSpec,
    canonical_json,
    check_references,
    parse_spec,
    spec_hash,
)
from bookdesk.data import DuckDbQueryService, default_duckdb_paths

from .spec_fixtures import NAMES, load_fixture, raw_fixture

pytestmark = pytest.mark.unit

QUERIES = query_catalog()


def references(bank: str) -> tuple[dict[str, list[str]], dict[str, dict[str, list[str]]]]:
    params = {key: [p.name for p in q.params] for key, q in QUERIES.for_bank(bank).items()}
    okr = okr_configs(QUERIES)
    krs: dict[str, dict[str, list[str]]] = {
        str(bank): {d.domain: [k.key for k in d.key_results] for d in cfg.domains} for bank, cfg in okr.items()
    }
    return params, krs


@pytest.mark.parametrize("name", NAMES)
def test_the_three_examples_validate_and_refer_to_what_exists(name: str) -> None:
    spec = load_fixture(name)
    params, krs = references(spec.profile)
    assert check_references(spec, params, krs[spec.profile]) == []
    assert parse_spec(canonical_json(spec)) == spec  # the stored form reads back as the same specification
    assert spec_hash(parse_spec(json.loads(raw_fixture(name)))) == spec_hash(spec)


def test_the_examples_cover_a_time_series_a_table_and_a_kpi_row() -> None:
    charts = {name: {t.chart for t in load_fixture(name).tiles} for name in NAMES}
    assert charts["cauchy_savings_since_rate_cut.json"] == {"month_area", "month_bars"}
    assert charts["cauchy_scam_cases.json"] == {"table"}
    assert charts["cauchy_customer_kpis.json"] == {"kpi"}


@pytest.mark.parametrize("name", NAMES)
def test_every_example_tile_runs_on_the_dev_data_and_has_its_columns(name: str, have_data: bool) -> None:
    if not have_data:
        pytest.skip("the generated DuckDB files are not present")
    from datetime import UTC, datetime

    from bookdesk.config import DATA_OUT_DIR
    from bookdesk.dashboards.refresh import run_tile
    from bookdesk.dashboards.schedule import run_as_of

    spec = load_fixture(name)
    service = DuckDbQueryService(default_duckdb_paths(DATA_OUT_DIR), QUERIES)
    try:
        as_of = run_as_of(datetime(2026, 10, 19, tzinfo=UTC), "2026-09")
        for tile in spec.tiles:
            result = run_tile(service, spec.profile, tile, as_of, lambda: datetime(2026, 10, 19, tzinfo=UTC))
            assert result["ok"], result
            assert result["rows"], f"{tile.tile_id} returned no rows"
            e = tile.encoding
            used = {c for c in [e.x, e.series, e.value, *e.y, *e.columns] if c}
            assert used <= set(result["rows"][0]), f"{tile.tile_id}: {used - set(result['rows'][0])}"
    finally:
        service.close()


def mutate(name: str, change: Any) -> dict[str, Any]:
    data: dict[str, Any] = json.loads(raw_fixture(name))
    change(data)
    return data


def refused(data: dict[str, Any], message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        DashboardSpec.model_validate(data)


def test_an_okr_tile_does_not_copy_the_configuration() -> None:
    def copy(d: dict[str, Any]) -> None:
        d["tiles"][2]["context"]["how_to_read"] = "Below zero is money leaving."

    refused(mutate("cauchy_customer_kpis.json", copy), "not copied")


def test_a_user_built_tile_says_how_it_is_computed_and_read() -> None:
    def strip(d: dict[str, Any]) -> None:
        del d["tiles"][0]["context"]["computed"]

    refused(mutate("cauchy_customer_kpis.json", strip), "missing \\['computed'\\]")


def test_thresholds_and_targets_are_only_ever_given_by_the_user() -> None:
    def by_model(d: dict[str, Any]) -> None:
        d["tiles"][1]["context"]["thresholds"]["given_by"] = "agent"

    refused(mutate("cauchy_customer_kpis.json", by_model), "given_by")


def test_the_sql_guard_refuses_a_write_or_a_second_statement() -> None:
    for bad in ("DELETE FROM customers", "SELECT 1; SELECT 2", "SELECT * FROM customers -- note"):

        def put(d: dict[str, Any], sql: str = bad) -> None:
            d["tiles"][1]["sql"] = sql

        refused(mutate("cauchy_savings_since_rate_cut.json", put), "SQL guard")


def test_a_tile_reads_one_source_and_names_its_saved_query() -> None:
    def both(d: dict[str, Any]) -> None:
        d["tiles"][0]["sql"] = "SELECT 1 AS x"

    refused(mutate("cauchy_savings_since_rate_cut.json", both), "exactly one")

    def unnamed(d: dict[str, Any]) -> None:
        d["tiles"][0]["provenance"]["query_keys"] = []

    refused(mutate("cauchy_savings_since_rate_cut.json", unnamed), "provenance.query_keys")


def test_the_layout_places_every_tile_once_and_kpis_only_with_kpis() -> None:
    def missing(d: dict[str, Any]) -> None:
        d["layout"] = [{"tiles": ["balance_by_product"]}]

    refused(mutate("cauchy_savings_since_rate_cut.json", missing), "exactly once")

    def mixed(d: dict[str, Any]) -> None:
        tile = json.loads(raw_fixture("cauchy_savings_since_rate_cut.json"))["tiles"][1]
        d["tiles"].append(tile)
        d["layout"] = [{"tiles": ["customers", "churned", "savings_flow_kr", "savings_net_flow"]}]

    refused(mutate("cauchy_customer_kpis.json", mixed), "KpiRow")


def test_the_limits_hold() -> None:
    def many(d: dict[str, Any]) -> None:
        base = d["tiles"][0]
        d["tiles"] = [dict(base, tile_id=f"t{i}") for i in range(MAX_TILES + 1)]
        d["layout"] = [
            {"tiles": [f"t{i}" for i in range(j, min(j + 4, MAX_TILES + 1))]} for j in range(0, MAX_TILES + 1, 4)
        ]

    refused(mutate("cauchy_customer_kpis.json", many), "at most 12")

    def too_many_rows(d: dict[str, Any]) -> None:
        d["tiles"][0]["max_rows"] = 201

    refused(mutate("cauchy_scam_cases.json", too_many_rows), "less than or equal to 200")
    assert BUILD_BUDGET.max_tool_calls > 0 and BUILD_BUDGET.max_input_tokens > BUILD_BUDGET.max_output_tokens


def test_a_dashboard_belongs_to_a_declared_bank_and_names_none_itself() -> None:
    def elsewhere(d: dict[str, Any]) -> None:
        d["profile"] = "abn"

    refused(mutate("cauchy_customer_kpis.json", elsewhere), "not a declared bank profile")


def test_references_catch_an_unknown_query_parameter_or_key_result() -> None:
    params, krs = references("cauchy")
    spec = load_fixture("cauchy_customer_kpis.json")
    okr = spec.tiles[2].context.okr
    assert okr is not None
    broken = spec.model_copy(
        update={
            "tiles": [
                spec.tiles[0].model_copy(update={"parameters": {"month": "{as_of}"}}),
                spec.tiles[1],
                spec.tiles[2].model_copy(
                    update={
                        "context": spec.tiles[2].context.model_copy(
                            update={"okr": okr.model_copy(update={"key_result": "kr9"})}
                        )
                    }
                ),
            ]
        }
    )
    problems = check_references(broken, params, krs["cauchy"])
    assert problems == [
        "customers: kpi_customers takes no parameter ['month']",
        "savings_flow_kr: no key result deposits/kr9 in src/apps/cauchy/okr.yaml",
    ]
    sql_tile = load_fixture("cauchy_savings_since_rate_cut.json")
    no_params = sql_tile.model_copy(
        update={"tiles": [sql_tile.tiles[0], sql_tile.tiles[1].model_copy(update={"parameters": {}})]}
    )
    assert check_references(no_params, params, krs["cauchy"]) == [
        "savings_net_flow: the SQL uses parameters it is not given: ['month_from', 'month_to']"
    ]


def test_references_catch_a_parameter_without_default_that_is_not_given() -> None:
    params, krs = references("cauchy")
    spec = load_fixture("cauchy_scam_cases.json")
    tile = spec.tiles[0].model_copy(update={"parameters": {"family": "scam"}})
    problems = check_references(
        spec.model_copy(update={"tiles": [tile]}), params, krs["cauchy"], {"fraud_cases_in_month": ["month"]}
    )
    assert problems == ["scam_cases: fraud_cases_in_month needs the parameters ['month']"]


def test_parameters_resolve_against_the_run_month() -> None:
    tile = load_fixture("cauchy_savings_since_rate_cut.json").tiles[0]
    assert tile.resolved_parameters("2026-09") == {"month_from": "2025-10", "month_to": "2026-09"}
