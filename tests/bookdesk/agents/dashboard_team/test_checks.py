"""
The reviewer's code checks (CAU-2184): layout and colour against the renderer's own limits, units against
the brief and the values, runs, encodings, the number guard; and the renderer held to what the checks assume.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest

from bookdesk.agents.dashboard_team.brief import Brief, MetricQuery, MetricQueryDraft
from bookdesk.agents.dashboard_team.checks import (
    SERIES_COLOURS,
    code_findings,
    max_kpi_label_chars,
    max_title_chars,
    shape_problems,
    unit_problems,
)
from bookdesk.agents.senior.drafts import Facts
from bookdesk.dashboards.spec import (
    DashboardContext,
    DashboardSpec,
    Encoding,
    LayoutRow,
    SpecProvenance,
    Tile,
    TileContext,
    TileFormat,
    TileProvenance,
)

from .fakes import BRIEF, FLOW, FLOW_ROWS, SHARE_ROWS

pytestmark = pytest.mark.unit

UI = Path(__file__).resolve().parents[4] / "src" / "ui"
CTX = TileContext(computed="c", columns=["month"], window="w", unit="u", direction="higher", how_to_read="h")
STAMP = "2026-10-15T09:00:00.000Z"


def tile(tile_id: str, chart: str = "month_line", title: str = "Savings keep leaving", **encoding: Any) -> Tile:
    unit = encoding.pop("unit", "money")
    enc = encoding or {"x": "month", "y": ["net_flow"], "series": "product"}
    return Tile(
        tile_id=tile_id,
        title=title,
        chart=chart,  # type: ignore[arg-type]
        query_key="deposit_net_flow_by_product_month",
        encoding=Encoding(**enc),
        format=TileFormat(unit=unit),
        provenance=TileProvenance(
            written_by="agent", author="t", written_at=STAMP, query_keys=["deposit_net_flow_by_product_month"]
        ),
        context=CTX,
    )


def spec(*tiles: Tile, rows: list[list[str]] | None = None, title: str = "Where savings go") -> DashboardSpec:
    return DashboardSpec(
        profile="cauchy",
        title=title,
        question="q",
        tiles=list(tiles),
        layout=[LayoutRow(tiles=r) for r in (rows or [[t.tile_id] for t in tiles])],
        context=DashboardContext(purpose="p", how_to_read="h"),
        provenance=SpecProvenance(written_by="agent", author="dashboard_team", built_at=STAMP),
    )


def query(rows: list[dict[str, Any]], value: str = "net_flow", **units: str) -> MetricQuery:
    draft = MetricQueryDraft.model_validate(
        {
            "metric": "flow",
            "query_key": "deposit_net_flow_by_product_month",
            "columns": ["month", value],
            "value_columns": [value],
            "column_units": units,
        }
    )
    return MetricQuery(draft=draft, rows=rows, row_count=len(rows))


def findings(
    s: DashboardSpec, rows: list[dict[str, Any]], brief: dict[str, Any] | None = None, **units: str
) -> dict[str, str]:
    b = Brief.model_validate(brief or {**BRIEF, "metrics": [FLOW]})
    q = query(rows, **units)
    results = {t.tile_id: {"ok": True, "rows": rows} for t in s.tiles}
    found = code_findings(s, b, {t.tile_id: "flow" for t in s.tiles}, {"flow": q}, results, Facts([str(rows)]), {})
    return {f.key: f.owner for f in found}


def test_title_limits_follow_the_tiles_in_a_row_at_phone_and_desktop_width() -> None:
    assert [max_title_chars(n) for n in (1, 2, 3, 4)] == [102, 102, 96, 72]
    assert [max_kpi_label_chars(n) for n in (1, 2, 3, 4)] == [80, 80, 72, 52]
    long = "x" * 80
    four = [tile(f"t{i}", title=long if i == 0 else "Short title") for i in range(4)]
    assert findings(spec(*four, rows=[[t.tile_id for t in four]]), FLOW_ROWS)["title_length:t0"] == "designer"
    assert "title_length:t0" not in findings(spec(four[0]), FLOW_ROWS)  # alone in its row it fits


def test_a_kpi_label_is_held_to_its_row() -> None:
    kpis = [tile(f"k{i}", "kpi", "y" * 60 if i == 0 else "Net flow", value="net_flow") for i in range(4)]
    assert findings(spec(*kpis, rows=[[k.tile_id for k in kpis]]), FLOW_ROWS)["kpi_label_length:k0"] == "designer"


def test_more_series_than_palette_colours_is_two_series_in_one_colour() -> None:
    rows = [
        {"month": m, "product": f"p{i}", "net_flow": 1.0}
        for m in ("2026-08", "2026-09")
        for i in range(SERIES_COLOURS + 1)
    ]
    assert findings(spec(tile("a")), rows)["series_colours:a"] == "designer"
    fits = [r for r in rows if r["product"] != f"p{SERIES_COLOURS}"]
    assert "series_colours:a" not in findings(spec(tile("a")), fits)


def test_a_chart_needs_two_points_and_at_most_twelve_categories() -> None:
    one_month = [r for r in FLOW_ROWS if r["month"] == "2026-09"]
    assert findings(spec(tile("a")), one_month)["one_point:a"] == "designer"
    bars = tile("b", "category_bars", x="product", y=["net_flow"])
    many = [{"product": f"p{i}", "net_flow": float(i)} for i in range(13)]
    found = findings(spec(bars), many)
    assert found["categories:b"] == "designer"
    long = [
        {"product": "a category name longer than the axis gives", "net_flow": 1.0},
        {"product": "b", "net_flow": 2.0},
    ]
    assert "category_labels:b" in findings(spec(bars), long)


def test_units_go_to_the_sql_engineer_for_values_and_to_the_designer_for_the_format() -> None:
    share_brief: dict[str, Any] = {**BRIEF, "metrics": [{**FLOW, "unit": "share"}]}
    percent = [{**r, "net_flow": 12.5} for r in FLOW_ROWS]
    assert findings(spec(tile("a", unit="share")), percent, share_brief)["unit_values:flow"] == "sql_engineer"
    assert findings(spec(tile("a", unit="money")), FLOW_ROWS, share_brief)["tile_unit:a"] == "designer"
    # a count column beside an amount takes the unit the engineer gave it, not the metric's
    counted = findings(spec(tile("a", unit="count", x="month", y=["net_flow"])), FLOW_ROWS, None, net_flow="count")
    assert "tile_unit:a" not in counted


def test_unit_problems_read_the_values() -> None:
    assert unit_problems("share", SHARE_ROWS, ["competitor_share"]) == []
    assert unit_problems("share", [{"v": 16.4}], ["v"])[0].severity == "blocking"
    assert unit_problems("money", [{"v": 0.4}], ["v"])[0].check == "unit_values"
    assert unit_problems("points", [{"v": 0.025}], ["v"])[0].severity == "advisory"
    assert unit_problems("money", [{"v": 1200.0}], ["v"]) == []


def test_shape_checks_grain_nulls_and_rows() -> None:
    b = Brief.model_validate(BRIEF)
    flow = b.metrics[0]
    assert [p.check for p in shape_problems(flow, query([]))] == ["empty"]
    assert "grain" in [p.check for p in shape_problems(flow, query([FLOW_ROWS[0]]))]
    nulls = [{**r, "net_flow": None} for r in FLOW_ROWS]
    assert "nulls" in [p.check for p in shape_problems(flow, query(nulls))]
    assert shape_problems(flow, query(FLOW_ROWS)) == []


def test_runs_encodings_metrics_and_the_number_guard() -> None:
    b = Brief.model_validate(BRIEF)
    s = spec(tile("a", title="Savings lost 999 in a month"))
    found = code_findings(
        s,
        b,
        {"a": "flow"},
        {"flow": query(FLOW_ROWS)},
        {"a": {"ok": False, "error_class": "QueryError"}},
        Facts([]),
        {},
    )
    keys = {f.key: (f.owner, f.severity) for f in found}
    assert keys["run_failed:flow"] == ("sql_engineer", "blocking")
    assert keys["number_guard:a"] == ("designer", "blocking")
    assert keys["metric_missing:share"] == ("designer", "blocking")
    no_column = tile("b", x="month", y=["balance"])
    found = code_findings(spec(no_column), b, {"b": "flow"}, {}, {"b": {"ok": True, "rows": FLOW_ROWS}}, Facts([]), {})
    assert "encoding:b" in {f.key for f in found}


def test_the_renderer_holds_what_the_checks_assume() -> None:
    """dashboard-tile.tsx gives red only to a loss measure; the ramp is eight colours, the accent first; the limits."""
    tile_src = (UI / "components" / "dashboard-tile.tsx").read_text(encoding="utf-8")
    assert "t.bad" not in tile_src and "highlight(" not in tile_src
    # the red goes only to a measure of money lost or late
    assert re.search(r"const LOSS = /\(loss\|charge_\?off", tile_src)
    assert tile_src.count('"bad"') == tile_src.count('tile.unit === "money" && LOSS.test(') == 2
    assert "keyed([...wide.keys].sort())" in tile_src and "keys.length > 3" in tile_src
    chart = (UI / "lib" / "chart.ts").read_text(encoding="utf-8")
    assert "Array.from({ length: 8 }" in chart and "width: 180" in chart
    css = (UI / "index.css").read_text(encoding="utf-8")
    assert "--chart-cat-1: var(--chart-accent)" in css
    panel = (UI / "components" / "panel.tsx").read_text(encoding="utf-8")
    assert "max-w-[60ch] text-base" in panel
    layout = (UI / "lib" / "dashboards.ts").read_text(encoding="utf-8")
    # by the page column's width, which the docked Ask panel narrows (CAU-2213)
    assert 'return "grid-cols-1 @3xl/page:grid-cols-2 @5xl/page:grid-cols-4"' in layout


def test_a_kpi_over_rows_that_are_not_months_goes_to_the_sql_engineer() -> None:
    kpi = tile("k", "kpi", "Money moved to competitors", value="net_flow")
    per_product = [{"product": p, "net_flow": v} for p, v in (("payment", 0.0), ("savings", 27.0))]
    assert findings(spec(kpi), per_product)["kpi_rows:flow"] == "sql_engineer"
    assert "kpi_rows:flow" not in findings(spec(kpi), per_product[1:])
    one_a_month = [r for r in FLOW_ROWS if r["product"] == "savings"]
    assert "kpi_rows:flow" not in findings(spec(kpi), one_a_month)  # one row per month compares month with month


def test_a_series_missing_in_most_months_goes_to_the_sql_engineer() -> None:
    two = tile("a", x="month", y=["net_flow", "net_flow_year_earlier"])
    rows = [
        {"month": f"2026-0{m}", "net_flow": 1.0, "net_flow_year_earlier": 2.0 if m == 9 else None} for m in range(4, 10)
    ]
    assert findings(spec(two), rows)["sparse_series:flow"] == "sql_engineer"
    filled = [{**r, "net_flow_year_earlier": 2.0} for r in rows]
    assert "sparse_series:flow" not in findings(spec(two), filled)


def test_rows_that_repeat_months_are_no_kpi_and_no_line() -> None:
    kpi = tile("k", "kpi", "Customers on the book", value="net_flow")
    by_segment = [
        {"month": m, "segment": s, "net_flow": 1.0} for m in ("2026-08", "2026-09") for s in ("young", "senior")
    ]
    assert findings(spec(kpi), by_segment)["kpi_rows:flow"] == "sql_engineer"
    line = tile("a", x="month", y=["net_flow"])
    assert findings(spec(line), by_segment)["month_grain:flow"] == "sql_engineer"
    assert "month_grain:flow" not in findings(spec(line), [r for r in by_segment if r["segment"] == "young"])


def test_a_result_cut_at_the_row_cap_goes_to_the_sql_engineer() -> None:
    b = Brief.model_validate({**BRIEF, "metrics": [FLOW]})
    line = tile("a", x="month", y=["net_flow"])
    rows = [{"month": f"2026-0{m}", "net_flow": 1.0} for m in range(1, 10)]
    found = code_findings(
        spec(line),
        b,
        {"a": "flow"},
        {"flow": query(rows)},
        {"a": {"ok": True, "rows": rows, "truncated": True}},
        Facts([]),
        {},
    )
    assert "truncated:flow" in {f.key for f in found}


def test_a_saved_query_left_on_its_fixed_default_month_goes_to_the_sql_engineer() -> None:
    from bookdesk.banks import query_catalog

    saved = query_catalog().for_bank("cauchy")
    b = Brief.model_validate({**BRIEF, "metrics": [FLOW]})
    base = tile("a", "kpi", "Money moved to competitors", value="net_flow")
    defaulted = base.model_copy(
        update={
            "query_key": "outflow_summary",
            "parameters": {},
            "provenance": base.provenance.model_copy(update={"query_keys": ["outflow_summary"]}),
        }
    )
    rows = [{"net_flow": 1.0}]
    found = code_findings(
        spec(defaulted), b, {"a": "flow"}, {}, {"a": {"ok": True, "rows": rows}}, Facts([]), {}, saved
    )
    assert {f.key: f.owner for f in found}["default_window:flow"] == "sql_engineer"
    given = defaulted.model_copy(update={"parameters": {"month_from": "{as_of-3}", "month_to": "{as_of}"}})
    found = code_findings(spec(given), b, {"a": "flow"}, {}, {"a": {"ok": True, "rows": rows}}, Facts([]), {}, saved)
    assert "default_window:flow" not in {f.key for f in found}


# ---- the round-five guards (CAU-2203, OA-159): each fires on its planted fault, and not on the fixed one ----------

ARRIVALS = {"acquired:Old Bank": "2026-01"}
BOOK = ["accounts", "v_monthly_deposits", "account_balances_monthly"]
YEAR = [f"{2025 + (m + 9) // 12}-{(m + 9) % 12 + 1:02d}" for m in range(12)]  # 2025-10 to 2026-09


def sql_tile(tile_id: str, chart: str, title: str, sql: str, unit: str = "money", **encoding: Any) -> Tile:
    parameters = encoding.pop("parameters", {})
    t = tile(tile_id, chart, title, unit=unit, **encoding)
    return t.model_copy(update={"query_key": None, "sql": sql, "parameters": parameters})


def guards(
    t: Tile,
    rows: list[dict[str, Any]],
    *,
    truncated: bool = False,
    value: str = "net_flow",
    title: str = "Where savings go",
) -> dict[str, tuple[str, str]]:
    metric = {**FLOW, "unit": t.format.unit}
    b = Brief.model_validate({**BRIEF, "metrics": [metric]})
    found = code_findings(
        spec(t, title=title),
        b,
        {t.tile_id: "flow"},
        {"flow": query(rows, value=value)},
        {t.tile_id: {"ok": True, "rows": rows, "truncated": truncated}},
        Facts([str(rows)]),
        {},
        {},
        as_of="2026-09",
        arrivals=ARRIVALS,
        book=BOOK,
    )
    return {f.key: (f.owner, f.severity) for f in found}


def test_guard_acquired_book_goes_to_the_sql_engineer_unless_split_or_after_the_arrival() -> None:
    rows = [{"month": m, "cd_balance": 1_000_000.0 + i} for i, m in enumerate(YEAR)]
    counted = "SELECT month, SUM(end_balance) AS cd_balance FROM v_monthly_deposits WHERE product = 'cd' GROUP BY month"
    line = sql_tile("a", "month_line", "CD balances grew over the year", counted, x="month", y=["cd_balance"])
    assert guards(line, rows, value="cd_balance")["acquired_book:flow"] == ("sql_engineer", "blocking")
    split = counted.replace("WHERE", "WHERE origin NOT LIKE 'acquired:%' AND")
    assert "acquired_book:flow" not in guards(line.model_copy(update={"sql": split}), rows, value="cd_balance")
    by_origin = [{**r, "origin": o} for r in rows for o in ("legacy", "acquired:Old Bank")]
    assert "acquired_book:flow" not in guards(line, by_origin, value="cd_balance")  # rows split by origin
    since = [r for r in rows if str(r["month"]) >= "2026-01"]
    assert "acquired_book:flow" not in guards(line, since, value="cd_balance")  # nothing compared across it
    rates = sql_tile(
        "a",
        "month_line",
        "Rates fell",
        "SELECT month, rate AS cd_balance FROM interest_rates",
        x="month",
        y=["cd_balance"],
    )
    assert "acquired_book:flow" not in guards(rates, rows, value="cd_balance")  # no acquisition changes a rate
    # a KPI against a year earlier reaches back across the arrival too
    kpi_sql = (
        "SELECT SUM(end_balance) AS cd_balance, SUM(prior) AS cd_balance_year_earlier "
        "FROM v_monthly_deposits WHERE month = :m"
    )
    kpi = sql_tile(
        "k", "kpi", "CD balances against a year earlier", kpi_sql, value="cd_balance", parameters={"m": "{as_of}"}
    )
    assert (
        guards(kpi, [{"cd_balance": 2.0, "cd_balance_year_earlier": 1.0}], value="cd_balance")["acquired_book:flow"][0]
        == "sql_engineer"
    )


def test_guard_aggregation_label_holds_total_average_share_and_window_to_the_sql() -> None:
    avg_sql = (
        "WITH m AS (SELECT month, SUM(net_flow) AS f FROM account_balances_monthly GROUP BY month) "
        "SELECT ROUND(AVG(f)) AS net_flow FROM m WHERE month >= :month_from"
    )
    params = {"month_from": "{as_of-2}"}
    as_total = sql_tile(
        "k", "kpi", "Net outflow of the last three months", avg_sql, value="net_flow", parameters=params
    )
    assert guards(as_total, [{"net_flow": -5.0}])["aggregation_label:k"] == ("designer", "blocking")
    said = as_total.model_copy(update={"title": "Average net outflow a month over the last three months"})
    assert "aggregation_label:k" not in guards(said, [{"net_flow": -5.0}])
    total = said.model_copy(update={"title": "Total net outflow over the last three months"})
    assert "aggregation_label:k" in guards(total, [{"net_flow": -5.0}])
    six = said.model_copy(update={"title": "Average net outflow a month over the last six months"})
    assert "aggregation_label:k" in guards(six, [{"net_flow": -5.0}])  # the query reads three
    rows = [{"month": m, "net_flow": 1.0} for m in YEAR[-3:]]
    summed = tile("a", "month_bars", "Average outflow keeps rising", x="month", y=["net_flow"])  # the saved query sums
    from bookdesk.banks import query_catalog

    saved = query_catalog().for_bank("cauchy")
    b = Brief.model_validate({**BRIEF, "metrics": [FLOW]})

    def with_saved(t: Tile) -> set[str]:
        res = {t.tile_id: {"ok": True, "rows": rows}}
        found = code_findings(
            spec(t), b, {t.tile_id: "flow"}, {"flow": query(rows)}, res, Facts([]), {}, saved, as_of="2026-09"
        )
        return {f.key for f in found}

    assert "aggregation_label:a" in with_saved(summed)
    assert "aggregation_label:a" not in with_saved(summed.model_copy(update={"title": "Outflow keeps rising"}))
    share_word = summed.model_copy(update={"title": "A growing share of the book leaves"})
    assert "aggregation_label:a" in with_saved(share_word)  # a share over money


def test_guard_cut_claim_refuses_a_share_over_rows_a_limit_cuts() -> None:
    sql = "SELECT customer, has_intermediary AS net_flow FROM candidates ORDER BY balance DESC LIMIT 30"
    rows = [{"customer": f"c{i}", "net_flow": 1.0 if i % 2 else 0.0} for i in range(30)]
    table = sql_tile("t", "table", "Most candidates have no intermediary", sql, columns=["customer", "net_flow"])
    assert guards(table, rows)["cut_claim:t"] == ("designer", "blocking")
    plain = table.model_copy(update={"title": "The thirty largest candidates to call"})
    assert "cut_claim:t" not in guards(plain, rows)
    assert "cut_claim:t" not in guards(table, rows[:12])  # fewer rows than the limit: nothing is cut
    capped = table.model_copy(update={"sql": sql.removesuffix(" LIMIT 30")})
    assert "cut_claim:t" in guards(capped, rows, truncated=True)  # cut by the tile's own cap


def test_guard_ratio_words_reads_a_ratio_in_words_as_a_figure() -> None:
    from bookdesk.agents.dashboard_team.checks import ratio_claims, unsupported_ratios

    assert ratio_claims("add it as a third line; the last quarter") == []
    assert [v for _, v in ratio_claims("One in five leave; a third of them stay; half of them call; 3 in 10 move")] == [
        0.2,
        0.3,
        1 / 3,
        0.5,
    ]
    assert ratio_claims("the first half of 2026") == []
    assert unsupported_ratios("one in five", [{"share": 0.21}]) == []
    assert unsupported_ratios("one in five", [{"pct": 19.5}]) == []
    assert unsupported_ratios("one in five", [{"no_agent": 12, "candidates": 60}]) == []  # 12 of 60 in one row
    assert unsupported_ratios("one in five", [{"share": 0.3}]) == ["one in five"]
    share_rows = [{"month": m, "competitor_share": 0.3} for m in YEAR[-3:]]
    line = tile(
        "s", title="One in five euros that leave go to competitors", x="month", y=["competitor_share"], unit="share"
    )
    assert guards(line, share_rows, value="competitor_share")["ratio_words:s"] == ("designer", "blocking")
    held = [{**r, "competitor_share": 0.2} for r in share_rows]
    assert "ratio_words:s" not in guards(line, held, value="competitor_share")
    plain = line.model_copy(update={"title": "Competitors take a steady part of the outflow"})
    assert "ratio_words:*" in guards(
        plain, share_rows, value="competitor_share", title="Half of the outflow goes elsewhere"
    )


def test_guard_as_of_literal_goes_to_the_sql_engineer() -> None:
    rows = [{"month": "2026-09", "net_flow": 1.0}]
    planted = sql_tile(
        "k", "kpi", "Net flow", "SELECT '{as_of}' AS month, SUM(net_flow) AS net_flow FROM t", value="net_flow"
    )
    assert guards(planted, rows)["as_of_literal:flow"] == ("sql_engineer", "blocking")
    fixed = planted.model_copy(
        update={"sql": "SELECT :m AS month, SUM(net_flow) AS net_flow FROM t", "parameters": {"m": "{as_of}"}}
    )
    assert "as_of_literal:flow" not in guards(fixed, rows)


def test_column_aggregates_follow_an_alias_through_ctes() -> None:
    from bookdesk.agents.dashboard_team.checks import averaged, column_aggregates, summed

    sql = (
        "WITH m AS (SELECT month, SUM(net_flow) AS flow FROM b GROUP BY month), "
        "r AS (SELECT ROUND(AVG(flow), 0) AS net_flow FROM m) "
        "SELECT net_flow, CAST(n AS INTEGER) AS months, SUM(a) / SUM(b) AS ratio FROM r"
    )
    a = column_aggregates(sql)
    assert averaged("net_flow", a) and summed("flow", a) and not summed("ratio", a)
    assert averaged("avg_balance", {})  # by its name


def test_guard_kpi_comparison_needs_the_comparison_it_names() -> None:
    sql = "SELECT AVG(f) AS net_flow, AVG(b) AS net_flow_before_cut FROM t"
    kpi = sql_tile("k", "kpi", "Average net flow a month against before the cut", sql, value="net_flow")
    with_baseline = [{"net_flow": -5.0, "net_flow_before_cut": -1.0}]
    assert guards(kpi, with_baseline)["kpi_comparison:k"] == ("designer", "blocking")  # undeclared: declare it
    declared = kpi.model_copy(update={"encoding": kpi.encoding.model_copy(update={"y": ["net_flow_before_cut"]})})
    assert "kpi_comparison:k" not in guards(declared, with_baseline)
    assert guards(kpi, [{"net_flow": -5.0}])["kpi_comparison:flow"] == ("sql_engineer", "blocking")  # nothing to show
    yearly = kpi.model_copy(update={"title": "Average net flow a month against a year earlier"})
    months = [{"month": m, "net_flow": 1.0} for m in YEAR[-3:]]
    assert "kpi_comparison:flow" in guards(yearly, months)  # a month before is not a year earlier
    assert "kpi_comparison:flow" not in guards(yearly, [{**r, "net_flow_year_earlier": 2.0} for r in months])
    plain = kpi.model_copy(update={"title": "Average net flow a month"})
    assert not {k for k in guards(plain, [{"net_flow": -5.0}]) if k.startswith("kpi_comparison")}


def test_guard_kpi_comparison_takes_another_group_as_the_comparison() -> None:
    # live on acc: "Acquired ... far above our own rate" with own_dq_share in the row was sent back as having nothing
    sql = "SELECT AVG(d) AS acquired_dq_share, AVG(o) AS own_dq_share FROM v_monthly_loans"
    kpi = sql_tile("k", "kpi", "Acquired auto delinquency is far above our own rate", sql, value="acquired_dq_share")
    rows = [{"acquired_dq_share": 0.102, "own_dq_share": 0.011}]
    assert guards(kpi, rows)["kpi_comparison:k"] == ("designer", "blocking")  # declare it, not "nothing to compare"
    declared = kpi.model_copy(update={"encoding": kpi.encoding.model_copy(update={"y": ["own_dq_share"]})})
    assert "kpi_comparison:k" not in guards(declared, rows)
    alone = guards(kpi, [{"acquired_dq_share": 0.102}])
    assert alone["kpi_comparison:flow"] == ("sql_engineer", "blocking")  # no other figure: the query must add it


def test_guard_kpi_comparison_reads_rows_that_share_a_month() -> None:
    # live on acc ("Who is the fraud wave aimed at?"): two rows per month made the sort compare the rows themselves
    sql = "SELECT month, type, SUM(loss) AS loss FROM fraud_cases GROUP BY 1, 2"
    kpi = sql_tile("k", "kpi", "Loss after recovery against the month before", sql, value="loss")
    rows = [{"month": m, "type": t, "loss": 1.0} for m in YEAR[-2:] for t in ("phishing", "helpdesk")]
    assert not {k for k in guards(kpi, rows) if k.startswith("kpi_comparison")}  # two months: shown, and no crash


# ---- round 6 of the critics (CAU-2203 review round 1): the guards' gaps ----------------------------------------


def test_guard_acquired_book_judges_the_drawn_columns_not_the_word_origin() -> None:
    sql = (
        "SELECT month, SUM(nib) / SUM(bal) AS nib_share, "
        "SUM(CASE WHEN origin IN ('legacy','new') THEN nib END) / "
        "SUM(CASE WHEN origin IN ('legacy','new') THEN bal END) AS nib_share_legacy_new "
        "FROM v_monthly_deposits GROUP BY month"
    )
    rows = [{"month": m, "nib_share": 0.4, "nib_share_legacy_new": 0.42} for m in YEAR]
    all_books = sql_tile("a", "month_line", "The mix holds", sql, unit="share", x="month", y=["nib_share"])
    assert guards(all_books, rows, value="nib_share")["acquired_book:flow"][0] == "sql_engineer"
    like = all_books.model_copy(
        update={"encoding": all_books.encoding.model_copy(update={"y": ["nib_share_legacy_new"]})}
    )
    assert "acquired_book:flow" not in guards(like, rows, value="nib_share_legacy_new")


def test_guard_kpi_comparison_needs_a_named_target_drawn_as_its_column() -> None:
    months = [{"month": m, "net_flow": 1.0, "net_flow_ceiling": 2.0} for m in YEAR[-3:]]
    kpi = tile("k", "kpi", "Cost of deposits is below the ceiling", value="net_flow")
    assert guards(kpi, months)["kpi_comparison:k"] == ("designer", "blocking")  # the month before is no ceiling
    declared = kpi.model_copy(update={"encoding": kpi.encoding.model_copy(update={"y": ["net_flow_ceiling"]})})
    assert not {k for k in guards(declared, months) if k.startswith("kpi_comparison")}


def test_guard_cut_claim_reads_a_limit_parameter_and_leaves_superlatives_alone() -> None:
    from bookdesk.agents.dashboard_team.checks import claims_share

    assert not claims_share("Customers who moved the most money out, largest first")
    assert not claims_share("Half-year view of the book")
    assert claims_share("Most candidates have no intermediary") and claims_share("Most of the outflow is savings")
    sql = "SELECT customer, balance AS net_flow FROM candidates ORDER BY balance DESC LIMIT :limit"
    rows = [{"customer": f"c{i}", "net_flow": float(i)} for i in range(30)]
    table = sql_tile(
        "t", "table", "Most candidates hold little", sql, columns=["customer", "net_flow"], parameters={"limit": 30}
    )
    assert guards(table, rows)["cut_claim:t"] == ("designer", "blocking")
    assert "cut_claim:t" not in guards(table, rows[:12])


def test_ratio_words_need_the_whole_not_one_categorys_own_rate() -> None:
    from bookdesk.agents.dashboard_team.checks import unsupported_ratios

    partners = [
        {"partner": "No intermediary on record", "candidates": 779, "adoption_rate": 0.199},
        {"partner": "Advisers A", "candidates": 1200, "adoption_rate": 0.31},
        {"partner": "Advisers B", "candidates": 652, "adoption_rate": 0.25},
    ]
    assert unsupported_ratios("One in five candidates has no intermediary", partners) == ["One in five"]
    assert unsupported_ratios("Three in ten candidates have no intermediary", partners) == []  # 779 of 2,631
    assert unsupported_ratios("two in three", [{"income_account": 1264, "holders": 1863}]) == []


def test_the_reviewer_marks_only_a_ratio_no_tile_holds() -> None:
    from bookdesk.agents.dashboard_team.reviewer import _unchecked

    class Ctx:
        facts = Facts(["1264 1863"])

    results = {"k": {"ok": True, "rows": [{"income_account": 1264, "holders": 1863}]}}
    assert not _unchecked("About two in three holders use the bank for their income", Ctx(), results)  # type: ignore[arg-type]
    assert _unchecked("About one in ten holders use the bank for their income", Ctx(), results)  # type: ignore[arg-type]


def test_guard_acquired_book_accepts_a_split_by_a_label_from_origin_or_an_origin_column() -> None:
    labelled = (
        "SELECT b.month, CASE WHEN a.origin LIKE 'acquired:%' THEN 'acquired' ELSE 'legacy and new' END AS book, "
        "SUM(b.net_flow) AS net_flow FROM account_balances_monthly b JOIN accounts a USING (account_id) GROUP BY 1, 2"
    )
    rows = [{"month": m, "book": k, "net_flow": 1.0} for m in YEAR for k in ("acquired", "legacy and new")]
    split = sql_tile("a", "month_line", "Flows by book", labelled, x="month", y=["net_flow"], series="book")
    assert "acquired_book:flow" not in guards(split, rows)
    filtered = (
        "SELECT b.month, a.origin AS origin, SUM(b.net_flow) AS net_flow FROM account_balances_monthly b "
        "JOIN accounts a USING (account_id) WHERE a.origin IN ('legacy', 'new') GROUP BY 1, 2"
    )
    kept = [{"month": m, "origin": o, "net_flow": 1.0} for m in YEAR for o in ("legacy", "new")]
    by_origin = sql_tile(
        "b", "month_line", "Flows of the legacy and new book", filtered, x="month", y=["net_flow"], series="origin"
    )
    assert "acquired_book:flow" not in guards(by_origin, kept)


def test_ratio_words_read_a_bound_or_an_approximation() -> None:
    """After #38 (CAU-2203): "less than half" is an inequality, not a claim of one half."""
    from bookdesk.agents.dashboard_team.checks import ratio_bounds, unsupported_ratios

    title = "Rate-cut movers now hold less than half of what they held before the cut"
    assert ratio_bounds(title) == [("less than half of", 0.5, "<")]
    assert unsupported_ratios(title, [{"balance_now": 17_640_780, "balance_before_cut": 45_200_000}]) == []  # 0.39
    assert unsupported_ratios(title, [{"balance_now": 24_860_000, "balance_before_cut": 45_200_000}]) == [
        "less than half of"
    ]  # 0.55
    assert unsupported_ratios("more than a third of the book", [{"share": 0.30}]) == ["more than a third of"]
    assert unsupported_ratios("more than a third of the book", [{"share": 0.40}]) == []
    assert unsupported_ratios("half of what they held", [{"now": 17_640_780, "before": 45_200_000}]) == ["half of"]
    assert unsupported_ratios("about one in five", [{"share": 0.24}]) == []  # within 5 points
    assert unsupported_ratios("about one in five", [{"share": 0.27}]) == ["about one in five"]
    assert unsupported_ratios("at least half of them", [{"share": 0.5}]) == []
    assert unsupported_ratios("at most a quarter of them", [{"share": 0.3}]) == ["at most a quarter of"]
