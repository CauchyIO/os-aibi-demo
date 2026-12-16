"""
The reviewer's code checks (CAU-2184): what a dashboard must hold before it ships, checked in code on the
specification and on every tile's result, never by looking at a picture (Victor, 2026-10-20: layout and
colour in code, no screenshots). The renderer's own limits stand in for a visual review, so the figures
below mirror the client and say where each one comes from:

- a chart tile's title is the panel's `h2`, 16 px semibold, at most 60 characters a line
  (`src/ui/components/panel.tsx`); a KPI's label is 14 px (`kpi.tsx`);
- a row of one tile is the page's width, two share it from `lg`, three from `lg`, four from `xl` (two
  from `md`) (`src/ui/lib/dashboards.ts` `rowColumns`); a phone gives a tile about 300 px;
- a category bar's label is cut at 180 px of 12 px text (`src/ui/lib/chart.ts` `categoryAxisOptions`);
- a dashboard tile's pivoted series take the bank's ramp after its accent, one colour per key in the keys'
  sorted order (`keyed`), 7 colours from `--chart-cat-2` to `--chart-cat-8`, cycling past the seventh; a stacked
  area or more than three columns takes the same 7; up to three unpivoted columns take the "ours" palette
  (accent and two neutrals); the specification carries no colour, and the renderer hands out the red token
  only to a single measure of money lost or late (`LOSS` in `src/ui/components/dashboard-tile.tsx`)
  (`tests/bookdesk/agents/dashboard_team/test_checks.py` holds the renderer to both).

Each finding names the agent that owns the fault, blocking or advisory, and a key that stays the same
from round to round, so the loop sees a finding come back.

The guards the round-five critics proposed (CAU-2203, OA-159) read what the team writes against what its SQL
computes: an acquired book compared across the month it arrived (`acquired_book`), a title whose total, average,
share or window is not what the SQL aggregates (`aggregation_label`), a share claimed over a cut result
(`cut_claim`), a ratio in words the rows do not hold (`ratio_words`), and `{as_of}` written inside SQL text
(`as_of_literal`), where it is never replaced.
"""

from __future__ import annotations

import math
import re
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from bookdesk.agents.dashboard_team.brief import Brief, Metric, MetricQuery
from bookdesk.agents.senior.drafts import Facts
from bookdesk.dashboards.builder import ReviewFinding
from bookdesk.dashboards.spec import MONTH_CHARTS, DashboardSpec, Tile
from bookdesk.data.sql_files import SavedQuery
from bookdesk.model.guards import SqlGuardError, guard_sql

TITLE_LINES = 3
KPI_LABEL_LINES = 2
TITLE_CHARS_DESKTOP = {1: 60, 2: 50, 3: 32, 4: 24}  # characters a line of a chart title, by tiles in its row
TITLE_CHARS_PHONE = 34
KPI_CHARS_DESKTOP = {1: 70, 2: 50, 3: 36, 4: 26}
KPI_CHARS_PHONE = 40
CATEGORY_LABEL_CHARS = 28
MAX_CATEGORIES = 12
SERIES_COLOURS = 7  # the ramp after the accent
OURS_COLOURS = 3
MAX_TILES = 8

# how a send-back names a finding to the user, by check
PHRASES = {
    "title_length": "a title too long for its tile",
    "kpi_label_length": "a KPI label too long for its row",
    "series_colours": "a chart with more series than colours",
    "categories": "a chart with too many categories",
    "one_point": "a chart with a single point",
    "encoding": "a chart that names a column its query lacks",
    "tile_unit": "a tile shown in another unit than its metric",
    "number_guard": "a title with a figure not in the data",
    "metric_missing": "a metric no tile shows",
    "unknown_metric": "a tile for a metric not in the brief",
    "too_many_tiles": "more tiles than a reader takes in",
    "category_labels": "category labels the chart will cut",
    "unit_values": "a query whose values are in another unit",
    "empty": "a query that returns no rows",
    "run_failed": "a query that fails",
    "sql_guard": "a query the SQL guard refuses",
    "grain": "a query with the wrong grain",
    "nulls": "a query with missing values",
    "kpi_rows": "a KPI over rows that are not one per month",
    "month_grain": "a line through rows that repeat months",
    "truncated": "a query cut at the tile's row cap",
    "default_window": "a query left on a fixed default month",
    "sparse_series": "a series missing in most months",
    "acquired_book": "an acquired book counted in a comparison across its arrival",
    "aggregation_label": "a title that names another aggregate or window than its query's",
    "cut_claim": "a share claimed over a cut result",
    "ratio_words": "a ratio in words not in the data",
    "as_of_literal": "a query with {as_of} inside its SQL",
    "kpi_comparison": "a KPI that names a comparison it does not show",
    "model": "the reviewer's reading",
}


@dataclass(frozen=True)
class Problem:
    check: str
    severity: str  # "blocking" | "advisory"
    text: str


def max_title_chars(tiles_in_row: int) -> int:
    n = min(max(tiles_in_row, 1), 4)
    return TITLE_LINES * min(TITLE_CHARS_DESKTOP[n], TITLE_CHARS_PHONE)


def max_kpi_label_chars(tiles_in_row: int) -> int:
    n = min(max(tiles_in_row, 1), 4)
    return KPI_LABEL_LINES * min(KPI_CHARS_DESKTOP[n], KPI_CHARS_PHONE)


def _numbers(rows: Sequence[Mapping[str, Any]], columns: Sequence[str]) -> list[float]:
    out: list[float] = []
    for r in rows:
        for c in columns:
            v = r.get(c)
            if isinstance(v, bool) or v is None:
                continue
            try:
                f = float(v)
            except (TypeError, ValueError):
                continue
            if math.isfinite(f):
                out.append(f)
    return out


def unit_problems(unit: str, rows: Sequence[Mapping[str, Any]], value_columns: Sequence[str]) -> list[Problem]:
    """Values that cannot be in the unit the brief gives: a share above 1.5, money that is all fractions."""
    values = _numbers(rows, value_columns)
    if not values:
        return []
    top = max(abs(v) for v in values)
    if unit == "share" and top > 1.5:
        return [
            Problem(
                "unit_values",
                "blocking",
                f"the values go up to {top:g}, a percentage, but the metric's unit is a share (0.123 is 12.3%): "
                "divide by 100 or return the ratio itself",
            )
        ]
    if unit == "money" and top <= 1 and any(v != 0 for v in values):
        return [
            Problem(
                "unit_values",
                "blocking",
                f"the values are all between -1 and 1 (largest {top:g}), a share or a rate, "
                "but the metric's unit is money",
            )
        ]
    if unit == "points" and top <= 0.2 and any(v != 0 for v in values):
        return [
            Problem(
                "unit_values",
                "advisory",
                f"the values are all below 0.2 (largest {top:g}): a rate in points is 2.5 for 2.5%, not 0.025",
            )
        ]
    if unit == "count" and any(abs(v - round(v)) > 1e-9 for v in values):
        return [Problem("unit_values", "advisory", "a count with fractional values")]
    return []


def _months(rows: Sequence[Mapping[str, Any]], column: str) -> set[str]:
    return {str(r.get(column)) for r in rows if re.match(r"^\d{4}-\d{2}$", str(r.get(column, "")))}


def shape_problems(metric: Metric, query: MetricQuery) -> list[Problem]:
    """The SQL engineer's own checks of a result against the brief: rows, grain, months, nulls, units."""
    d, rows = query.draft, query.rows
    if not rows:
        return [Problem("empty", "blocking", "the query returns no rows")]
    out: list[Problem] = []
    present = set(rows[0])
    missing = [c for c in d.columns if c not in present]
    if missing:
        out.append(Problem("grain", "blocking", f"the rows have no column {missing}; they have {sorted(present)}"))
    if metric.grain == "month":
        month_col = next((c for c in d.columns if _months(rows, c)), None)
        if month_col is None:
            out.append(Problem("grain", "blocking", "a monthly metric needs a month column ('2026-09')"))
        elif len(_months(rows, month_col)) < 2:
            out.append(Problem("grain", "blocking", "a monthly metric returns a single month"))
    if metric.grain == "category" and len(rows) < 2:
        out.append(Problem("grain", "blocking", "a metric by category returns one row"))
    for c in d.value_columns:
        nulls = sum(1 for r in rows if r.get(c) is None)
        if nulls:
            out.append(Problem("nulls", "blocking", f"{nulls} of {len(rows)} rows have no value in {c}"))
    for unit, columns in _by_unit(query, metric.unit, d.value_columns).items():
        out.extend(unit_problems(unit, rows, columns))
    return out


def _by_unit(query: MetricQuery | None, metric_unit: str, columns: Sequence[str]) -> dict[str, list[str]]:
    """Columns grouped by the unit the SQL engineer gave them (the metric's unless it said otherwise)."""
    out: dict[str, list[str]] = {}
    for c in columns:
        unit = query.unit_of(c, metric_unit) if query else metric_unit
        out.setdefault(unit, []).append(c)
    return out


def tile_value_columns(tile: Tile, query: MetricQuery | None) -> list[str]:
    e = tile.encoding
    if tile.chart == "kpi":
        return [e.value] if e.value else []
    if tile.chart == "table":
        return list(query.draft.value_columns) if query else []
    return list(e.y)


def series_count(tile: Tile, rows: Sequence[Mapping[str, Any]]) -> int:
    e = tile.encoding
    if e.series:
        return len({str(r.get(e.series)) for r in rows})
    return len(e.y)


def palette_colours(tile: Tile, series: int) -> int:
    """How many distinct colours the renderer has for this tile (dashboard-tile.tsx: "ours" or the ramp)."""
    ours = tile.chart != "month_area" and not tile.encoding.series and series <= OURS_COLOURS
    return OURS_COLOURS if ours else SERIES_COLOURS


MONTH = re.compile(r"^\d{4}-\d{2}$")


def fixed_month_defaults(
    query_key: str | None, parameters: Mapping[str, Any], saved: Mapping[str, SavedQuery]
) -> list[str]:
    """The month parameters a saved query would take from its file's default: a fixed month, not a moving window."""
    q = saved.get(query_key or "")
    if q is None:
        return []
    return [p.name for p in q.params if p.name not in parameters and p.default is not None and MONTH.match(p.default)]


# ---- the round-five guards (CAU-2203) ------------------------------------------------------------------------

MONTH_NAMES = (
    "January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December",
)  # fmt: skip
NUMBER_WORDS = {
    "a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
    "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15,
    "sixteen": 16, "eighteen": 18, "twenty": 20, "twenty-four": 24, "thirty-six": 36,
}  # fmt: skip
FRACTION_WORDS = {
    "half": 2, "halves": 2, "third": 3, "thirds": 3, "quarter": 4, "quarters": 4, "fifth": 5, "fifths": 5,
    "tenth": 10, "tenths": 10,
}  # fmt: skip
_COUNT = r"(\d+|a|an|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|fifteen|twenty)"
_RATIO_IN = re.compile(
    rf"\b{_COUNT}\s+(?:in|out of)\s+(\d+|{'|'.join(k for k in NUMBER_WORDS if k not in ('a', 'an'))})\b", re.I
)
# "a third of", "two thirds": a fraction of something; never "a third line" or "the last quarter"
_FRACTION = re.compile(
    r"\b(a|one|two|three|four|nine)[- ]"
    r"(?:(half|third|quarter|fifth|tenth)\s+of|(halves|thirds|quarters|fifths|tenths))\b",
    re.I,
)
_HALF_OF = re.compile(r"(?<!first )(?<!second )(?<!the )\bhalf (?:of|the|our|its|their|all)\b", re.I)
_TOTAL = re.compile(r"\b(total|totals|in all|altogether|cumulative|combined)\b", re.I)
_AVERAGE = re.compile(r"\b(average|averages|averaged|avg|mean|median|typical)\b", re.I)
_PER = re.compile(r"\b(average|averages|averaged|avg|mean|median|typical|per|a month|monthly|each month)\b", re.I)
_SHARE = re.compile(r"\b(share|shares|proportion|percentage|percent|fraction)\b|%", re.I)
# "most of", "most customers", the majority: a share claim; "the most money", "most recent", "half-year" are not
_PROPORTION = re.compile(
    r"\b(majority|minority)\b|\bmost of\b|(?<!the )\bmost (?!recent|recently|likely|often)[a-z]+s\b", re.I
)
_MONTH_COUNT = "|".join(k for k in NUMBER_WORDS if k not in ("a", "an"))
_LAST_N = re.compile(rf"\b(?:last|past|latest|previous|recent|trailing)\s+(\d+|{_MONTH_COUNT})\s+months?\b", re.I)
_N_MONTH = re.compile(rf"\b(\d+|{_MONTH_COUNT})[- ]month\b", re.I)
AS_OF_IN_SQL = re.compile(r"\{\s*as_of")
_AGGREGATE = re.compile(r"\b(avg|sum|count|median|percentile_cont|percentile_disc)\s*\(", re.I)
_SELECT_END = re.compile(r"(?i)(^|\W)(select|distinct)$")
_ALIAS = re.compile(r"\bas\s+\"?([A-Za-z_][A-Za-z0-9_]*)\"?", re.I)
_AVERAGE_NAME = re.compile(r"(^|_)(avg|average|mean|median)(_|$)", re.I)
_LIMIT = re.compile(r"\blimit\s+(\d+|:[A-Za-z_][A-Za-z0-9_]*)\s*$", re.I)
_YEAR_EARLIER = re.compile(r"year_earlier|prior_year|last_year|yoy", re.I)
ACQUIRED = "acquired:"
BOOK_KEYS = ("origin", "account_id", "customer_id", "loan_id")  # a table with one of these holds the customer book


def month_index(month: str) -> int:
    return int(month[:4]) * 12 + int(month[5:7]) - 1


def month_of(index: int) -> str:
    return f"{index // 12:04d}-{index % 12 + 1:02d}"


def month_words(month: str) -> str:
    """'2026-01' as a reader says it: January 2026."""
    return f"{MONTH_NAMES[int(month[5:7]) - 1]} {month[:4]}"


def tile_sql(tile: Tile, saved: Mapping[str, SavedQuery]) -> str:
    """The SQL a tile runs: its own, or its saved query's file."""
    if tile.sql:
        return tile.sql
    q = saved.get(tile.query_key or "")
    return q.sql if q else ""


def _blank_literals(sql: str) -> str:
    return re.sub(r"'(?:[^']|'')*'", "''", sql)


def column_aggregates(sql: str) -> dict[str, set[str]]:
    """
    Each output alias of the SQL (`... AS name`) and how it is computed: the aggregates in its expression
    (`avg`, `sum`, `count`, `median`, ...), `div` for a division, `over` for a window, and what the aliases its
    expression reads carry, so `AVG(x) AS a` in a CTE and `a AS net_flow` outside make `net_flow` an average.
    """
    text = _blank_literals(sql)
    out: dict[str, set[str]] = {}
    for m in _ALIAS.finditer(text):
        depth, i = 0, m.start() - 1
        while i >= 0:
            c = text[i]
            if c == ")":
                depth += 1
            elif c == "(":
                if depth == 0:
                    break
                depth -= 1
            elif depth == 0 and (c == "," or _SELECT_END.search(text[max(0, i - 9) : i + 1])):
                break
            i -= 1
        expr = text[i + 1 : m.start()]
        kinds = {a.lower() for a in _AGGREGATE.findall(expr)}
        if "/" in expr:
            kinds.add("div")
        if re.search(r"(?i)\bover\s*\(", expr):
            kinds.add("over")
        if re.search(r"(?i)\borigin\b", expr):
            kinds.add("origin")
        for word in re.findall(r"[A-Za-z_][A-Za-z0-9_]*", expr):
            kinds |= out.get(word, set())
        out.setdefault(m.group(1), set()).update(kinds)
    return out


def averaged(column: str, aggregates: Mapping[str, set[str]]) -> bool:
    kinds = aggregates.get(column, set())
    return bool(kinds & {"avg", "median", "percentile_cont", "percentile_disc"}) or bool(_AVERAGE_NAME.search(column))


def summed(column: str, aggregates: Mapping[str, set[str]]) -> bool:
    kinds = aggregates.get(column, set())
    return bool(kinds & {"sum", "count"}) and not averaged(column, aggregates) and "div" not in kinds


def _count(word: str) -> int | None:
    w = word.lower()
    if w.isdigit():
        return int(w)
    return NUMBER_WORDS.get(w)


# a bound before a ratio in words ("less than half of", "more than a third of", "about one in five"): the claim is an
# inequality, or a ratio within a stated tolerance, not the ratio itself (CAU-2203, after #38: "less than half" over
# 0.39 was refused as a claim of one half)
_BOUND = re.compile(
    r"(less than|fewer than|under|below|more than|over|above|at least|at most|nearly|almost|about|roughly|around)\s+$",
    re.I,
)
BOUND_OPS = {
    "less than": "<", "fewer than": "<", "under": "<", "below": "<",
    "more than": ">", "over": ">", "above": ">",
    "at least": ">=", "at most": "<=",
    "nearly": "~", "almost": "~", "about": "~", "roughly": "~", "around": "~",
}  # fmt: skip
APPROX_POINTS = 0.05  # "about", "roughly", "nearly", "almost": within 5 points of the share
BOUND_REACH = 0.25  # a bound speaks of a share near it: "less than half" is not held by a share of 0.02


def ratio_bounds(text: str) -> list[tuple[str, float, str]]:
    """The ratios a text states in words, each with its value and how it is claimed: "=" for the ratio itself,
    "<", ">", "<=", ">=" for a bound, "~" for an approximate one."""
    found: list[tuple[int, str, float]] = []
    for m in _RATIO_IN.finditer(text):
        a, b = _count(m.group(1)), _count(m.group(2))
        if a and b and b >= 2 and a < b:
            found.append((m.start(), m.group(0), a / b))
    for m in _FRACTION.finditer(text):
        a, b = _count(m.group(1)), FRACTION_WORDS[(m.group(2) or m.group(3)).lower()]
        if a and a < b:
            found.append((m.start(), m.group(0), a / b))
    for m in _HALF_OF.finditer(text):
        found.append((m.start(), m.group(0), 0.5))
    out: list[tuple[str, float, str]] = []
    for at, phrase, value in found:
        bound = _BOUND.search(text[:at])
        if bound:
            out.append((f"{bound.group(1)} {phrase}", value, BOUND_OPS[bound.group(1).lower()]))
        else:
            out.append((phrase, value, "="))
    return out


def ratio_claims(text: str) -> list[tuple[str, float]]:
    """The ratios a text states in words ("one in five", "a third of", "half of"), each with its value."""
    return [(phrase, value) for phrase, value, _ in ratio_bounds(text)]


def _fits(ratio: float, op: str, v: float) -> bool:
    if op == "=":
        return abs(v - ratio) <= max(0.02, 0.12 * ratio)
    if op == "~":
        return abs(v - ratio) <= APPROX_POINTS
    if op == "<":
        return ratio - BOUND_REACH <= v < ratio
    if op == "<=":
        return ratio - BOUND_REACH <= v <= ratio + 0.005
    if op == ">":
        return ratio < v <= ratio + BOUND_REACH
    return ratio - 0.005 <= v <= ratio + BOUND_REACH  # ">="


def ratio_held(ratio: float, rows: Sequence[Mapping[str, Any]], op: str = "=") -> bool:
    """
    A ratio in words the rows hold, read as a whole: in a result of one row (or the latest month of a series), a
    share, a percentage or the quotient of two of its figures; across categories, a category's part of a column's
    total, or a share column whose parts add up to the whole. A share that one category happens to carry for its
    own subject (an adoption rate beside a count) is not the whole's (round 6: "one in five candidates"). A bound
    (`op`) holds when such a share satisfies it, within `BOUND_REACH` of the ratio; an approximate claim within
    `APPROX_POINTS`.
    """

    def near(v: float) -> bool:
        return _fits(ratio, op, v)

    def within(r: Mapping[str, Any]) -> bool:
        values = _numbers([r], list(r.keys()))
        # a share as written (0.39) or as a percentage (39.0); never a share divided again (0.39 as 0.0039)
        if any(near(v if 0 <= v <= 1 else v / 100) for v in values if 0 <= v <= 100):
            return True
        positive = [v for v in values if v > 0]
        return any(near(a / b) for a in positive for b in positive if a < b)

    if not rows:
        return False
    months = sorted(_month_values(rows))
    if len(rows) == 1 or months:
        latest = [r for r in rows if not months or months[-1] in r.values()]
        return any(within(r) for r in latest)
    columns = [
        c for c in rows[0] if all(isinstance(r.get(c), int | float) and not isinstance(r.get(c), bool) for r in rows)
    ]
    for c in columns:
        values = [float(r[c]) for r in rows]
        total = sum(values)
        if total <= 0 or any(v < 0 for v in values):
            continue
        if any(near(v / total) for v in values):
            return True
        if (abs(total - 1) <= 0.02 or abs(total - 100) <= 2) and any(near(v if total < 2 else v / 100) for v in values):
            return True
    return False


def unsupported_ratios(text: str, rows: Sequence[Mapping[str, Any]]) -> list[str]:
    return [phrase for phrase, value, op in ratio_bounds(text) if not ratio_held(value, rows, op)]


def _parameters(tile: Tile, as_of: str) -> dict[str, Any]:
    """The tile's parameters with `{as_of}` resolved, when the data month is known."""
    return tile.resolved_parameters(as_of) if MONTH.match(as_of) else dict(tile.parameters)


def _month_values(rows: Sequence[Mapping[str, Any]]) -> set[str]:
    out: set[str] = set()
    for r in rows:
        for v in r.values():
            if isinstance(v, str) and MONTH.match(v):
                out.add(v)
    return out


def tile_months(tile: Tile, rows: Sequence[Mapping[str, Any]], as_of: str) -> tuple[str, str] | None:
    """The first and last month a tile reads: its rows' months, its month parameters, a year earlier when a
    column compares with one; None when nothing dates it."""
    months = _month_values(rows) | {
        str(v) for v in _parameters(tile, as_of).values() if isinstance(v, str) and MONTH.match(v)
    }
    if not months:
        return None
    first, last = min(months), max(months)
    if any(_YEAR_EARLIER.search(c) for c in (rows[0].keys() if rows else [])):
        first = month_of(month_index(first) - 12)
    return first, last


def acquired_problem(
    sql: str,
    rows: Sequence[Mapping[str, Any]],
    span: tuple[str, str] | None,
    arrivals: Mapping[str, str],
    book_tables: Collection[str],
    drawn: Sequence[str] = (),
    split_by: Sequence[str] = (),
) -> tuple[str, str] | None:
    """
    The acquired book (origin, arrival month) a result compares across without splitting it out, if any. A result
    is split when its rows hold the acquired origins, when `origin` filters the whole result, or when every drawn
    column is itself computed by origin (a CASE over origin): one column of all books beside a like-for-like one is
    not (round 6: an all-book share drawn against a legacy-and-new share a year earlier).
    """
    if not arrivals or span is None or not rows:
        return None
    text = _blank_literals(sql)
    if any(isinstance(v, str) and v.startswith(ACQUIRED) for r in rows for v in r.values()):
        return None  # the rows are split by origin
    if rows and "origin" in rows[0]:
        return None  # an origin column whose values hold no acquired book: the result leaves them out
    if re.search(r"(?i)\borigin\b", text):
        aggregates = column_aggregates(sql)
        if not any("origin" in kinds for kinds in aggregates.values()):
            return None  # origin only filters the whole result (WHERE, JOIN): every column is like for like
        if drawn and all("origin" in aggregates.get(c, set()) for c in drawn):
            return None  # every drawn column is computed by origin; a column beside them may still count all books
        if any("origin" in aggregates.get(c, set()) for c in split_by):
            return None  # the series or category the rows are split by is a label computed from origin
    if not any(re.search(rf"(?i)\b{re.escape(t)}\b", text) for t in book_tables):
        return None  # rates or other data no acquisition changes
    first, last = span
    crossed = sorted((m, o) for o, m in arrivals.items() if first < m <= last)
    if not crossed:
        return None
    month, origin = crossed[-1]
    return origin, month


def book_tables(columns: Mapping[str, Sequence[tuple[str, str]]]) -> list[str]:
    """The tables of the customer book: those with an origin or an account, customer or loan key."""
    return [t for t, cols in columns.items() if any(c in BOOK_KEYS for c, _ in cols)]


def _window_months(tile: Tile, rows: Sequence[Mapping[str, Any]], as_of: str) -> int | None:
    """How many months a tile's figure covers, when that can be read: a month chart's distinct months, or a
    KPI's month parameters (from and to, or from and the data month)."""
    if tile.chart in MONTH_CHARTS:
        months = {str(r.get(tile.encoding.x or "month")) for r in rows}
        return len(months) if all(MONTH.match(m) for m in months) else None
    if tile.chart != "kpi" or _month_values(rows):
        return None
    params = {k: str(v) for k, v in _parameters(tile, as_of).items() if isinstance(v, str) and MONTH.match(v)}
    if len(params) >= 2:
        return month_index(max(params.values())) - month_index(min(params.values())) + 1
    if len(params) == 1:
        name, value = next(iter(params.items()))
        if re.search(r"from|start|since", name) and MONTH.match(as_of):
            return month_index(as_of) - month_index(value) + 1
    return None


def _word(pattern: re.Pattern[str], text: str) -> str:
    m = pattern.search(text)
    return m.group(0).lower() if m else ""


def label_problems(
    tile: Tile, columns: Sequence[str], sql: str, rows: Sequence[Mapping[str, Any]], as_of: str
) -> list[str]:
    """Where a title names another aggregate, unit or window than the query computes."""
    if tile.chart == "table" or not columns:
        return []
    title = tile.title
    aggregates = column_aggregates(sql)
    out: list[str] = []
    if any(averaged(c, aggregates) for c in columns):
        if _TOTAL.search(title):
            out.append(f"“{title}” says {_word(_TOTAL, title)}, but its query averages the values")
        elif tile.chart == "kpi" and tile.format.unit in ("money", "count") and not _PER.search(title):
            out.append(
                f"“{title}” reads as a total, but the figure is an average: say “a month” or “average” in the label"
            )
    elif all(summed(c, aggregates) for c in columns) and _AVERAGE.search(title):
        out.append(f"“{title}” says {_word(_AVERAGE, title)}, but its query sums the values")
    if _SHARE.search(title) and tile.format.unit not in ("share", "points", "bps"):
        out.append(f"“{title}” claims a share, but the tile shows {tile.format.unit}")
    stated = [m.group(1) for m in _LAST_N.finditer(title)]
    if tile.chart == "kpi":
        stated += [m.group(1) for m in _N_MONTH.finditer(title)]
    window = _window_months(tile, rows, as_of)
    for word in stated:
        n = _count(word)
        if n and window and n != window:
            out.append(f"“{title}” names {n} months, but the tile reads {window}")
            break
    return out


def cut_result(
    tile: Tile,
    sql: str,
    rows: Sequence[Mapping[str, Any]],
    result: Mapping[str, Any],
    saved: Mapping[str, SavedQuery] | None = None,
) -> bool:
    """The rows are cut: more than the tile keeps, or as many as the SQL's own LIMIT (a figure or a :parameter,
    given or left to its default) lets through."""
    if result.get("truncated"):
        return True
    limit = _LIMIT.search(_blank_literals(sql).strip().rstrip(";"))
    if not limit:
        return False
    raw = limit.group(1)
    if raw.startswith(":"):
        name = raw[1:]
        given = (result.get("parameters") or {}).get(name, tile.parameters.get(name))
        if given is None:
            q = (saved or {}).get(tile.query_key or "")
            given = next((p.default for p in q.params if p.name == name), None) if q else None
        try:
            raw = str(int(float(str(given))))
        except (TypeError, ValueError):
            return False
    return len(rows) >= int(raw)


_COMPARES = re.compile(
    r"\b(than|against|compared|versus|vs|since|before|above|below|year earlier|a year ago|last year|year on year|"
    r"year-on-year|ceiling|floor|target|threshold|limit|goal)\b",
    re.I,
)
_TARGET = re.compile(r"\b(ceiling|floor|target|threshold|limit|goal)\b", re.I)
_YEARLY = re.compile(r"\b(year earlier|a year ago|last year|year on year|year-on-year)\b", re.I)
_BASELINE_NAME = re.compile(
    r"before|earlier|prior|baseline|previous|last_year|_ly$|pre_|ceiling|floor|target|threshold|limit", re.I
)


def kpi_comparison_problem(tile: Tile, rows: Sequence[Mapping[str, Any]]) -> tuple[str, str] | None:
    """
    A KPI whose label names a comparison ("against last year", "since the cut") must show it: the renderer compares
    with the column its encoding declares in `y`, a `<value>_year_earlier` column, or the month before (and a year
    earlier only with a row twelve months back). Returns the owner and the text, or None.
    """
    if tile.chart != "kpi" or not rows or not tile.encoding.value:
        return None
    named = _COMPARES.search(tile.title)
    if not named:
        return None
    value = tile.encoding.value
    # by month only: rows that share a month must not fall through to comparing the rows themselves
    by_month = sorted(
        (
            (str(r.get("month")), r)
            for r in rows
            if isinstance(r.get("month"), str) and MONTH.match(str(r.get("month")))
        ),
        key=lambda pair: pair[0],
    )
    last = by_month[-1][1] if by_month else rows[-1]
    declared = next((c for c in tile.encoding.y if c != value), None)
    has_declared = declared is not None and last.get(declared) is not None
    has_year = last.get(f"{value}_year_earlier") is not None
    months = [m for m, _ in by_month]
    year_row = bool(months) and month_of(month_index(months[-1]) - 12) in months
    shown = has_declared or has_year or len(set(months)) >= 2
    if _YEARLY.search(tile.title):
        shown = has_declared or has_year or year_row
    if _TARGET.search(tile.title):
        shown = has_declared  # a ceiling, floor or target is shown only as the column the KPI declares
    if shown:
        return None
    numeric = [c for c in last if c not in (value, "month") and isinstance(last.get(c), int | float)]
    # a time baseline by its name first; for a comparison between groups ("above our own rate") any other figure in
    # the row is the comparison (own_dq_share beside acquired_dq_share), which the designer then declares
    candidates = [c for c in numeric if _BASELINE_NAME.search(c)]
    if not candidates and not _YEARLY.search(tile.title):
        candidates = numeric
    if candidates:
        return (
            "designer",
            f"The KPI “{tile.title}” says “{named.group(0)}”, but shows no comparison: name the baseline column "
            f"{candidates[0]} in its encoding's y, or drop the comparison from the label.",
        )
    return (
        "sql_engineer",
        f"The KPI “{tile.title}” says “{named.group(0)}”, but its rows hold nothing to compare with: return the "
        f"figure it is compared with in the same row beside {value}: the other group's (such as own_book_{value}) "
        f"or an earlier period's (such as {value}_year_earlier).",
    )


def claims_share(title: str) -> bool:
    return bool(_SHARE.search(title) or _PROPORTION.search(title) or ratio_claims(title))


def layout_problems(
    spec: DashboardSpec, rows_of: Mapping[str, Sequence[Mapping[str, Any]]], limit_reasons: Mapping[str, str]
) -> list[str]:
    """
    Every layout limit a design breaks, all at once, so the designer fixes them in one go before the review
    (Victor, 2026-10-20: layout is a cheap, deterministic fix that must not cost a review round): titles and KPI
    labels against their row, categories per chart, series against the palette's colours.
    """
    out: list[str] = []
    row_of = {tid: len(row.tiles) for row in spec.layout for tid in row.tiles}
    for tile in spec.tiles:
        in_row = row_of.get(tile.tile_id, 1)
        limit = max_kpi_label_chars(in_row) if tile.chart == "kpi" else max_title_chars(in_row)
        if len(tile.title) > limit:
            out.append(
                f"{tile.tile_id}: the title has {len(tile.title)} characters; a tile in a row of {in_row} holds {limit}"
            )
        rows = rows_of.get(tile.tile_id) or []
        reason = limit_reasons.get(tile.tile_id)
        if tile.chart == "category_bars" and len(rows) > MAX_CATEGORIES and not reason:
            out.append(f"{tile.tile_id}: {len(rows)} categories; at most {MAX_CATEGORIES}, or a table")
        if tile.chart in MONTH_CHARTS and rows:
            n = series_count(tile, rows)
            colours = palette_colours(tile, n)
            if n > colours:
                out.append(
                    f"{tile.tile_id}: {n} series for {colours} palette colours; group the small ones or split the chart"
                )
    return out


def code_findings(
    spec: DashboardSpec,
    brief: Brief,
    tile_metrics: Mapping[str, str],
    queries: Mapping[str, MetricQuery],
    results: Mapping[str, dict[str, Any]],
    facts: Facts,
    limit_reasons: Mapping[str, str],
    saved: Mapping[str, SavedQuery] | None = None,
    as_of: str = "",
    arrivals: Mapping[str, str] | None = None,
    book: Collection[str] = (),
) -> list[ReviewFinding]:
    """
    Every code check on the whole job; `results` are the tiles' runs (`run_tile`), keyed by tile id; `arrivals`
    the month each acquired book arrived and `book` the tables of the customer book, for `acquired_book`.
    """
    out: list[ReviewFinding] = []
    saved = saved or {}
    metrics = {m.key: m for m in brief.metrics}
    row_of = {tid: len(row.tiles) for row in spec.layout for tid in row.tiles}

    def add(
        check: str, owner: str, severity: str, text: str, tile: str | None = None, metric: str | None = None
    ) -> None:
        key = f"{check}:{tile or metric or '*'}"
        out.append(
            ReviewFinding(
                key=key,
                owner=owner,  # type: ignore[arg-type]
                severity=severity,  # type: ignore[arg-type]
                text=text,
                tile_id=tile,
                metric=metric,
            )
        )

    shown = set(tile_metrics.values())
    for m in brief.metrics:
        if m.key not in shown:
            add("metric_missing", "designer", "blocking", f"No tile shows the metric “{m.name}”.", metric=m.key)
    if len(spec.tiles) > MAX_TILES:
        add("too_many_tiles", "designer", "advisory", f"{len(spec.tiles)} tiles; keep to {MAX_TILES} or fewer.")

    inventions = facts.invented(spec.title)
    if inventions:
        add("number_guard", "designer", "blocking", f"The dashboard title has figures not in the data: {inventions}.")
    every_row = [r for res in results.values() if res.get("ok") for r in res.get("rows") or []]
    ratios = unsupported_ratios(spec.title, every_row)
    if ratios:
        add(
            "ratio_words",
            "designer",
            "blocking",
            f"The dashboard title states {ratios[0]!r}, a ratio no tile's rows hold: say what the rows show.",
        )

    for tile in spec.tiles:
        tid = tile.tile_id
        metric = metrics.get(tile_metrics.get(tid, ""))
        query = queries.get(metric.key) if metric else None
        if metric is None:
            add("unknown_metric", "designer", "blocking", f"Tile “{tile.title}” shows no metric of the brief.", tid)
            continue
        defaulted = fixed_month_defaults(tile.query_key, tile.parameters, saved)
        if defaulted:
            add(
                "default_window",
                "sql_engineer",
                "blocking",
                f"The query of “{metric.name}” leaves {defaulted} to the saved query's fixed default month: give "
                "them, as '{as_of-N}' for a window that moves or as the month the brief names.",
                metric=metric.key,
            )
        if tile.sql is not None:
            try:
                guard_sql(tile.sql, tile.max_rows)
            except SqlGuardError as err:
                add("sql_guard", "sql_engineer", "blocking", f"The query of “{metric.name}”: {err}.", metric=metric.key)
            if AS_OF_IN_SQL.search(tile.sql):
                add(
                    "as_of_literal",
                    "sql_engineer",
                    "blocking",
                    f"The SQL of “{metric.name}” writes {{as_of}} inside its text, where it is never replaced: use "
                    "a :parameter and give it '{as_of}' or '{as_of-N}' as its value.",
                    metric=metric.key,
                )
        found = facts.invented(tile.title)
        if found:
            add("number_guard", "designer", "blocking", f"“{tile.title}” has figures not in the data: {found}.", tid)
        # the title against the space its tile gives at desktop and phone width
        in_row = row_of.get(tid, 1)
        if tile.chart == "kpi":
            limit = max_kpi_label_chars(in_row)
            if len(tile.title) > limit:
                add(
                    "kpi_label_length",
                    "designer",
                    "blocking",
                    f"The KPI label “{tile.title}” has {len(tile.title)} characters; a row of {in_row} gives {limit}.",
                    tid,
                )
        else:
            limit = max_title_chars(in_row)
            if len(tile.title) > limit:
                add(
                    "title_length",
                    "designer",
                    "blocking",
                    f"The title “{tile.title}” has {len(tile.title)} characters; a tile in a row of {in_row} "
                    f"holds {limit} in {TITLE_LINES} lines on a phone and on the desktop.",
                    tid,
                )
        # the tile's unit is the unit of the columns it shows, as the SQL engineer gave them; one unit per chart
        units = _by_unit(query, metric.unit, tile_value_columns(tile, query))
        if tile.chart != "table" and len(units) > 1:
            add(
                "tile_unit",
                "designer",
                "blocking",
                f"“{tile.title}” draws columns in {sorted(units)} on one chart; one unit per chart, so split it.",
                tid,
            )
        elif tile.chart != "table" and units and tile.format.unit not in units:
            add(
                "tile_unit",
                "designer",
                "blocking",
                f"“{tile.title}” is formatted as {tile.format.unit}, "
                f"but the columns it shows are in {next(iter(units))}.",
                tid,
            )
        result = results.get(tid)
        if result is None:
            continue
        if not result.get("ok"):
            add(
                "run_failed",
                "sql_engineer",
                "blocking",
                f"The query of “{metric.name}” fails: {result.get('error_class')}.",
                metric=metric.key,
            )
            continue
        rows: list[dict[str, Any]] = result.get("rows") or []
        if not rows:
            add(
                "empty", "sql_engineer", "blocking", f"The query of “{metric.name}” returns no rows.", metric=metric.key
            )
            continue
        present = set(rows[0])
        e = tile.encoding
        wanted = [*e.y, *e.columns, *(c for c in (e.x, e.series, e.value) if c)]
        if tile.chart in MONTH_CHARTS and not e.x:
            wanted.append("month")
        missing = sorted(set(wanted) - present)
        if missing:
            add(
                "encoding",
                "designer",
                "blocking",
                f"“{tile.title}” names columns {missing} its rows lack; they have {sorted(present)}.",
                tid,
            )
            continue
        for unit, columns in units.items():
            for p in unit_problems(unit, rows, columns):
                add(p.check, "sql_engineer", p.severity, f"The query of “{metric.name}”: {p.text}.", metric=metric.key)
        sql = tile_sql(tile, saved)
        if tile.chart != "table":
            drawn = [*tile.encoding.y, *([tile.encoding.value] if tile.encoding.value else [])]
            split_by = [c for c in (tile.encoding.series, tile.encoding.x) if c]
            crossed = acquired_problem(sql, rows, tile_months(tile, rows, as_of), arrivals or {}, book, drawn, split_by)
            if crossed:
                origin, month = crossed
                add(
                    "acquired_book",
                    "sql_engineer",
                    "blocking",
                    f"The query of “{metric.name}” compares months across {month_words(month)}, when the acquired "
                    f"book {origin.removeprefix(ACQUIRED)} arrived, with that book counted in: return it split by "
                    "origin, or without the acquired books, so the comparison is like for like.",
                    metric=metric.key,
                )
        for problem in label_problems(tile, tile_value_columns(tile, query), sql, rows, as_of):
            add(
                "aggregation_label",
                "designer",
                "blocking",
                f"{problem}: make the title say what the query computes.",
                tid,
            )
        if claims_share(tile.title) and cut_result(tile, sql, rows, result, saved):
            add(
                "cut_claim",
                "designer",
                "blocking",
                f"“{tile.title}” claims a share of rows the tile cuts at {len(rows)}: the share of the cut rows is "
                "not the share of all; drop the claim, or show the share from a query of all the rows.",
                tid,
            )
        compared = kpi_comparison_problem(tile, rows)
        if compared:
            owner, text = compared
            add("kpi_comparison", owner, "blocking", text, tid if owner == "designer" else None, metric=metric.key)
        ratios = unsupported_ratios(tile.title, rows)
        if ratios:
            add(
                "ratio_words",
                "designer",
                "blocking",
                f"“{tile.title}” states {ratios[0]!r}, a ratio its rows do not hold: state what the rows show.",
                tid,
            )
        month_values = [str(r.get(e.x or "month")) for r in rows]
        if tile.chart == "kpi" and len(rows) > 1:
            months = [str(r.get("month")) for r in rows if r.get("month") is not None]
            # a KPI is the last row compared with the row before: one row, or one row per month
            if len(months) != len(rows) or len(set(months)) != len(months):
                add(
                    "kpi_rows",
                    "sql_engineer",
                    "blocking",
                    f"The KPI “{tile.title}” reads {len(rows)} rows that are not one per month: return one row "
                    "(sum or filter to what the KPI shows), or exactly one row per month.",
                    metric=metric.key,
                )
        if tile.chart in MONTH_CHARTS and not e.series and len(set(month_values)) != len(month_values):
            add(
                "month_grain",
                "sql_engineer",
                "blocking",
                f"“{tile.title}” draws one line through rows that repeat months (segments or origins side by "
                "side): sum them per month, or give the designer a series column to split them by.",
                metric=metric.key,
            )
        if result.get("truncated") and tile.chart != "table":
            add(
                "truncated",
                "sql_engineer",
                "blocking",
                f"The query of “{tile.title}” returns more rows than the tile keeps ({len(rows)}), so its latest "
                "rows are cut: aggregate or narrow it.",
                metric=metric.key,
            )
        if tile.chart in MONTH_CHARTS and not e.series:
            for column in e.y:
                empty = sum(1 for r in rows if r.get(column) is None)
                if empty * 2 > len(rows):
                    add(
                        "sparse_series",
                        "sql_engineer",
                        "blocking",
                        f"“{tile.title}” draws {column}, which has no value in {empty} of {len(rows)} months: "
                        "return it where the data holds it, or leave it out of the chart.",
                        metric=metric.key,
                    )
        reason = limit_reasons.get(tid)
        if tile.chart in MONTH_CHARTS:
            charted = {str(r.get(e.x or "month")) for r in rows}
            if len(charted) < 2 and not reason:
                add("one_point", "designer", "blocking", f"“{tile.title}” has one month: show it as a KPI.", tid)
            n = series_count(tile, rows)
            colours = palette_colours(tile, n)
            if n > colours:
                add(
                    "series_colours",
                    "designer",
                    "blocking",
                    f"“{tile.title}” draws {n} series, but the bank's palette has {colours} colours for it, so two "
                    "series would share a colour: group the smaller ones or split the chart.",
                    tid,
                )
        if tile.chart == "category_bars":
            if len(rows) > MAX_CATEGORIES and not reason:
                add(
                    "categories",
                    "designer",
                    "blocking",
                    f"“{tile.title}” has {len(rows)} categories; at most {MAX_CATEGORIES}, or a table.",
                    tid,
                )
            if len(rows) < 2 and not reason:
                add("one_point", "designer", "blocking", f"“{tile.title}” has one category: show it as a KPI.", tid)
            long = sorted({str(r.get(e.x or "")) for r in rows if len(str(r.get(e.x or ""))) > CATEGORY_LABEL_CHARS})
            if long:
                add(
                    "category_labels",
                    "designer",
                    "advisory",
                    f"“{tile.title}” has labels longer than {CATEGORY_LABEL_CHARS} characters, which the chart cuts "
                    f"(such as “{long[0]}”).",
                    tid,
                )
    return out


def run_all(
    spec: DashboardSpec,
    run: Callable[[Tile], dict[str, Any]],
    before_each: Callable[[], None] = lambda: None,
) -> dict[str, dict[str, Any]]:
    """Every tile run once, as the refresh will run it; `before_each` may stop the build between two tiles."""
    out: dict[str, dict[str, Any]] = {}
    for t in spec.tiles:
        before_each()
        out[t.tile_id] = run(t)
    return out
