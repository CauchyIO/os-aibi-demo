"""The interpretation agent (CAU-2164): the run's figures are the only numbers it may write, a status comes only
from thresholds the user set or the OKR rule, and a refused or absent model leaves the figures only, with the
reason. The two recorded replies (tests/fixtures/dashboards/replies/) are read over one fixed run."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pytest

from bookdesk.banks import okr_configs
from bookdesk.dashboards.interpret import (
    _system,
    context_block,
    figures_block,
    format_value,
    interpret,
    judge_thresholds,
    tile_figures,
    tile_figures_text,
)
from bookdesk.dashboards.mail import render_dashboard_mail
from bookdesk.dashboards.refresh import refresh_dashboard
from bookdesk.dashboards.spec import Thresholds
from bookdesk.model import NoModel
from bookdesk.model.guards import invented_numbers
from bookdesk.profiles import PROFILES
from bookdesk.state.dashboard_store import DashboardStore, Run
from bookdesk.state.db import DuckDbStateDb
from bookdesk.state.migrate import apply_migrations

from .dashboard_fakes import FixedService, RecordedModel, reply
from .spec_fixtures import load_fixture

pytestmark = pytest.mark.unit

OWNER = "ann@bank.example"
NB = "\u00a0"  # the money formatter keeps the currency and its figure together
OKR = okr_configs()


def clock() -> datetime:
    return datetime(2026, 10, 20, 7, 0, tzinfo=UTC)


def fixed_run(name: str = "cauchy_savings_since_rate_cut.json", service: Any = None) -> tuple[Any, Run]:
    store = DashboardStore(DuckDbStateDb.open(":memory:"), clock=clock)
    apply_migrations(store.db)
    spec = load_fixture(name)
    d = store.create(spec, "agent", actor=OWNER)
    run = refresh_dashboard(
        store, service or FixedService(), "cauchy", d.dashboard_id, "manual", actor=OWNER, clock=clock
    )
    return spec, run


def test_the_figures_are_written_as_the_page_writes_them() -> None:
    spec, run = fixed_run()
    tiles = tile_figures("cauchy", spec, run.results or [], run.as_of, OKR["cauchy"], lambda k, p: [])
    assert run.as_of == "2026-09"
    assert tiles[0].figures == f"balance in Sep 2026: savings €{NB}1,2{NB}mld.; current €{NB}810{NB}mln."
    assert tiles[1].figures == (
        f"net flow €{NB}-450.000 in Jul 2026, €{NB}-520.000 in Aug 2026, €{NB}-610.000 in Sep 2026"
    )
    # no thresholds and no key result: stated, never coloured (the decision of 2026-10-19)
    assert [t.status for t in tiles] == [None, None]
    assert "no status" in figures_block(spec, run.as_of, tiles)


def test_a_reply_with_an_invented_figure_is_rejected_and_the_mail_carries_the_figures_only() -> None:
    spec, run = fixed_run()
    tiles = tile_figures("cauchy", spec, run.results or [], run.as_of, OKR["cauchy"], lambda k, p: [])
    reading = interpret(RecordedModel(reply("invented")), "cauchy", spec, run.as_of, tiles)
    assert reading.authored_by == "rules" and reading.readings == {}
    assert reading.rejection == "the model's text used a number not in the figures"
    assert reading.problems == ["invented 3,4"]
    assert (reading.model, reading.input_tokens, reading.output_tokens) == ("claude-sonnet-5-5", 1200, 180)
    mail = render_dashboard_mail(
        "cauchy", OKR["cauchy"], spec, run.as_of, "20 Oct 2026", tiles, reading, "https://x/d/1"
    )
    assert "3,4 mln" not in mail.html and f"€{NB}-610.000 in Sep 2026" in mail.html
    assert "Written by the rules (the model&#x27;s text used a number not in the figures)" in mail.html
    assert reading.first == "2 of 2 tiles refreshed with data as of Sep 2026."


def test_a_reply_with_only_the_runs_figures_is_kept_word_for_word() -> None:
    spec, run = fixed_run()
    tiles = tile_figures("cauchy", spec, run.results or [], run.as_of, OKR["cauchy"], lambda k, p: [])
    model = RecordedModel(reply("clean"))
    reading = interpret(model, "cauchy", spec, run.as_of, tiles)
    assert reading.authored_by == "claude-sonnet-5-5" and reading.rejection == ""
    assert reading.first.startswith("Look at the savings net flow first: money is still leaving savings, € -610.000")
    assert (
        invented_numbers(" ".join([*reading.readings.values(), reading.first]), figures_block(spec, "2026-09", tiles))
        == []
    )
    # the model was given the figures and the context, and told the rules it is held to
    (request,) = model.requests
    assert request.user.startswith("FIGURES\n") and "\n\nCONTEXT\n" in request.user
    assert "Use only numbers that appear in FIGURES" in request.system and "never say a figure rose" in request.system
    mail = render_dashboard_mail(
        "cauchy", OKR["cauchy"], spec, run.as_of, "20 Oct 2026", tiles, reading, "https://x/d/1"
    )
    assert reading.readings["savings_net_flow"].replace("'", "&#x27;") in mail.html
    assert "Written by the model (claude-sonnet-5-5)" in mail.html
    text = reading.as_text(tiles)
    assert text.startswith("What to look at first: Look at the savings net flow first")


def test_a_reply_that_leaves_a_tile_out_or_runs_long_is_refused() -> None:
    spec, run = fixed_run()
    tiles = tile_figures("cauchy", spec, run.results or [], run.as_of, OKR["cauchy"], lambda k, p: [])
    short = '{"tiles": [{"tile_id": "savings_net_flow", "reading": "Money left."}], "first": "Read the flow."}'
    assert interpret(RecordedModel(short), "cauchy", spec, run.as_of, tiles).rejection == (
        "the model's text did not read every tile"
    )
    long = reply("clean").replace("read the three months together, never one.", "word " * 70)
    assert interpret(RecordedModel(long), "cauchy", spec, run.as_of, tiles).rejection == (
        "the model's text ran over its word limit"
    )


def test_without_a_model_the_figures_go_out_and_say_why() -> None:
    spec, run = fixed_run()
    tiles = tile_figures("cauchy", spec, run.results or [], run.as_of, OKR["cauchy"], lambda k, p: [])
    reading = interpret(NoModel(), "cauchy", spec, run.as_of, tiles, "the model key could not be read")
    assert (reading.authored_by, reading.rejection, reading.model) == ("rules", "the model key could not be read", None)


def test_a_status_comes_from_the_users_thresholds_or_the_okr_rule_only() -> None:
    rows: dict[str, list[dict[str, Any]]] = {"kpi_customers": [{"customers": 52000, "churned": 1100}]}
    asked: list[str] = []

    class Service(FixedService):
        def run_query(
            self, profile: str, query_key: str, parameters: dict[str, Any] | None = None
        ) -> list[dict[str, Any]]:
            return rows.get(query_key, [])

        def run_sql(self, profile: str, sql: str, parameters: dict[str, Any] | None = None) -> list[dict[str, Any]]:
            return [{"net_flow": -700000}]

    def run_query(key: str, parameters: dict[str, Any]) -> list[dict[str, Any]]:
        asked.append(key)  # the key result's own query, judged by its okr.yaml rule
        return [{"month": m, "product": "savings", "net_flow": -700000} for m in ("2026-07", "2026-08", "2026-09")]

    spec, run = fixed_run("cauchy_customer_kpis.json", Service())
    customers, churned, kr = tile_figures("cauchy", spec, run.results or [], run.as_of, OKR["cauchy"], run_query)
    assert customers.status is None  # no thresholds: no colour
    assert (churned.status, churned.status_basis) == (
        "breached",
        "the thresholds you set: on track at 800, breached at 1.000",
    )  # 1.100 churned against a ceiling, lower is better
    assert asked == ["deposit_net_flow_by_product_month"] and kr.status == "behind"
    assert kr.status_basis.startswith("key result KR1 of the bank's OKRs: Judged at Sep 2026: on track at or above")
    assert f"the key result: KR1 Savings net flow, average of the last three months: now €{NB}-700.000" in kr.figures


def test_thresholds_follow_the_okr_rule_breached_first() -> None:
    t = Thresholds(on_track_at=10, breached_at=5, given_by="user")
    assert [judge_thresholds(v, t, "higher") for v in (12, 10, 7, 5, 1)] == [
        "on_track",
        "on_track",
        "behind",
        "breached",
        "breached",
    ]
    low = Thresholds(on_track_at=5, breached_at=10, given_by="user")
    assert [judge_thresholds(v, low, "lower") for v in (4, 7, 10)] == ["on_track", "behind", "breached"]
    assert judge_thresholds(7, t, "neither") is None


def test_cells_keep_text_and_months_and_figures_take_their_unit() -> None:
    bank = PROFILES["cauchy"]
    assert format_value(bank, "text", "Schipper") == "Schipper"
    assert format_value(bank, "month", "2026-09-01") == "Sep 2026"
    assert format_value(bank, "money", "2500000") == "€\u00a02,5\u00a0mln."
    assert format_value(bank, "share", 0.0412) == "4,1%"
    assert format_value(bank, "count", None) == "n/a"


def test_a_bar_chart_names_a_run_of_extreme_months_whole_and_the_averages() -> None:
    """Review round 1 and the treasury persona: a three-month exodus is named whole, beside the first month and the
    last three, with the window's averages as the yardstick; never only its largest month."""
    tile = load_fixture("cauchy_savings_since_rate_cut.json").tile("savings_net_flow")  # month_bars
    flows = [-350000, -1000000, -600000, -10300000, -9900000, -9200000, -500000, -400000, -700000, -730000, -560000]
    rows = [{"month": f"2025-{m + 1:02d}", "net_flow": f} for m, f in enumerate(flows)]
    text = tile_figures_text(PROFILES["cauchy"], tile, rows, len(rows))
    named = [
        m
        for m in ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov")
        if f"in {m} 2025" in text
    ]
    assert named == ["Jan", "Apr", "May", "Jun", "Sep", "Oct", "Nov"]  # first, the three shock months, the last three
    assert text.endswith(
        f"average €{NB}-663.333 a month over the last three months, €{NB}-4{NB}mln. a month over the 8 months before"
        " them"
    )


def test_a_line_names_every_month_it_steps() -> None:
    spec = load_fixture("cauchy_savings_since_rate_cut.json")
    tile = spec.tile("balance_by_product").model_copy(
        update={"chart": "month_line", "encoding": spec.tile("savings_net_flow").encoding}
    )
    rates = [1.75, 1.75, 1.60, 1.60, 1.60, 1.60, 1.20, 1.20, 1.20, 1.20, 1.20, 1.20]
    rows = [{"month": f"2025-{m + 1:02d}", "net_flow": r} for m, r in enumerate(rates)]
    text = tile_figures_text(PROFILES["cauchy"], tile, rows, len(rows))
    named = [
        m
        for m in ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
        if f"in {m} 2025" in text
    ]
    assert named == ["Jan", "Mar", "Jul", "Oct", "Nov", "Dec"]  # the first, both steps, the last three
    assert "average" not in text  # a line's level is read from its steps, not averaged


def test_the_first_sentence_answers_the_question_in_the_form_it_asks() -> None:
    """Review round 2: most prepared questions ask how much, which or where, not yes or no."""
    spec = load_fixture("cauchy_savings_since_rate_cut.json")
    system = _system(PROFILES["cauchy"], spec)
    assert "answers the dashboard's question" in system
    assert "yes or no for a yes-or-no question" in system
    assert "the figure, the names or the places for a how much, which, where or how question" in system
    assert '"the figures cannot say" only when FIGURES hold no answer' in system
    tiles = tile_figures("cauchy", spec, [], "2026-09", OKR["cauchy"], lambda k, p: [])
    assert context_block(spec, tiles).startswith(f"Question: {spec.question}\n")


def test_a_collapse_in_a_positive_series_is_named() -> None:
    tile = load_fixture("cauchy_savings_since_rate_cut.json").tile("savings_net_flow")
    flows = [900000, 950000, 1000000, 980000, 20000, 940000, 960000, 970000, 990000, 1010000]
    rows = [{"month": f"2025-{m + 1:02d}", "net_flow": f} for m, f in enumerate(flows)]
    assert "in May 2025" in tile_figures_text(PROFILES["cauchy"], tile, rows, len(rows))
