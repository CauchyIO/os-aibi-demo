"""
The designer: the brief and the SQL engineer's results become the dashboard specification: the chart
per metric, the order (the answer first, then the drivers, then the detail), message titles, units in
the specification's vocabulary (the bank's formatters render them), at most four tiles a row with a KPI
row of its own. It never writes SQL and never names a colour: each tile reads its metric's query, and the
renderer colours the series from the bank's palette tokens. The engine stamps the provenance, applies the
specification's rules and `check_references`, and checks every encoding column against the rows.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from pydantic import ValidationError

from bookdesk.agents.dashboard_team.brief import Brief, DesignDraft, MetricQuery, schema_of
from bookdesk.agents.dashboard_team.checks import (
    CATEGORY_LABEL_CHARS,
    MAX_CATEGORIES,
    MAX_TILES,
    OURS_COLOURS,
    SERIES_COLOURS,
    layout_problems,
    max_kpi_label_chars,
    max_title_chars,
)
from bookdesk.agents.dashboard_team.context import TEAM_AUTHOR, TeamContext, ends
from bookdesk.agents.senior.drafts import validation_text
from bookdesk.agents.senior.loop import Budget, ToolOutcome, compact, run_loop
from bookdesk.dashboards.builder import BuildEvent, ReviewFinding
from bookdesk.dashboards.schedule import utc_iso
from bookdesk.dashboards.spec import (
    MONTH_CHARTS,
    DashboardSpec,
    SpecProvenance,
    Tile,
    TileProvenance,
    check_references,
)
from bookdesk.model.tool_use import Effort, ToolSpec


@dataclass(frozen=True)
class Design:
    spec: DashboardSpec
    tile_metrics: dict[str, str]  # tile id -> the brief's metric key
    limit_reasons: dict[str, str]  # tile id -> why it may break a chart limit
    draft: DesignDraft


def limits_text() -> str:
    return f"""- titles fit their tile at desktop and phone width: a chart's title at most {max_title_chars(1)} characters alone or two in a row, {max_title_chars(3)} three in a row, {max_title_chars(4)} four in a row; a KPI's label at most {max_kpi_label_chars(2)} characters, {max_kpi_label_chars(3)} three in a row, {max_kpi_label_chars(4)} four in a row
- at most four tiles a row; KPI tiles share a row only with KPI tiles; a table takes a row of its own; at most {MAX_TILES} tiles
- a month chart needs at least two months; a category chart at least two and at most {MAX_CATEGORIES} categories (a table otherwise); category labels longer than {CATEGORY_LABEL_CHARS} characters are cut
- colours come from the bank's palette, never from you: up to {OURS_COLOURS} unpivoted columns take the accent ("ours") for the first column and neutrals for the rest, so put the bank's own series first; pivoted series and stacked areas take {SERIES_COLOURS} palette colours, so a chart with more than {SERIES_COLOURS} series would repeat a colour: group the small ones or split the chart
- red is reserved for money that is late or lost; you never choose it"""


CHART_RULES = """Each tile shows one metric of the brief through its query (metric = the metric's key):
- chart: kpi (one figure: the value column of the last row), month_line (a level over months), month_bars (a flow per month), month_area (parts of a whole over months, with series), category_bars (one value per category, drawn horizontally), table (rows, such as customers someone will call)
- encoding: month charts: x the month column (month when omitted), y the value columns, series to pivot long rows into one line or band per value (then exactly one y); category_bars: x the category and one y; kpi: value; table: columns in the order shown
- format.unit: the metric's unit (money, count, share, points, per_1000, bps, number, text, month); column_units for table columns whose unit differs; digits only when the default would mislead
- one unit per chart: every y column of a chart is in the tile's unit, and format.unit is the unit of the columns it shows (value_columns gives each one's unit); a query whose rows hold columns of two units (an amount and a count) becomes two tiles over the same metric, each showing the columns of its own unit
- title: a message title that states the finding in words ("Savings outflow peaked in the three months after the cut"), never a figure: the dashboard refreshes and a figure goes stale
- context: computed (the formula in words), columns, window, unit (in words), direction (higher, lower or neither is better), how_to_read, caveats; or, for a tile that shows a key result exactly as the OKR defines it, only okr = {domain, key_result}
- a KPI with a year-earlier column (value_year_earlier) is compared with it on the page; name it so when the comparison is a year earlier
- a baseline column beside a value (a year earlier, before the event) is drawn in the same chart as a second y column, the value first so it takes the accent; the title then says how the value compares with it
- a title says only what the rows show: a title that ranks ("call these first") matches the query's order, a title that compares draws both sides, and a shock is told against its baseline in words ("far above a year earlier, back at the usual pace since")
- months in titles and contexts as a reader says them (September 2026), never 2026-09
- order: the answer first (a KPI row or the main chart), then the drivers, then the detail; IBCS: one message per tile, honest scales, months left to right, no decoration"""


class Designer:
    name = "designer"

    # low effort: a design is mostly placing what the brief and the rows already say; measured 15 s a run at
    # medium, which over four or five rounds was half the build (the slice's § Live evidence)
    def __init__(self, effort: Effort | None = "low") -> None:
        self.effort = effort

    def system_prompt(self, ctx: TeamContext) -> str:
        b = ctx.profile
        return f"""You are the designer of a team that builds a dashboard for {b.bank_name} ({b.country}, {b.currency}, the bank's formatters render units in its locale). The interpreter wrote a brief; the SQL engineer ran one query per metric; you lay the dashboard out with submit_design, and a reviewer checks your work against the renderer's limits and the brief.

{CHART_RULES}

The renderer's limits, which the reviewer checks in code:
{limits_text()}

The dashboard's context: purpose (the question it answers, for whom), how_to_read, caveats (what the data cannot show)."""

    def run(
        self,
        ctx: TeamContext,
        budget: Budget,
        brief: Brief,
        queries: Mapping[str, MetricQuery],
        question: str,
        round_no: int,
        previous: Design | None = None,
        findings: Sequence[ReviewFinding] = (),
    ) -> Design:
        metrics = {m.key: m for m in brief.metrics}

        def emit(text: str, kind: str = "step") -> None:
            ctx.emit(BuildEvent(agent="designer", round=round_no, text=text, kind=kind))  # type: ignore[arg-type]

        def submit_design(args: dict[str, Any]) -> ToolOutcome:
            try:
                drafted = DesignDraft.model_validate(args)
            except ValidationError as err:
                return ToolOutcome(validation_text(err), error=True)
            written_at = utc_iso(ctx.clock())
            tiles: list[Tile] = []
            problems: list[str] = []
            for d in drafted.tiles:
                q = queries.get(d.metric)
                if q is None:
                    problems.append(f"{d.tile_id}: no metric {d.metric}; the metrics are {', '.join(queries)}")
                    continue
                keys = list(dict.fromkeys([*([q.draft.query_key] if q.draft.query_key else []), *q.draft.query_keys]))
                try:
                    tile = Tile(
                        tile_id=d.tile_id,
                        title=d.title,
                        chart=d.chart,
                        query_key=q.draft.query_key,
                        sql=q.draft.sql,
                        parameters=q.draft.parameters,
                        encoding=d.encoding,
                        format=d.format,
                        max_rows=d.max_rows,
                        provenance=TileProvenance(
                            written_by="agent",
                            author=TEAM_AUTHOR,
                            written_at=written_at,
                            query_keys=keys,
                            built_as_of=ctx.as_of,
                        ),
                        context=d.context,
                    )
                except ValidationError as err:
                    problems.append(f"{d.tile_id}: {validation_text(err)}")
                    continue
                present = set(q.rows[0]) if q.rows else set()
                e = tile.encoding
                wanted = [*e.y, *e.columns, *(c for c in (e.x, e.series, e.value) if c)]
                if tile.chart in MONTH_CHARTS and not e.x:
                    wanted.append("month")
                missing = sorted(set(wanted) - present)
                if missing:
                    problems.append(
                        f"{d.tile_id}: the rows of {d.metric} have no column {missing}; they have {sorted(present)}"
                    )
                tiles.append(tile)
            shown = {d.metric for d in drafted.tiles}
            problems.extend(
                f"no tile shows the metric {m.key} (“{m.name}”); every metric of the brief has a tile"
                for m in brief.metrics
                if m.key not in shown and m.key in queries
            )
            if problems:
                return ToolOutcome("Fix these and submit again:\n" + "\n".join(problems), error=True)
            try:
                spec = DashboardSpec(
                    profile=ctx.bank,
                    title=drafted.title,
                    question=question,
                    tiles=tiles,
                    layout=drafted.layout,
                    context=drafted.context,
                    provenance=SpecProvenance(
                        written_by="agent",
                        author=TEAM_AUTHOR,
                        built_at=written_at,
                        model=ctx.model.model,
                        question_reading=brief.reading,
                    ),
                )
            except ValidationError as err:
                return ToolOutcome(validation_text(err), error=True)
            references = check_references(
                spec, ctx.refs.query_parameters, ctx.refs.okr_key_results, ctx.refs.required_parameters
            )
            if references:
                return ToolOutcome("Fix these and submit again:\n" + "\n".join(references), error=True)
            # layout is fixed here, in one go, never by a review round
            layout = layout_problems(
                spec,
                {d.tile_id: queries[d.metric].rows for d in drafted.tiles if d.metric in queries},
                {d.tile_id: d.limit_reason for d in drafted.tiles if d.limit_reason},
            )
            if layout:
                n = len(layout)
                emit(f"Fitting {n} {'tile' if n == 1 else 'tiles'} to the page before the review", "warning")
                return ToolOutcome("Fix all of these at once and submit again:\n" + "\n".join(layout), error=True)
            design = Design(
                spec=spec,
                tile_metrics={d.tile_id: d.metric for d in drafted.tiles},
                limit_reasons={d.tile_id: d.limit_reason for d in drafted.tiles if d.limit_reason},
                draft=drafted,
            )
            return ToolOutcome("Accepted.", done=True, value=design)

        emit(f"Laying out {len(metrics)} {'metric' if len(metrics) == 1 else 'metrics'}", "start")
        results = {
            k: {
                "metric": metrics[k].name,
                "unit": metrics[k].unit,
                "grain": metrics[k].grain,
                "query": q.draft.query_key or "own SQL",
                "columns": q.draft.columns,
                "value_columns": {c: q.unit_of(c, metrics[k].unit) for c in q.draft.value_columns},
                "result": ends(q.rows),
            }
            for k, q in queries.items()
        }
        opening = (
            f"The banker asked: {question}\n\nThe brief:\n{compact(brief.model_dump(mode='json', exclude_none=True))}\n\n"
            f"The queries' results by metric:\n{compact(results)}\n\nLay the dashboard out with submit_design."
        )
        if previous is not None:
            listed = "\n".join(f"- {f.text}" for f in findings if f.owner == "designer") or "- the queries changed"
            opening += (
                f"\n\nYour last design was:\n{compact(previous.draft.model_dump(mode='json', exclude_none=True))}\n\n"
                f"The reviewer sends it back for:\n{listed}\n\nSubmit the whole design again with these fixed."
            )
        design: Design = run_loop(
            name=self.name,
            model=ctx.model,
            system=self.system_prompt(ctx),
            opening=opening,
            specs=[
                ToolSpec("submit_design", "Submit the dashboard's tiles, layout and context.", schema_of(DesignDraft))
            ],
            tools={"submit_design": submit_design},
            finish="submit_design",
            budget=budget,
            effort=self.effort,
        )
        rows = len(design.spec.layout)
        emit(f"Laid out {len(design.spec.tiles)} tiles in {rows} {'row' if rows == 1 else 'rows'}", "done")
        return design
