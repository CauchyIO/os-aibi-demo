"""The key-result arithmetic on hand-made rows: the compute cases of tests/server/okr.test.ts at 2167673, one to one."""

from __future__ import annotations

import pytest

from bookdesk.okr.compute import (
    describe_formula,
    expected_on_glide,
    formula_columns,
    formula_value,
    matches,
    months_between,
    progress_of,
    resolve_parameters,
    shift_month,
    status_of,
    window_months,
)
from bookdesk.okr.schema import OkrFilter, OkrWindow

from .okr_builders import FLOWS, formula, kr

pytestmark = pytest.mark.unit


def filters(*items: dict[str, object]) -> list[OkrFilter]:
    return [OkrFilter.model_validate(f) for f in items]


# months and parameters


def test_shifts_months_across_year_ends_and_counts_between_them() -> None:
    assert shift_month("2026-01", -1) == "2025-12"
    assert shift_month("2026-11", 2) == "2027-01"
    assert months_between("2026-09", "2027-12") == 15
    assert months_between("2026-09", "2026-06") == -3


def test_resolves_as_of_and_as_of_minus_n_and_leaves_other_values_alone() -> None:
    resolved = resolve_parameters(
        {"as_of": "{as_of}", "month_from": "{as_of-6}", "product": "savings", "limit": 5}, "2026-09"
    )
    assert resolved == {"as_of": "2026-09", "month_from": "2026-03", "product": "savings", "limit": 5}


def test_lists_the_months_a_window_covers_oldest_first() -> None:
    assert window_months("2026-09", OkrWindow.model_validate({"kind": "point"})) == ["2026-09"]
    assert window_months("2026-02", OkrWindow.model_validate({"kind": "last_months", "months": 3})) == [
        "2025-12",
        "2026-01",
        "2026-02",
    ]
    assert window_months("2026-03", OkrWindow.model_validate({"kind": "year_to_date"})) == [
        "2026-01",
        "2026-02",
        "2026-03",
    ]


def test_matches_rows_on_equals_in_gte_lte_and_like() -> None:
    row = {"product": "savings", "origin": "acquired:Example State Bank", "n": 3, "flag": True}
    assert matches(row, filters({"column": "product", "equals": "savings"}))
    assert matches(row, filters({"column": "product", "in": ["cd", "savings"]}))
    assert not matches(row, filters({"column": "product", "not_in": ["savings"]}))
    assert matches(row, filters({"column": "n", "gte": 2}, {"column": "n", "lte": 3}))
    assert not matches(row, filters({"column": "n", "gte": 4}))
    assert matches(row, filters({"column": "origin", "like": "acquired:%"}))
    assert matches(row, filters({"column": "flag", "equals": True}))
    assert matches(row, None)
    # JavaScript's === and String(): true is not 1, a number equals its string form
    assert not matches({"flag": 1}, filters({"column": "flag", "equals": True}))
    assert matches({"n": 3.0}, filters({"column": "n", "equals": "3"}))


# formula values


def test_averages_a_filtered_measure_over_the_last_three_months() -> None:
    assert formula_value(kr().formula, FLOWS, "2026-09") == pytest.approx((-816573 - 593251 - 595347) / 3, abs=1e-3)


def test_takes_a_point_value_and_ignores_months_outside_the_window() -> None:
    f = formula(window={"kind": "point"}, measure={"column": "net_flow", "aggregate": "last"})
    assert formula_value(f, FLOWS, "2026-08") == -593251
    assert formula_value(f, FLOWS, "2026-10") is None


def test_divides_summed_numerators_by_summed_denominators_with_a_scale_and_sums_over_the_window() -> None:
    rows = [
        {"month": "2026-08", "cohort": "payment", "family": "scam", "cases": 4, "open_accounts": 1900},
        {"month": "2026-09", "cohort": "payment", "family": "scam", "cases": 8, "open_accounts": 1932},
        {"month": "2026-09", "cohort": "payment", "family": "card", "cases": 1, "open_accounts": 1932},
    ]
    f = formula(
        kind="ratio",
        query="q",
        filters=[{"column": "family", "equals": "scam"}],
        measure=None,
        numerator={"column": "cases"},
        denominator={"column": "open_accounts"},
        window={"kind": "last_months", "months": 2},
        scale=1000,
    )
    assert formula_value(f, rows, "2026-09") == pytest.approx((12 / 3832) * 1000, abs=1e-6)


def test_sums_the_numerator_and_averages_the_denominator_when_told_to() -> None:
    rows = [
        {"month": "2026-08", "product": "a", "charged_off": 10, "balance": 1000},
        {"month": "2026-08", "product": "b", "charged_off": 0, "balance": 1000},
        {"month": "2026-09", "product": "a", "charged_off": 20, "balance": 3000},
    ]
    f = formula(
        kind="ratio",
        query="q",
        filters=None,
        measure=None,
        numerator={"column": "charged_off", "aggregate": "sum"},
        denominator={"column": "balance", "aggregate": "mean"},
        window={"kind": "last_months", "months": 2},
        scale=10000,
    )
    # 30 charged off over an average book of (2000 + 3000) / 2
    assert formula_value(f, rows, "2026-09") == pytest.approx((30 / 2500) * 10000, abs=1e-6)


def test_counts_a_month_without_a_row_as_zero_in_a_sum_or_a_mean_and_leaves_it_out_of_a_point_value() -> None:
    base = {"kind": "measure", "query": "q", "month_column": "month", "window": {"kind": "last_months", "months": 3}}
    rows = [{"month": "2026-07", "loss": 30}, {"month": "2026-09", "loss": 60}]
    mean = formula(**base, filters=None, measure={"column": "loss", "aggregate": "mean"})
    assert formula_value(mean, rows, "2026-09") == 30
    total = formula(**base, filters=None, measure={"column": "loss", "aggregate": "sum"})
    assert formula_value(total, rows, "2026-09") == 90
    point = formula(
        **{**base, "window": {"kind": "point"}}, filters=None, measure={"column": "loss", "aggregate": "last"}
    )
    assert formula_value(point, rows, "2026-08") is None


def test_treats_a_query_without_a_month_column_as_the_as_of_month_and_a_zero_denominator_as_no_value() -> None:
    f = formula(
        kind="ratio",
        query="q",
        month_column=None,
        filters=None,
        measure=None,
        numerator={"column": "a"},
        denominator={"column": "b"},
        window={"kind": "point"},
    )
    assert formula_value(f, [{"a": 1, "b": 4}], "2026-09") == 0.25
    assert formula_value(f, [{"a": 1, "b": 0}], "2026-09") is None
    assert formula_value(f, [], "2026-09") is None


def test_names_the_columns_a_formula_reads() -> None:
    assert sorted(formula_columns(kr().formula)) == ["month", "net_flow", "product"]


# status and position


def test_judges_a_threshold_rule_in_the_key_results_direction() -> None:
    k = kr()
    assert status_of(k, k.status_rule, [{"month": "2026-09", "value": -668390}]) == "behind"
    assert status_of(k, k.status_rule, [{"month": "2026-09", "value": -250000}]) == "on_track"
    assert status_of(k, k.status_rule, [{"month": "2026-09", "value": -900000}]) == "breached"
    lower = kr(
        direction="lower",
        status_rule={"kind": "threshold", "months": 1, "judge": "each", "on_track_at": 0.05, "breached_at": 0.1},
    )
    assert status_of(lower, lower.status_rule, [{"month": "2026-09", "value": 0.05}]) == "on_track"
    assert status_of(lower, lower.status_rule, [{"month": "2026-09", "value": 0.07}]) == "behind"
    assert status_of(lower, lower.status_rule, [{"month": "2026-09", "value": 0.12}]) == "breached"


def test_needs_every_judged_month_for_on_track_and_any_for_breached_or_judges_the_mean() -> None:
    each = kr(
        status_rule={"kind": "threshold", "months": 3, "judge": "each", "on_track_at": -300000, "breached_at": -900000}
    )
    judged = [
        {"month": "2026-07", "value": -100000},
        {"month": "2026-08", "value": -400000},
        {"month": "2026-09", "value": -100000},
    ]
    assert status_of(each, each.status_rule, judged) == "behind"
    assert (
        status_of(each, each.status_rule, [judged[0], {"month": "2026-08", "value": -950000}, judged[2]]) == "breached"
    )
    mean = kr(
        status_rule={"kind": "threshold", "months": 3, "judge": "mean", "on_track_at": -300000, "breached_at": -900000}
    )
    assert status_of(mean, mean.status_rule, judged) == "on_track"
    assert status_of(each, each.status_rule, [{"month": "2026-09", "value": None}]) == "unknown"


def test_walks_the_glide_path_from_the_baseline_through_the_targets() -> None:
    k = kr(
        baseline={"value": 100, "as_of": "2026-09"},
        targets=[{"horizon": "2026-12", "value": 130}, {"horizon": "2027-12", "value": 250}],
    )
    assert expected_on_glide(k, "2026-06") == 100
    assert expected_on_glide(k, "2026-09") == 100
    assert expected_on_glide(k, "2026-10") == 110
    assert expected_on_glide(k, "2026-12") == 130
    assert expected_on_glide(k, "2027-06") == 190
    assert expected_on_glide(k, "2028-03") == 250


def test_judges_a_glide_rule_with_its_tolerance() -> None:
    glide = {"kind": "glide", "months": 1, "judge": "each", "tolerance": 5}
    k = kr(
        baseline={"value": 100, "as_of": "2026-09"}, targets=[{"horizon": "2026-12", "value": 130}], status_rule=glide
    )
    assert status_of(k, k.status_rule, [{"month": "2026-09", "value": 100}]) == "on_track"
    assert status_of(k, k.status_rule, [{"month": "2026-10", "value": 112}]) == "on_track"
    assert status_of(k, k.status_rule, [{"month": "2026-10", "value": 106}]) == "behind"
    assert status_of(k, k.status_rule, [{"month": "2026-10", "value": 104}]) == "breached"
    # a target below the baseline is allowed: the line falls, and the value is judged against it
    allowed = kr(
        baseline={"value": 977, "as_of": "2026-06"},
        targets=[{"horizon": "2026-12", "value": 845}],
        status_rule={**glide, "tolerance": 10},
    )
    assert status_of(allowed, allowed.status_rule, [{"month": "2026-09", "value": 905}]) == "behind"
    assert status_of(allowed, allowed.status_rule, [{"month": "2026-09", "value": 880}]) == "breached"
    assert progress_of(allowed, 880) is None
    lower = kr(
        direction="lower",
        baseline={"value": 131, "as_of": "2026-09"},
        targets=[{"horizon": "2026-12", "value": 120}],
        status_rule=glide,
    )
    assert status_of(lower, lower.status_rule, [{"month": "2026-09", "value": 131}]) == "on_track"
    assert status_of(lower, lower.status_rule, [{"month": "2026-12", "value": 124}]) == "behind"
    assert status_of(lower, lower.status_rule, [{"month": "2026-12", "value": 126}]) == "breached"


def test_measures_progress_toward_the_last_target_clamped() -> None:
    k = kr()
    assert progress_of(k, -668390) == 0
    assert progress_of(k, -278558.5) == pytest.approx(0.5, abs=1e-6)
    assert progress_of(k, 10) == 1
    assert progress_of(k, None) is None


def test_describes_the_formula_from_the_configuration_alone() -> None:
    text = describe_formula(kr())
    for part in (
        "deposit_net_flow_by_product_month",
        "product = savings",
        "net_flow",
        "last 3 months",
        "Higher is better",
    ):
        assert part in text
    assert "on track at or above -300000" in text
