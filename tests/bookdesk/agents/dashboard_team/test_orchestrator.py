"""
The orchestrator's routing and its stops (CAU-2184): the first round runs the four agents in order, every
finding goes to the agent that owns it and every agent downstream of it runs again, and the loop stops on a
pass, the budget or no progress. The planted faults of the issue are here: a title too long for its tile and
two series in one colour go to the designer; a wrong unit goes to the SQL engineer and then reruns the designer.
"""

from __future__ import annotations

from typing import Any

import pytest

from bookdesk.agents.dashboard_team import TeamBuildError
from bookdesk.agents.senior.loop import BuildError
from bookdesk.dashboards.builder import Answer, BuildCancelledError, BuildResult, ChatAnswer, Clarification
from bookdesk.dashboards.spec import BUILD_BUDGET, BuildBudget

from .fakes import (
    EIGHT_PRODUCTS,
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

ROUND_ONE = ["interpreter", "sql_engineer", "designer", "reviewer"]
LONG_TITLE = (
    "Savings accounts kept losing money in every month of the quarter while investment and annuity products held steady"
)


def build(
    model: ReplayModel, rows: list[dict[str, Any]] | None = None, **arguments: Any
) -> tuple[BuildResult | Clarification | ChatAnswer, Lines]:
    lines = Lines()
    svc = service(rows) if rows is not None else service()
    result = team(svc, model).build(
        bank="cauchy", owner="ann@bank.example", question="Where is savings money going?", progress=lines, **arguments
    )
    return result, lines


def test_a_clean_first_round_passes_with_the_four_agents_in_order() -> None:
    model = ReplayModel([brief_turn(), queries_turn(SHARE_SQL), design_turn(), review_turn()])
    result, lines = build(model)
    assert isinstance(result, BuildResult)
    assert agents_asked(model) == ROUND_ONE
    assert result.rounds == 1 and result.review is not None
    assert (result.review.verdict, result.review.stopped_by, result.review.send_backs) == ("passed", "pass", 0)
    assert [t.tile_id for t in result.spec.tiles] == ["flow_by_product", "competitor_share"]
    assert result.spec.provenance.author == "dashboard_team" and result.note.startswith("Read as the last three")
    # status lines in plain words, from every agent, ending on the pass
    assert lines.texts[0] == "Reading your question"
    assert "Writing 2 queries (1 from the bank's saved queries)" in lines.texts
    assert lines.texts[-1] == "Round 1: review passed"
    assert all(e.spent is not None for e in lines.events)


def test_a_planted_title_too_long_for_its_tile_goes_back_to_the_designer_and_is_fixed() -> None:
    """Layout is fixed in the designer's own loop, every limit at once, never by a review round (Victor, 2026-10-20)."""
    model = ReplayModel(
        [brief_turn(), queries_turn(SHARE_SQL), design_turn(flow_title=LONG_TITLE), design_turn(), review_turn()]
    )
    result, lines = build(model)
    assert isinstance(result, BuildResult)
    assert agents_asked(model) == ["interpreter", "sql_engineer", "designer", "designer", "reviewer"]
    assert result.rounds == 1 and result.review is not None and result.review.send_backs == 0
    assert "Fitting 1 tile to the page before the review" in lines.texts
    told = model.requests[3].messages[-1]["content"][0]["content"]
    assert "Fix all of these at once" in told and "a tile in a row of 2 holds 102" in told
    assert all(len(t.title) <= 102 for t in result.spec.tiles)


def test_two_series_in_one_colour_go_back_to_the_designer_with_every_layout_fault_at_once() -> None:
    model = ReplayModel(
        [
            brief_turn(),
            queries_turn(SHARE_SQL),
            design_turn(flow_title=LONG_TITLE),  # a title too long and eight series in one chart
            design_turn(flow_chart="table", one_row=False),
            review_turn(),
        ]
    )
    result, _ = build(model, rows=EIGHT_PRODUCTS)
    assert isinstance(result, BuildResult) and result.rounds == 1
    told = model.requests[3].messages[-1]["content"][0]["content"]
    assert "holds 102" in told and "8 series for 7 palette colours" in told
    assert result.spec.tile("flow_by_product").chart == "table"


def test_a_planted_wrong_unit_goes_to_the_sql_engineer_then_reruns_the_designer() -> None:
    model = ReplayModel(
        [
            brief_turn(),
            queries_turn(),  # the share as a percentage: the engineer's own check sends it back once
            queries_turn(),  # submitted unchanged, it is accepted with the warning
            design_turn(),
            review_turn(),
            queries_turn(SHARE_SQL, only=("share",)),
            design_turn(),
            review_turn(),
        ]
    )
    result, lines = build(model)
    assert isinstance(result, BuildResult)
    assert agents_asked(model) == [
        "interpreter",
        "sql_engineer",
        "sql_engineer",
        "designer",
        "reviewer",
        "sql_engineer",
        "designer",
        "reviewer",
    ]
    assert "Query 2 of 2 (Share of outflow to competitors) does not match the brief; rewriting it" in lines.texts
    assert "Review: sending 1 point back: a query whose values are in another unit to the SQL engineer" in lines.texts
    assert "Round 2: the SQL engineer fixes what it was sent; the designer and reviewer run again" in lines.texts
    # the designer of round 2 reads the new rows: shares, not percentages
    assert '"competitor_share":0.18' in model.requests[6].messages[0]["content"]
    assert result.rounds == 2 and result.review is not None and result.review.verdict == "passed"


def test_cost_per_agent_is_summed_over_the_rounds_and_stays_inside_the_budget() -> None:
    model = ReplayModel(
        [
            brief_turn(),
            queries_turn(SHARE_SQL),
            design_turn(),
            review_turn(model_finding("the headline")),
            design_turn(),
            review_turn(),
        ]
    )
    result, _ = build(model)
    assert isinstance(result, BuildResult)
    by_agent = {a.agent: a for a in result.agents}
    assert by_agent["designer"].runs == 2 and by_agent["designer"].input_tokens == 16_000
    assert by_agent["reviewer"].runs == 2 and by_agent["interpreter"].runs == 1
    assert sum(a.input_tokens for a in result.agents) == result.cost.input_tokens == 36_000
    assert sum(a.tool_calls for a in result.agents) == result.cost.tool_calls == 6
    assert result.cost.input_tokens <= BUILD_BUDGET.max_input_tokens


def test_advice_rides_along_once_and_ships_beside_the_dashboard() -> None:
    advice = model_finding("the rate chart's title", severity="advisory")
    model = ReplayModel(
        [
            brief_turn(),
            queries_turn(SHARE_SQL),
            design_turn(),
            review_turn(model_finding("the headline"), advice),
            design_turn(),
            review_turn(advice),
        ]
    )
    result, lines = build(model)
    assert isinstance(result, BuildResult) and result.rounds == 2 and result.review is not None
    assert result.review.verdict == "passed_with_advice" and result.review.stopped_by == "pass"
    assert [f.topic for f in result.review.open_findings] == ["the rate chart's title"]
    assert result.review.send_backs == 2  # the headline and the advice, once
    assert lines.texts[-1] == "Round 2: review passed, with 1 point of advice"


def test_advice_alone_buys_no_round() -> None:
    model = ReplayModel(
        [brief_turn(), queries_turn(SHARE_SQL), design_turn(), review_turn(model_finding("a caveat", "advisory"))]
    )
    result, _ = build(model)
    assert isinstance(result, BuildResult) and result.rounds == 1 and result.review is not None
    assert result.review.verdict == "passed_with_advice" and result.review.send_backs == 0


def test_it_stops_when_a_round_fixes_none_of_the_blocking_findings() -> None:
    stuck = model_finding("the headline")
    model = ReplayModel(
        [brief_turn(), queries_turn(SHARE_SQL), design_turn(), review_turn(stuck), design_turn(), review_turn(stuck)]
    )
    lines = Lines()
    with pytest.raises(TeamBuildError, match="fixed none of the blocking findings it sent"):
        team(service(), model).build(bank="cauchy", owner="ann@bank.example", question="Where?", progress=lines)
    assert agents_asked(model) == [*ROUND_ONE, "designer", "reviewer"]
    assert lines.texts[-1] == "Stopped with a blocking finding open; nothing to propose"


def test_it_stops_when_a_finding_comes_back_after_its_owner_fixed_it_twice() -> None:
    a = model_finding("the headline")
    b = model_finding("the order", tile="competitor_share")
    c = model_finding("the caveat", tile=None)
    model = ReplayModel(
        [
            brief_turn(),
            queries_turn(SHARE_SQL),
            design_turn(),
            review_turn(a, b),
            design_turn(),
            review_turn(a, c),  # b fixed, c new, a still there
            design_turn(),
            review_turn(a),  # c fixed, a back after two fixes
        ]
    )
    with pytest.raises(TeamBuildError, match="the headline came back after two fixes"):
        team(service(), model).build(bank="cauchy", owner="ann@bank.example", question="Where?")
    assert agents_asked(model).count("designer") == 3 and not model.turns


def test_it_stops_on_the_budget_and_fails_with_the_blocking_finding_open() -> None:
    model = ReplayModel(
        [
            brief_turn(),
            queries_turn(SHARE_SQL),
            design_turn(),
            review_turn(model_finding("the headline")),
            design_turn(),
        ]
    )
    lines = Lines()
    with pytest.raises(TeamBuildError, match=r"used its 4 tool calls.*the headline"):
        team(service(), model, limits=BuildBudget(max_tool_calls=4)).build(
            bank="cauchy", owner="ann@bank.example", question="Where?", progress=lines
        )
    assert "The build budget ran out in round 2" in lines.texts


def test_a_budget_spent_in_the_first_round_fails_the_build() -> None:
    model = ReplayModel([brief_turn(), queries_turn(SHARE_SQL)])
    with pytest.raises(BuildError, match="tool calls"):
        team(service(), model, limits=BuildBudget(max_tool_calls=1)).build(
            bank="cauchy", owner="a@b.example", question="Where?"
        )


def test_an_unclear_request_asks_then_builds_with_the_answers() -> None:
    questions = {
        "questions": [
            {"question": "Which area?", "default": "Deposits"},
            {"question": "Which months?", "default": "The last three"},
        ],
        "note": "The request names no subject.",
    }
    model = ReplayModel([turn(("ask_questions", questions))])
    asked, lines = build(model)
    assert isinstance(asked, Clarification) and [q.default for q in asked.questions] == ["Deposits", "The last three"]
    assert lines.texts == ["Reading your question", "Asking 2 questions before building"]
    assert {t.name for t in model.requests[0].tools} == {"write_brief", "ask_questions"}

    answered = ReplayModel([brief_turn(), queries_turn(SHARE_SQL), design_turn(), review_turn()])
    result, _ = build(
        answered,
        answers=[
            Answer(question="Which area?", answer="Deposits"),
            Answer(question="Which months?", answer="The last three"),
        ],
        may_ask=False,
    )
    assert isinstance(result, BuildResult)
    first = answered.requests[0]
    assert {t.name for t in first.tools} == {"write_brief"}  # no second round of questions
    assert "- Which area? Deposits" in first.messages[0]["content"]


def test_a_cancelled_build_stops_before_its_next_turn() -> None:
    model = ReplayModel([brief_turn(), queries_turn(SHARE_SQL), design_turn(), review_turn()])
    asked: list[int] = []

    def cancelled() -> bool:
        asked.append(1)
        return len(model.requests) >= 1

    with pytest.raises(BuildCancelledError):
        team(service(), model).build(bank="cauchy", owner="a@b.example", question="Where?", cancelled=cancelled)
    assert len(model.requests) == 1 and asked


def test_no_model_refuses_before_any_call() -> None:
    from bookdesk.model import NoModel

    with pytest.raises(BuildError, match="No model is configured"):
        team(service(), NoModel()).build(bank="cauchy", owner="a@b.example", question="Where?")


# ---- the round-five guards (CAU-2203): each planted fault goes to its owner, who fixes it -------------------------


def test_planted_acquired_book_goes_to_the_sql_engineer_who_splits_it_out() -> None:
    from .fakes import ARRIVAL, SPLIT_SQL, acquired_service

    model = ReplayModel(
        [
            brief_turn(),
            queries_turn(SHARE_SQL),  # the flow from the saved query counts the acquired book across its arrival
            queries_turn(SHARE_SQL),  # its own check warned once; submitted unchanged, it is accepted
            design_turn(),
            review_turn(),
            queries_turn(SHARE_SQL, only=("flow",), flow_sql=SPLIT_SQL),
            design_turn(),
            review_turn(),
        ]
    )
    lines = Lines()
    result = team(acquired_service(), model).build(
        bank="cauchy", owner="ann@bank.example", question="Where is savings money going?", progress=lines
    )
    assert isinstance(result, BuildResult) and result.rounds == 2
    assert agents_asked(model) == [
        *ROUND_ONE[:2],
        "sql_engineer",
        "designer",
        "reviewer",
        "sql_engineer",
        "designer",
        "reviewer",
    ]
    assert "Query 1 of 2 (Net flow by product) counts an acquired book across its arrival; rewriting it" in lines.texts
    assert (
        "Review: sending 1 point back: an acquired book counted in a comparison across its arrival to the SQL engineer"
        in lines.texts
    )
    # the engineer read the arrival in its prompt and the reviewer's words in its rework
    assert f"acquired:Old Bank from {ARRIVAL}" in model.requests[1].system
    assert "August 2026, when the acquired book Old Bank arrived" in model.requests[5].messages[0]["content"]
    assert result.spec.tile("flow_by_product").sql is not None and "origin" in str(
        result.spec.tile("flow_by_product").sql
    )


def test_planted_average_label_over_a_sum_goes_to_the_designer_who_fixes_the_title() -> None:
    model = ReplayModel(
        [
            brief_turn(),
            queries_turn(SHARE_SQL),
            design_turn(flow_title="Average net flow by product keeps falling"),  # the query sums
            review_turn(),
            design_turn(),
            review_turn(),
        ]
    )
    result, lines = build(model)
    assert isinstance(result, BuildResult) and result.rounds == 2
    assert (
        "Review: sending 1 point back: a title that names another aggregate or window than its query's to the designer"
        in lines.texts
    )
    assert "says average, but its query sums the values" in model.requests[4].messages[0]["content"]


def test_planted_share_claim_over_a_cut_table_goes_to_the_designer_who_drops_it() -> None:
    model = ReplayModel(
        [
            brief_turn(),
            queries_turn(SHARE_SQL),
            design_turn(flow_title="Most of the outflow sits in savings", flow_chart="table", flow_max_rows=4),
            review_turn(),
            design_turn(flow_title="Savings carry the outflow in the rows shown", flow_chart="table", flow_max_rows=4),
            review_turn(),
        ]
    )
    result, lines = build(model)
    assert isinstance(result, BuildResult) and result.rounds == 2
    assert "Review: sending 1 point back: a share claimed over a cut result to the designer" in lines.texts
    assert "claims a share of rows the tile cuts at 4" in model.requests[4].messages[0]["content"]


def test_planted_ratio_in_words_the_rows_do_not_hold_goes_to_the_designer() -> None:
    model = ReplayModel(
        [
            brief_turn(),
            queries_turn(SHARE_SQL),
            design_turn(share_title="One in two euros that leave go to competitors"),  # the rows hold 12 to 18%
            review_turn(),
            design_turn(),
            review_turn(),
        ]
    )
    result, lines = build(model)
    assert isinstance(result, BuildResult) and result.rounds == 2
    assert "Review: sending 1 point back: a ratio in words not in the data to the designer" in lines.texts
    assert "states 'One in two', a ratio its rows do not hold" in model.requests[4].messages[0]["content"]


def test_planted_as_of_inside_sql_is_refused_to_the_sql_engineer_who_makes_it_a_parameter() -> None:
    planted = "SELECT '{as_of}' AS month, ROUND(moved / book, 3) AS competitor_share FROM shares"
    model = ReplayModel([brief_turn(), queries_turn(planted), queries_turn(SHARE_SQL), design_turn(), review_turn()])
    result, lines = build(model)
    assert isinstance(result, BuildResult) and result.rounds == 1
    assert "Query 2 of 2 (Share of outflow to competitors) writes {as_of} inside its SQL; rewriting it" in lines.texts
    refused = model.requests[2].messages[-1]["content"][0]["content"]
    assert "writes {as_of} inside its text, where it is never replaced" in refused
    assert "{as_of" not in str(result.spec.tile("competitor_share").sql)


def test_planted_kpi_comparison_without_a_baseline_goes_to_the_sql_engineer_who_returns_it() -> None:
    from .fakes import YEAR_SHARE_SQL

    title = "Competitor share of outflow against a year earlier"
    model = ReplayModel(
        [
            brief_turn(),
            queries_turn(SHARE_SQL),
            design_turn(share_title=title, share_chart="kpi", one_row=False),  # three months: no year earlier
            review_turn(),
            queries_turn(YEAR_SHARE_SQL, only=("share",)),
            design_turn(share_title=title, share_chart="kpi", one_row=False),
            review_turn(),
        ]
    )
    result, lines = build(model)
    assert isinstance(result, BuildResult) and result.rounds == 2
    assert (
        "Review: sending 1 point back: a KPI that names a comparison it does not show to the SQL engineer"
        in lines.texts
    )
    assert "its rows hold nothing to compare with" in model.requests[4].messages[0]["content"]


def test_a_cancel_stops_the_build_within_one_tool_call() -> None:
    first, second = "deposit_net_flow_by_product_month", "outflow_summary"
    model = ReplayModel([brief_turn(), turn(("run_query", {"query_key": first}), ("run_query", {"query_key": second}))])
    svc = service()

    def cancelled() -> bool:  # the user cancels while the first query runs
        return any(what == first for _, what, _ in svc.calls)

    with pytest.raises(BuildCancelledError):
        team(svc, model).build(bank="cauchy", owner="a@b.example", question="Where?", cancelled=cancelled)
    assert [w for _, w, _ in svc.calls if w in (first, second)] == [first]  # the second call never ran
