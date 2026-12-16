"""
The key-result arithmetic: plain functions over rows, no framework, no I/O. The value of a formula
as of a month, the position against baseline and targets, the status from the rule, and the formula
in words. A line-by-line port of `server/okr/compute.ts` at 2167673; the numbers follow JavaScript
(every value a double, sums left to right, `String(x)` through `bookdesk.jsonish.js`) so the parity
fixtures hold to the last digit the engine gives.
"""

from __future__ import annotations

import math
import re
from collections.abc import Mapping, Sequence
from typing import Any

from bookdesk.jsonish import js
from bookdesk.okr.schema import (
    Direction,
    OkrFilter,
    OkrFormula,
    OkrKeyResult,
    OkrSide,
    OkrStatus,
    OkrStatusRule,
    OkrTarget,
    OkrWindow,
    Scalar,
)

Row = Mapping[str, Any]
MonthValue = dict[str, Any]  # {"month": "2026-09", "value": float | None, "expected"?: float}

_NUMBER = re.compile(r"^[+-]?(\d+\.?\d*|\.\d+)([eE][+-]?\d+)?$")
_HEX = re.compile(r"^0[xX][0-9a-fA-F]+$|^0[bB][01]+$|^0[oO][0-7]+$")
_AS_OF = re.compile(r"\{as_of(?:-(\d+))?\}")


def _js_number(v: object) -> float:
    """`Number(v)` for the values a row or a configuration holds; NaN where JavaScript gives NaN."""
    if isinstance(v, bool):
        return 1.0 if v else 0.0
    if isinstance(v, int | float):
        return float(v)
    if isinstance(v, str):
        text = v.strip()
        if text == "":
            return 0.0
        if _NUMBER.match(text):
            return float(text)
        if _HEX.match(text):
            return float(int(text, 0))
        if text in ("Infinity", "+Infinity"):
            return math.inf
        if text == "-Infinity":
            return -math.inf
        return math.nan
    return math.nan


def num(v: object) -> float | None:
    """A finite number or None: `null`, `undefined`, `""` and anything `Number()` cannot read are no value."""
    if v is None or v == "":
        return None
    x = _js_number(v)
    return x if math.isfinite(x) else None


def shift_month(month: str, k: int) -> str:
    """`2026-09` plus or minus k months."""
    y, m = (int(p) for p in month.split("-"))
    idx = y * 12 + (m - 1) + k
    return f"{idx // 12}-{idx % 12 + 1:02d}"


def months_between(start: str, end: str) -> int:
    """Whole months from `start` to `end`; negative when `end` is earlier."""
    fy, fm = (int(p) for p in start.split("-"))
    ty, tm = (int(p) for p in end.split("-"))
    return (ty - fy) * 12 + (tm - fm)


def resolve_parameters(parameters: Mapping[str, Scalar] | None, as_of: str) -> dict[str, Any]:
    """Resolves `{as_of}` and `{as_of-N}` in a parameter value."""
    out: dict[str, Any] = {}
    for k, v in (parameters or {}).items():
        if isinstance(v, str):
            out[k] = _AS_OF.sub(lambda m: shift_month(as_of, -int(m.group(1))) if m.group(1) else as_of, v)
        else:
            out[k] = v
    return out


def window_months(as_of: str, window: OkrWindow) -> list[str]:
    """The months a window covers, oldest first."""
    if window.kind == "point":
        return [as_of]
    if window.kind == "year_to_date":
        first = f"{as_of[:4]}-01"
        return [shift_month(first, i) for i in range(months_between(first, as_of) + 1)]
    n = max(1, window.months if window.months is not None else 1)
    return [shift_month(as_of, i - (n - 1)) for i in range(n)]


def _like(pattern: str) -> re.Pattern[str]:
    body = "".join(".*" if c == "%" else "." if c == "_" else re.escape(c) for c in pattern)
    return re.compile(body, re.IGNORECASE)


def _strict_equal(a: object, b: object) -> bool:
    """JavaScript `===` on the scalars a row and a filter hold: numbers by value, no bool-int crossover."""
    if isinstance(a, bool) or isinstance(b, bool):
        return isinstance(a, bool) and isinstance(b, bool) and a is b
    if isinstance(a, int | float) and isinstance(b, int | float):
        return float(a) == float(b)
    return type(a) is type(b) and a == b


def _same(x: object, v: object) -> bool:
    return _strict_equal(x, v) or js(x) == js(v)


def matches(row: Row, filters: Sequence[OkrFilter] | None) -> bool:
    for f in filters or []:
        v = row.get(f.column)
        if f.equals is not None and not _same(v, f.equals):
            return False
        if f.in_ is not None and not any(_same(x, v) for x in f.in_):
            return False
        if f.not_in is not None and any(_same(x, v) for x in f.not_in):
            return False
        if f.gte is not None:
            n = num(v)
            if not ((n if n is not None else -math.inf) >= f.gte):
                return False
        if f.lte is not None:
            n = num(v)
            if not ((n if n is not None else math.inf) <= f.lte):
                return False
        if f.like is not None and not _like(f.like).fullmatch(js(v) if v is not None else ""):
            return False
    return True


def side_by_month(rows: Sequence[Row], side: OkrSide, formula: OkrFormula, as_of: str) -> dict[str, float]:
    """
    One side of a formula summed per month: rows that pass the formula's and the side's filters,
    grouped by the month column. Without a month column every row belongs to the as-of month.
    """
    out: dict[str, float] = {}
    for r in rows:
        if not matches(r, formula.filters) or not matches(r, side.filters):
            continue
        month = js(r.get(formula.month_column)) if formula.month_column else as_of
        v = num(r.get(side.column))
        if v is None:
            continue
        out[month] = out.get(month, 0.0) + v
    return out


def _sum(values: Sequence[float]) -> float:
    """Left to right, as `reduce((a, b) => a + b, 0)` does (Python 3.12's `sum` compensates)."""
    total = 0.0
    for v in values:
        total += v
    return total


def aggregate(values: Sequence[float], how: str | None) -> float | None:
    if not values:
        return None
    if how == "last":
        return values[-1]
    total = _sum(values)
    return total / len(values) if how == "mean" else total


def _side_value(rows: Sequence[Row], side: OkrSide, formula: OkrFormula, as_of: str, months: list[str]) -> float | None:
    """
    A month of the window with no row counts as zero in a sum or a mean (a count or a flow with
    nothing to report), and is left out of `last` and of a point window (a balance that does not
    exist). A window with no row at all has no value.
    """
    by_month = side_by_month(rows, side, formula, as_of)
    how = side.aggregate or "sum"
    present = [m for m in months if m in by_month]
    if not present:
        return None
    fill = formula.window.kind != "point" and how != "last"
    return aggregate([by_month.get(m, 0.0) for m in (months if fill else present)], how)


def formula_value(formula: OkrFormula, rows: Sequence[Row], as_of: str) -> float | None:
    """
    The value of a formula as of a month, from the rows its query returned. For a query without a
    month column the rows must already be the ones for that month (the parameters chose it).
    """
    months = window_months(as_of, formula.window)
    scale = formula.scale if formula.scale is not None else 1
    if formula.kind == "measure":
        if formula.measure is None:
            return None
        v = _side_value(rows, formula.measure, formula, as_of, months)
        return None if v is None else v * scale
    if formula.numerator is None or formula.denominator is None:
        return None
    n = _side_value(rows, formula.numerator, formula, as_of, months)
    d = _side_value(rows, formula.denominator, formula, as_of, months)
    if n is None or d is None or d == 0:
        return None
    return (n / d) * scale


def formula_columns(formula: OkrFormula) -> list[str]:
    """The columns a formula reads, for the "How this is measured" text and the tests."""
    cols: dict[str, None] = {}
    if formula.month_column:
        cols[formula.month_column] = None
    for f in formula.filters or []:
        cols[f.column] = None
    for side in (formula.measure, formula.numerator, formula.denominator):
        if side is None:
            continue
        cols[side.column] = None
        for f in side.filters or []:
            cols[f.column] = None
    return list(cols)


# --------------------------------------------------------------------------------------------
# Position and status


def _eps(b: float) -> float:
    """Rounding slack: a baseline or threshold stored with four significant digits still equals the queried value."""
    return abs(b) * 5e-4 + 1e-9


def at_least_as_good(a: float, b: float, direction: Direction) -> bool:
    """True when `a` is at least as good as `b` in the key result's direction."""
    return a >= b - _eps(b) if direction == "higher" else a <= b + _eps(b)


def at_least_as_bad(a: float, b: float, direction: Direction) -> bool:
    """True when `a` is at least as bad as `b` in the key result's direction."""
    return a <= b + _eps(b) if direction == "higher" else a >= b - _eps(b)


def final_target(targets: Sequence[OkrTarget]) -> OkrTarget | None:
    """The last target by horizon."""
    return sorted(targets, key=lambda t: t.horizon)[-1] if targets else None


def progress_of(kr: OkrKeyResult, value: float | None) -> float | None:
    """
    Share of the way from the baseline to the last target, clamped to 0..1; None without a value and
    None when the target is not better than the baseline (a target that allows for a loss is a limit,
    not a distance to travel).
    """
    target = final_target(kr.targets)
    if value is None or target is None:
        return None
    span = target.value - kr.baseline.value
    if span == 0 or not at_least_as_good(target.value, kr.baseline.value, kr.direction):
        return None
    return max(0.0, min(1.0, (value - kr.baseline.value) / span))


def expected_on_glide(kr: OkrKeyResult, month: str) -> float:
    """
    Glide path: the value the straight line from the baseline through the targets expects at a
    month. Before the baseline month it is the baseline; after the last horizon it is the last target.
    """
    points: list[tuple[str, float]] = [(kr.baseline.as_of, kr.baseline.value)]
    points += [(t.horizon, t.value) for t in sorted(kr.targets, key=lambda t: t.horizon)]
    if month <= points[0][0]:
        return points[0][1]
    for i in range(1, len(points)):
        a, b = points[i - 1], points[i]
        if month <= b[0]:
            span = months_between(a[0], b[0])
            t = 1.0 if span <= 0 else months_between(a[0], month) / span
            return a[1] + (b[1] - a[1]) * t
    return points[-1][1]


def _judge_one(value: float, expected: float | None, kr: OkrKeyResult, rule: OkrStatusRule) -> OkrStatus:
    if rule.kind == "glide":
        line = expected if expected is not None else kr.baseline.value
        if at_least_as_good(value, line, kr.direction):
            return "on_track"
        tolerance = rule.tolerance if rule.tolerance is not None else 0
        worst_allowed = line - tolerance if kr.direction == "higher" else line + tolerance
        return "behind" if at_least_as_good(value, worst_allowed, kr.direction) else "breached"
    if rule.breached_at is not None and at_least_as_bad(value, rule.breached_at, kr.direction):
        return "breached"
    if rule.on_track_at is not None and at_least_as_good(value, rule.on_track_at, kr.direction):
        return "on_track"
    return "behind"


def _expected(kr: OkrKeyResult, j: MonthValue) -> float:
    e = j.get("expected")
    return float(e) if e is not None else expected_on_glide(kr, j["month"])


def status_of(kr: OkrKeyResult, rule: OkrStatusRule, judged: Sequence[MonthValue]) -> OkrStatus:
    """
    The status from the rule over the judged months. `each`: breached if any month is, on track only
    if every month is; `mean`: the mean of the judged values is judged once. Months without a value
    are left out; no values at all is unknown.
    """
    present = [j for j in judged if j.get("value") is not None]
    if not present:
        return "unknown"
    if rule.judge == "mean":
        value = _sum([float(j["value"]) for j in present]) / len(present)
        expected = _sum([_expected(kr, j) for j in present]) / len(present) if rule.kind == "glide" else None
        return _judge_one(value, expected, kr, rule)
    verdicts = [
        _judge_one(float(j["value"]), _expected(kr, j) if rule.kind == "glide" else None, kr, rule) for j in present
    ]
    if "breached" in verdicts:
        return "breached"
    if all(v == "on_track" for v in verdicts):
        return "on_track"
    return "behind"


# --------------------------------------------------------------------------------------------
# Words


def _filter_words(filters: Sequence[OkrFilter] | None) -> str:
    parts: list[str] = []
    for f in filters or []:
        if f.equals is not None:
            parts.append(f"{f.column} = {js(f.equals)}")
        if f.in_ is not None:
            parts.append(f"{f.column} in ({', '.join(js(x) for x in f.in_)})")
        if f.not_in is not None:
            parts.append(f"{f.column} not in ({', '.join(js(x) for x in f.not_in)})")
        if f.gte is not None:
            parts.append(f"{f.column} >= {js(f.gte)}")
        if f.lte is not None:
            parts.append(f"{f.column} <= {js(f.lte)}")
        if f.like is not None:
            parts.append(f"{f.column} like '{f.like}'")
    return " and ".join(parts)


def _side_words(side: OkrSide, window: OkrWindow) -> str:
    how = side.aggregate or "sum"
    if window.kind == "point":
        across = ""
    elif how == "mean":
        across = ", averaged over the window"
    elif how == "last":
        across = ", the last month of the window"
    else:
        across = ", summed over the window"
    where = f" where {_filter_words(side.filters)}" if side.filters else ""
    return f"{side.column} summed per month{where}{across}"


def _window_words(window: OkrWindow) -> str:
    if window.kind == "point":
        return "the as-of month"
    if window.kind == "year_to_date":
        return "January of the as-of year to the as-of month"
    return f"the last {window.months if window.months is not None else 1} months ending at the as-of month"


def _rule_words(kr: OkrKeyResult, rule: OkrStatusRule) -> str:
    if rule.months == 1:
        months = "the as-of month"
    else:
        months = f"the last {rule.months} monthly values{', on their mean' if rule.judge == 'mean' else ', each'}"
    if rule.kind == "glide":
        side = "above" if kr.direction == "higher" else "below"
        tolerance = js(rule.tolerance if rule.tolerance is not None else 0)
        return (
            f"Status is judged over {months} against the straight line from the baseline to the targets: "
            f"on track at or {side} the line, breached when worse than the line by more than {tolerance}, "
            "otherwise behind."
        )
    better = "at or above" if kr.direction == "higher" else "at or below"
    worse = "at or below" if kr.direction == "higher" else "at or above"
    parts = [f"Status is judged over {months}"]
    if rule.on_track_at is not None:
        parts.append(f"on track {better} {js(rule.on_track_at)}")
    if rule.breached_at is not None:
        parts.append(f"breached {worse} {js(rule.breached_at)}")
    return f"{': '.join(parts)}, otherwise behind."


def describe_formula(kr: OkrKeyResult) -> str:
    """The formula, window, direction and rule in one paragraph, from the configuration alone."""
    f = kr.formula
    params = ", ".join(f"{k} = {js(v)}" for k, v in (f.parameters or {}).items())
    month = (
        f", one row set for all months, month in column {f.month_column}"
        if f.month_column
        else ", run for the as-of month"
    )
    source = f"Query {f.query}{f' ({params})' if params else ''}{month}"
    where = f"Rows kept: {_filter_words(f.filters)}." if f.filters else "All rows kept."
    if f.kind == "measure" and f.measure is not None:
        body = f"Measure: {_side_words(f.measure, f.window)}."
    elif f.numerator is not None and f.denominator is not None:
        body = (
            f"Numerator: {_side_words(f.numerator, f.window)}. Denominator: {_side_words(f.denominator, f.window)}. "
            "The result is numerator over denominator."
        )
    else:
        body = ""
    scale = f" Multiplied by {js(f.scale)}." if f.scale and f.scale != 1 else ""
    direction = f"{'Higher' if kr.direction == 'higher' else 'Lower'} is better."
    targets = ", ".join(f"{js(t.value)} by {t.horizon}" for t in kr.targets)
    baseline = f"Baseline {js(kr.baseline.value)} at {kr.baseline.as_of}; targets {targets}."
    parts = [
        f"{source}.",
        where,
        body,
        f"Window: {_window_words(f.window)}.{scale}",
        direction,
        baseline,
        _rule_words(kr, kr.status_rule),
    ]
    return " ".join(p for p in parts if p)
