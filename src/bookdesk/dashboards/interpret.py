"""
The dashboard report interpretation agent (CAU-2164; the call with Arie on 2026-10-19), started simple
(Victor, 2026-10-19 evening): it reads the dashboard as it is at the run, the figures each tile shows and
the context the building agent wrote for it (how the figure is computed, how to read it), and writes one
or two sentences per tile and one paragraph on what to look at first. It compares with no earlier run.

A status is never the model's: a tile has one only when its context carries thresholds the user set, or
when it is an OKR tile, whose key result is judged by `bookdesk.okr.evaluate_key_result` with the rule
of the bank's `okr.yaml`; every other tile is stated, not coloured. The figures are written by the OKR
page's formatter (`bookdesk.okr.present.format_unit`), and they are the only numbers the model may use:
the number guard (`bookdesk.model.guards.invented_numbers`) rejects a reply holding any other, as it
rejects one that runs long or leaves a tile out. Then the mail carries the figures only, and says why
(fallback by design, as the narrator's: `memory-bank/SYSTEM-PATTERNS.md` § Standards, Exceptions).
"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

import mlflow
from pydantic import BaseModel

from bookdesk.dashboards.spec import DashboardSpec, Thresholds, Tile
from bookdesk.model import ModelRequest, ModelService
from bookdesk.model.guards import invented_numbers
from bookdesk.okr.evaluate import evaluate_key_result
from bookdesk.okr.present import STATUS_TEXT, format_unit, month_label, rule_sentence
from bookdesk.okr.report import figure_line
from bookdesk.okr.schema import OkrConfig, OkrKeyResult
from bookdesk.profiles import PROFILES, BankProfile, ProfileKey
from bookdesk.tracing import tag_trace

log = logging.getLogger(__name__)

# the `agent` tag of the interpretation's trace (bookdesk/tracing.py)
INTERPRETER = "dashboard_interpreter"
# the guard's caps sit above the prompt's (50 and 80 words), so a reply a few words long is not refused for it
READING_WORDS = 60
FIRST_WORDS = 100
SHOWN_ROWS = 5  # rows of a category or table tile the figures name
SHOWN_SERIES = 6
SHOWN_MONTHS = 3  # the last months of a month chart the figures name, beside its first
SHOWN_EXTREMES = 3  # the largest months of a bar or area chart the figures name
SHOWN_CHANGES = 8  # a line with more changes than this is named like bars
_MONTH = re.compile(r"^\d{4}-(0[1-9]|1[0-2])")

RunQuery = Callable[[str, dict[str, Any]], Sequence[Mapping[str, Any]]]


@dataclass(frozen=True)
class TileFigures:
    """One tile as the mail and the model see it: its figures in words, its status and why, or its failure."""

    tile_id: str
    title: str
    ok: bool
    figures: str
    context: str
    status: str | None = None  # on_track, behind, breached (or at_baseline, unknown for an OKR tile); None: no colour
    status_basis: str = ""
    error_class: str | None = None


@dataclass(frozen=True)
class Interpretation:
    """The model's words per tile and its first paragraph, or the rules' when the model is off or refused."""

    readings: dict[str, str]
    first: str
    authored_by: str  # the model's name, or "rules"
    model: str | None = None
    input_tokens: int = 0
    output_tokens: int = 0
    rejection: str = ""  # why the mail carries the figures only, in words for the reader
    problems: list[str] = field(default_factory=list)  # the guard's detail, for the log

    def as_text(self, tiles: Sequence[TileFigures]) -> str:
        """What `dashboard_runs.interpretation` keeps and the dashboard page shows: the paragraph, then each tile."""
        lines = [f"What to look at first: {self.first}", ""]
        for t in tiles:
            status = f" ({STATUS_TEXT.get(t.status, t.status)})" if t.status else ""
            if not t.ok:
                lines.append(f"{t.title}: not refreshed ({t.error_class}).")
            else:
                lines.append(f"{t.title}{status}: {self.readings.get(t.tile_id) or t.figures}")
        return "\n".join(lines)


class TileReading(BaseModel):
    tile_id: str
    reading: str


class DashboardReading(BaseModel):
    tiles: list[TileReading]
    first: str


def _number(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def format_value(bank: BankProfile, unit: str, value: Any, digits: int | None = None) -> str:
    """A cell as the page writes it: text as it is, a month as 'Sep 2026', a figure in its unit."""
    if value is None:
        return "n/a"
    if unit == "text":
        return str(value)
    if unit == "month":
        text = str(value)
        return month_label(text[:7]) if _MONTH.match(text) else text
    number = _number(value)
    return str(value) if number is None else format_unit(bank, unit, number, digits)


def _label(column: str) -> str:
    return column.replace("_", " ")


def _month_of(row: Mapping[str, Any], column: str) -> str:
    text = str(row.get(column) or "")
    return month_label(text[:7]) if _MONTH.match(text) else text


def headline_value(tile: Tile, rows: Sequence[Mapping[str, Any]]) -> float | None:
    """The one figure a status can judge: a KPI's value, or the last month of a month chart with one plain series."""
    if not rows:
        return None
    e = tile.encoding
    if tile.chart == "kpi" and e.value:
        return _number(rows[-1].get(e.value))
    if tile.chart in ("month_line", "month_bars", "month_area") and len(e.y) == 1 and not e.series:
        return _number(rows[-1].get(e.y[0]))
    return None


def _months_shown(rows: Sequence[Mapping[str, Any]], column: str, chart: str) -> list[Mapping[str, Any]]:
    """The months a reader of a month chart looks at, in order. Bars and areas: the window's first month, the
    `SHOWN_EXTREMES` largest by size (so a run of extreme months is named whole), the lowest, the highest and the
    last three. A line: every month where it changes (a rate's steps), with the first and the last three; a line
    that changes more often than `SHOWN_CHANGES` falls back to the bars' rule."""
    numbers = [(i, n) for i, n in ((i, _number(r.get(column))) for i, r in enumerate(rows)) if n is not None]
    picked = {0, *range(max(0, len(rows) - SHOWN_MONTHS), len(rows))}
    if chart == "month_line":
        changes = {i for (i, n), (_, before) in zip(numbers[1:], numbers, strict=False) if n != before}
        if len(changes) <= SHOWN_CHANGES:
            return [rows[i] for i in sorted(picked | changes)]
    picked |= {i for i, _ in sorted(numbers, key=lambda p: abs(p[1]), reverse=True)[:SHOWN_EXTREMES]}
    if numbers:  # and the lowest and highest, so a collapse in a positive series is named too
        picked |= {min(numbers, key=lambda p: p[1])[0], max(numbers, key=lambda p: p[1])[0]}
    return [rows[i] for i in sorted(picked)]


def _averages(rows: Sequence[Mapping[str, Any]], column: str) -> tuple[float, float, int] | None:
    """The mean of the last three months and of the window's months before them, from this run's rows only."""
    values = [n for n in (_number(r.get(column)) for r in rows) if n is not None]
    if len(values) <= SHOWN_MONTHS:
        return None
    last, before = values[-SHOWN_MONTHS:], values[:-SHOWN_MONTHS]
    return sum(last) / len(last), sum(before) / len(before), len(before)


def tile_figures_text(bank: BankProfile, tile: Tile, rows: Sequence[Mapping[str, Any]], row_count: int) -> str:
    """The tile's figures in words: what the mail shows and the only numbers the model may write."""
    if not rows:
        return "no rows"
    e, f = tile.encoding, tile.format

    def v(value: Any, column: str | None = None) -> str:
        return format_value(bank, f.column_units.get(column or "", f.unit), value, f.digits)

    if tile.chart == "kpi" and e.value:
        last = rows[-1]
        when = f" ({_month_of(last, 'month')})" if "month" in last else ""
        return f"{v(last.get(e.value), e.value)}{when}"
    if tile.chart in ("month_line", "month_bars", "month_area"):
        x = e.x or "month"
        last = rows[-1]
        if e.series and e.y:
            y = e.y[0]
            month = last.get(x)
            latest = [r for r in rows if r.get(x) == month][:SHOWN_SERIES]
            parts = "; ".join(f"{r.get(e.series)} {v(r.get(y), y)}" for r in latest)
            return f"{_label(y)} in {_month_of(last, x)}: {parts}"
        series_text: list[str] = []
        for y in e.y:
            shown = ", ".join(f"{v(r.get(y), y)} in {_month_of(r, x)}" for r in _months_shown(rows, y, tile.chart))
            means = _averages(rows, y) if tile.chart != "month_line" else None
            if means is not None:
                recent, earlier, n = means
                shown += (
                    f"; average {v(recent, y)} a month over the last three months, "
                    f"{v(earlier, y)} a month over the {n} months before them"
                )
            series_text.append(f"{_label(y)} {shown}")
        return "; ".join(series_text)
    if tile.chart == "category_bars" and e.x and e.y:
        y = e.y[0]
        shown = "; ".join(f"{r.get(e.x)} {v(r.get(y), y)}" for r in rows[:SHOWN_ROWS])
        more = f" (the first {len(rows[:SHOWN_ROWS])} of {row_count})" if row_count > SHOWN_ROWS else ""
        return f"{_label(y)}: {shown}{more}"
    columns = e.columns or list(rows[0].keys())
    lines = ["; ".join(f"{_label(c)} {v(r.get(c), c)}" for c in columns) for r in rows[:SHOWN_ROWS]]
    more = f" (the first {len(lines)} of {row_count} rows)" if row_count > SHOWN_ROWS else ""
    return " | ".join(lines) + more


def judge_thresholds(value: float, t: Thresholds, direction: str | None) -> str | None:
    """The OKR configuration's threshold rule on a user's thresholds: breached first, then on track, else behind."""
    if direction == "higher":
        return "breached" if value <= t.breached_at else "on_track" if value >= t.on_track_at else "behind"
    if direction == "lower":
        return "breached" if value >= t.breached_at else "on_track" if value <= t.on_track_at else "behind"
    return None  # no direction, no verdict


def _key_result(config: OkrConfig | None, domain: str, key: str) -> OkrKeyResult | None:
    for d in config.domains if config else []:
        if d.domain == domain:
            return next((kr for kr in d.key_results if kr.key == key), None)
    return None


def _tile_context(tile: Tile) -> str:
    c = tile.context
    parts = [
        f"computed: {c.computed}" if c.computed else "",
        f"window: {c.window}" if c.window else "",
        f"unit: {c.unit}" if c.unit else "",
        f"{'higher' if c.direction == 'higher' else 'lower'} is better" if c.direction in ("higher", "lower") else "",
        f"how to read: {c.how_to_read}" if c.how_to_read else "",
    ]
    parts += [f"caveat: {x}" for x in c.caveats]
    parts += [f"target ({t.label}): {t.value}" for t in c.targets]
    return "; ".join(p.rstrip(".") for p in parts if p)


def tile_figures(
    profile: ProfileKey,
    spec: DashboardSpec,
    results: Sequence[Mapping[str, Any]],
    as_of: str,
    okr: OkrConfig | None,
    run_query: RunQuery,
) -> list[TileFigures]:
    """Every tile of the run in the specification's order: its figures, and its status where a rule gives one."""
    bank = PROFILES[profile]
    by_id = {str(r.get("tile_id")): r for r in results}
    out: list[TileFigures] = []
    for tile in spec.tiles:
        result = by_id.get(tile.tile_id)
        context = _tile_context(tile)
        if result is None or not result.get("ok"):
            error_class = str(result.get("error_class")) if result else "NotRun"
            out.append(TileFigures(tile.tile_id, tile.title, False, "", context, error_class=error_class))
            continue
        rows: list[Mapping[str, Any]] = list(result.get("rows") or [])
        figures = tile_figures_text(bank, tile, rows, int(result.get("row_count") or len(rows)))
        status: str | None = None
        basis = ""
        ref = tile.context.okr
        if ref is not None:
            kr = _key_result(okr, ref.domain, ref.key_result)
            if kr is not None:
                judged = evaluate_key_result(kr, as_of, run_query)
                status = str(judged["status"])
                basis = f"key result {str(kr.key).upper()} of the bank's OKRs: {rule_sentence(bank, judged)}"
                figures = f"{figures}; the key result: {figure_line(bank, judged)}"
                context = f"how it is measured: {judged['how_measured']}; how to read: {judged['how_to_read']}"
        elif tile.context.thresholds is not None:
            value = headline_value(tile, rows)
            t = tile.context.thresholds
            status = None if value is None else judge_thresholds(value, t, tile.context.direction)
            if status is not None:
                f = tile.format
                basis = (
                    f"the thresholds you set: on track at {format_value(bank, f.unit, t.on_track_at, f.digits)}, "
                    f"breached at {format_value(bank, f.unit, t.breached_at, f.digits)}"
                )
        out.append(TileFigures(tile.tile_id, tile.title, True, figures, context, status, basis))
    return out


def figures_block(spec: DashboardSpec, as_of: str, tiles: Sequence[TileFigures]) -> str:
    """FIGURES: the only numbers the model may write (titles included, since the mail shows them)."""
    lines = [f"Dashboard: {spec.title}; data as of {month_label(as_of)}"]
    for t in tiles:
        if not t.ok:
            lines.append(f"[{t.tile_id}] {t.title}: not refreshed ({t.error_class})")
            continue
        status = f"; STATUS {STATUS_TEXT.get(t.status, t.status)} by {t.status_basis}" if t.status else "; no status"
        lines.append(f"[{t.tile_id}] {t.title}: {t.figures}{status}")
    return "\n".join(lines)


def context_block(spec: DashboardSpec, tiles: Sequence[TileFigures]) -> str:
    """CONTEXT: what the dashboard is for and how each figure is computed and read; its numbers are background."""
    c = spec.context
    lines = [f"Question: {spec.question}", f"Purpose: {c.purpose}", f"How to read the dashboard: {c.how_to_read}"]
    lines += [f"Caveat: {x}" for x in c.caveats]
    lines += [f"[{t.tile_id}] {t.context}" for t in tiles if t.context]
    return "\n".join(lines)


def rules_first(tiles: Sequence[TileFigures], as_of: str) -> str:
    """The paragraph when the model is off or refused: what was refreshed and which tiles a status flags."""
    ok = [t for t in tiles if t.ok]
    sentences = [f"{len(ok)} of {len(tiles)} tiles refreshed with data as of {month_label(as_of)}."]
    for status, word in (("breached", "Breached"), ("behind", "Behind")):
        titles = [t.title for t in tiles if t.status == status]
        if titles:
            sentences.append(f"{word}: {'; '.join(titles)}.")
    failed = [t.title for t in tiles if not t.ok]
    if failed:
        sentences.append(f"Not refreshed: {'; '.join(failed)}.")
    return " ".join(sentences)


def reading_problems(reply: DashboardReading, tiles: Sequence[TileFigures], figures: str) -> list[str]:
    """Why a reply may not go out: a tile left out or unknown, empty or long text, a number not in FIGURES."""
    problems: list[str] = []
    wanted = {t.tile_id for t in tiles}
    given = [r.tile_id for r in reply.tiles]
    if sorted(given) != sorted(wanted):
        problems.append("tiles " + ", ".join(sorted(set(given) ^ wanted) or ["repeated"]))
    texts = [r.reading for r in reply.tiles] + [reply.first]
    if any(not t.strip() for t in texts):
        problems.append("empty")
    long = [r.tile_id for r in reply.tiles if len(r.reading.split()) > READING_WORDS]
    if long or len(reply.first.split()) > FIRST_WORDS:
        problems.append("over the word limit")
    invented = invented_numbers(" ".join(texts), figures)
    if invented:
        problems.append("invented " + ", ".join(invented))
    return problems


def _rejection_words(problems: Sequence[str]) -> str:
    words = []
    for p in problems:
        if p.startswith("invented"):
            words.append("used a number not in the figures")
        elif p == "over the word limit":
            words.append("ran over its word limit")
        elif p == "empty":
            words.append("left a reading empty")
        else:
            words.append("did not read every tile")
    return "the model's text " + " and ".join(words)


def _system(bank: BankProfile, spec: DashboardSpec) -> str:
    return f"""You interpret the dashboard "{spec.title}" of {bank.bank_name} ({bank.country}, {bank.currency}) for the person who scheduled it. The mail shows each tile's figures beside your words, so do not list every figure again; say what they mean in the dashboard's own terms, using CONTEXT for how each is computed and how to read it.

The first sentence of the paragraph on what to look at first answers the dashboard's question ("Question" in CONTEXT) in the form it asks, from FIGURES alone: yes or no for a yes-or-no question; the figure, the names or the places for a how much, which, where or how question; and "the figures cannot say" only when FIGURES hold no answer. Never call a figure heavy, large, sharp, small, a spike or a surge unless you name the figure in FIGURES you compare it with.

For each tile in FIGURES write one or two sentences, at most 50 words. Where a tile has a STATUS, state that status and why from its basis. A tile marked "no status" gets no verdict at all: no colour, no "good", "bad", "on track" or "worrying"; state what the figure is and how to read it, and do not mention that it has no status. There is no earlier run to compare with; never say a figure rose, fell or held. A tile that was not refreshed gets one sentence saying so. Then write one paragraph, at most 80 words, on what to look at first and why.

Use only numbers that appear in FIGURES, written exactly as they appear there; do not add, round, convert or compute any number, percentage, count or date. Numbers in CONTEXT are background: refer to them in words. Plain language, no headings, no bullet points. Reply with JSON: {{"tiles": [{{"tile_id": "...", "reading": "..."}}], "first": "..."}}, one entry per tile id in FIGURES."""


@mlflow.trace(name="interpret_dashboard", span_type="LLM")
def interpret(
    model: ModelService,
    profile: ProfileKey,
    spec: DashboardSpec,
    as_of: str,
    tiles: Sequence[TileFigures],
    off_reason: str = "no model configured",
) -> Interpretation:
    """The model's reading under the number guard, or the figures only with the reason, never an exception."""
    tag_trace(profile, INTERPRETER, None)  # a job's run: no signed-in user
    first = rules_first(tiles, as_of)
    if model.provider == "none":
        return Interpretation({}, first, "rules", rejection=off_reason)
    bank = PROFILES[profile]
    figures = figures_block(spec, as_of, tiles)
    user = f"FIGURES\n{figures}\n\nCONTEXT\n{context_block(spec, tiles)}"
    try:
        reply = model.complete_json(
            ModelRequest(system=_system(bank, spec), user=user, json=True, max_tokens=3000), DashboardReading
        )
    except Exception as err:  # fallback by design: the figures go out and the mail says why
        log.warning("[interpret] %s: the model call failed (%s); figures only", spec.title, type(err).__name__)
        return Interpretation({}, first, "rules", model.model, rejection="the model call failed")
    value = DashboardReading(
        tiles=[TileReading(tile_id=r.tile_id, reading=" ".join(r.reading.split())) for r in reply.value.tiles],
        first=" ".join(reply.value.first.split()),
    )
    problems = reading_problems(value, tiles, figures)
    if problems:
        log.warning("[interpret] %s: %s; figures only", spec.title, "; ".join(problems))
        return Interpretation(
            {},
            first,
            "rules",
            model.model,
            reply.input_tokens,
            reply.output_tokens,
            rejection=_rejection_words(problems),
            problems=problems,
        )
    return Interpretation(
        {r.tile_id: r.reading for r in value.tiles},
        value.first,
        model.model,
        model.model,
        reply.input_tokens,
        reply.output_tokens,
    )
