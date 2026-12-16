"""
Each agent of the team on its own turns (CAU-2184): what the engine accepts from it, what it sends back
for the agent to fix within its own loop, and the status lines it emits. The recorded live conversations
(`test_replay.py`) hold all four together.
"""

from __future__ import annotations

from typing import Any

import pytest

from bookdesk.agents.dashboard_team.context import BuildQueryCache
from bookdesk.dashboards.builder import BuildResult

from .fakes import (
    BRIEF,
    FLOW,
    SHARE_SQL,
    Lines,
    ReplayModel,
    agents_asked,
    brief_turn,
    design_turn,
    model_finding,
    queries_turn,
    review_turn,
    service,
    team,
    turn,
)

pytestmark = pytest.mark.unit


def run(turns: list[Any], rows: list[dict[str, Any]] | None = None, **arguments: Any) -> tuple[Any, ReplayModel, Lines]:
    model = ReplayModel(turns)
    lines = Lines()
    svc = service(rows) if rows is not None else service()
    result = team(svc, model).build(bank="cauchy", owner="a@b.example", question="Where?", progress=lines, **arguments)
    return result, model, lines


def test_the_interpreter_must_name_saved_queries_and_key_results_that_exist() -> None:
    bad = {
        **BRIEF,
        "metrics": [
            {**FLOW, "saved_query": "no_such_query"},
            {**FLOW, "key": "kr", "okr": {"domain": "deposits", "key_result": "kr99"}},
        ],
    }
    result, model, _ = run(
        [turn(("write_brief", bad)), brief_turn(), queries_turn(SHARE_SQL), design_turn(), review_turn()]
    )
    assert isinstance(result, BuildResult)
    told = model.requests[1].messages[-1]["content"][0]["content"]
    assert "the bank has no saved query no_such_query" in told and "no key result deposits/kr99" in told


def test_the_sql_engineer_rewrites_a_query_that_returns_no_rows() -> None:
    empty = {
        "metric": "share",
        "sql": "SELECT month, 0.1 AS competitor_share FROM nothing",
        "columns": ["month", "competitor_share"],
        "value_columns": ["competitor_share"],
    }
    flow = {
        "metric": "flow",
        "query_key": "deposit_net_flow_by_product_month",
        "columns": ["month", "product", "net_flow"],
        "value_columns": ["net_flow"],
    }

    def nothing(kind: str, what: str, parameters: dict[str, Any]) -> list[dict[str, Any]] | None:
        return [] if "FROM nothing" in what else None

    svc = service()
    svc.rules = (nothing, *svc.rules)
    model = ReplayModel(
        [
            brief_turn(),
            turn(("submit_queries", {"queries": [flow, empty]})),
            queries_turn(SHARE_SQL),
            design_turn(),
            review_turn(),
        ]
    )
    lines = Lines()
    result = team(svc, model).build(bank="cauchy", owner="a@b.example", question="Where?", progress=lines)
    assert isinstance(result, BuildResult)
    assert "Query 2 of 2 (Share of outflow to competitors) returned no rows; rewriting it" in lines.texts
    assert "the query returns no rows" in model.requests[2].messages[-1]["content"][0]["content"]


def test_on_a_rework_the_sql_engineer_resubmits_only_what_it_changes() -> None:
    result, model, _ = run(
        [
            brief_turn(),
            queries_turn(),
            queries_turn(),
            design_turn(),
            review_turn(),
            queries_turn(SHARE_SQL, only=("share",)),
            design_turn(),
            review_turn(),
        ]
    )
    assert isinstance(result, BuildResult)
    rework = model.requests[5].messages[0]["content"]
    assert "Submit the queries you change (of share)" in rework
    assert result.spec.tile("flow_by_product").query_key == "deposit_net_flow_by_product_month"


def test_the_designer_is_told_of_an_unknown_metric_and_a_column_its_rows_lack() -> None:
    wrong = design_turn()
    bad_input = dict(wrong.calls[0].input)
    tiles = [dict(t) for t in bad_input["tiles"]]
    tiles[0] = {**tiles[0], "metric": "nope"}
    tiles[1] = {**tiles[1], "encoding": {"x": "month", "y": ["balance"]}}
    result, model, _ = run(
        [
            brief_turn(),
            queries_turn(SHARE_SQL),
            turn(("submit_design", {**bad_input, "tiles": tiles})),
            design_turn(),
            review_turn(),
        ]
    )
    assert isinstance(result, BuildResult)
    told = model.requests[3].messages[-1]["content"][0]["content"]
    assert "flow_by_product: no metric nope" in told and "have no column ['balance']" in told


def test_a_model_finding_about_a_tile_names_its_metric_and_its_topic_keys_it() -> None:
    sql_point = model_finding("the share's denominator", owner="sql_engineer", tile="competitor_share")
    result, model, lines = run(
        [
            brief_turn(),
            queries_turn(SHARE_SQL),
            design_turn(),
            review_turn(sql_point),
            queries_turn(SHARE_SQL, only=("share",)),
            design_turn(),
            review_turn(),
        ]
    )
    assert isinstance(result, BuildResult) and result.rounds == 2
    assert "Review: sending 1 point back: the share's denominator to the SQL engineer" in lines.texts
    assert "Submit the queries you change (of share)" in model.requests[4].messages[0]["content"]


def test_the_build_runs_a_statement_once_however_many_rounds_read_it() -> None:
    svc = service()
    cache = BuildQueryCache(svc)
    assert cache.run_query("cauchy", "deposit_net_flow_by_product_month", {}) == cache.run_query(
        "cauchy", "deposit_net_flow_by_product_month", {}
    )
    assert len([c for c in svc.calls if c[1] == "deposit_net_flow_by_product_month"]) == 1
    result, model, _ = run(
        [
            brief_turn(),
            queries_turn(SHARE_SQL),
            design_turn(),
            review_turn(model_finding("the headline")),
            design_turn(),
            review_turn(),
        ]
    )
    assert isinstance(result, BuildResult) and agents_asked(model).count("reviewer") == 2


def test_the_designer_shows_every_metric_of_the_brief_before_the_review() -> None:
    partial = dict(design_turn(one_row=False).calls[0].input)
    partial = {**partial, "tiles": partial["tiles"][:1], "layout": [{"tiles": ["flow_by_product"]}]}
    result, model, _ = run(
        [brief_turn(), queries_turn(SHARE_SQL), turn(("submit_design", partial)), design_turn(), review_turn()]
    )
    assert isinstance(result, BuildResult) and agents_asked(model).count("reviewer") == 1
    assert "no tile shows the metric share" in model.requests[3].messages[-1]["content"][0]["content"]


# ---- CAU-2203: a review retry keeps its severities; whole series up to 36 months -----------------------------------


def test_a_review_retry_keeps_its_blocking_findings() -> None:
    blocking = model_finding("the headline")
    other = model_finding("the order", tile="competitor_share")
    invalid = {**other, "text": "Fix the order. " + "x" * 420}  # too long a text: the whole submission is refused
    softened = {**blocking, "severity": "advisory"}
    result, model, lines = run(
        [
            brief_turn(),
            queries_turn(SHARE_SQL),
            design_turn(),
            turn(("submit_review", {"findings": [blocking, invalid], "summary": "Two points."})),
            review_turn(softened, summary="One point."),  # the retry softens one point and drops the other
            design_turn(),
            review_turn(),
        ]
    )
    assert isinstance(result, BuildResult) and result.rounds == 2
    sent = model.requests[5].messages[0]["content"]  # the designer's rework: both points, as blocking
    assert "Fix the headline." in sent and "Fix the order." in sent
    assert "Review: sending 2 points back: the headline and the order to the designer" in lines.texts


def test_keep_severities_restores_and_adds_back_by_tile() -> None:
    from bookdesk.agents.dashboard_team.reviewer import ModelFinding, ReviewDraft, keep_severities, salvage

    kept = salvage({"findings": [{**model_finding("the headline"), "text": "x" * 500}, {"owner": "nobody"}]})
    assert [(f.topic, f.severity, len(f.text)) for f in kept] == [("the headline", "blocking", 400)]
    retry = ReviewDraft(
        findings=[ModelFinding.model_validate({**model_finding("the title"), "severity": "advisory"})], summary="s"
    )
    assert [f.severity for f in keep_severities(retry, kept).findings] == ["blocking"]  # same tile: raised again
    other_tile = ReviewDraft(findings=[], summary="s")
    assert [f.topic for f in keep_severities(other_tile, kept).findings] == ["the headline"]  # dropped: added back


def test_ends_reads_whole_any_result_of_up_to_36_months() -> None:
    from bookdesk.agents.dashboard_team.context import ends

    four_by_24 = [
        {"month": f"{2024 + (m + 9) // 12}-{(m + 9) % 12 + 1:02d}", "product": p, "v": 1}
        for m in range(24)
        for p in "abcd"
    ]
    assert "rows" in ends(four_by_24) and len(ends(four_by_24)["rows"]) == 96
    customers = [{"customer": f"c{i}", "balance": i} for i in range(80)]  # no month: the ends only
    assert set(ends(customers)) == {"row_count", "columns", "first_rows", "last_rows"}
    long = [{"month": f"{2020 + m // 12}-{m % 12 + 1:02d}", "v": 1} for m in range(48)]
    assert "first_rows" in ends(long)


def test_the_designer_and_the_reviewer_read_a_short_series_whole() -> None:
    from bookdesk.agents.dashboard_team.context import WHOLE, ends

    rows = [{"month": f"m{i}", "v": i} for i in range(WHOLE)]
    assert ends(rows)["rows"] == rows
    longer = ends([*rows, {"month": "m-last", "v": -1}])
    assert "rows" not in longer and longer["row_count"] == WHOLE + 1 and longer["last_rows"][-1]["v"] == -1
