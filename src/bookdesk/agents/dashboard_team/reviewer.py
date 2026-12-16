"""
The reviewer: every tile run once as the refresh will run it, the code checks of `checks.py` on the whole
job, then one model review of the specification and the result previews (does every tile answer part of
the brief, are the comparisons honest, do the titles state the finding). Each finding names its owner
(interpreter, SQL engineer or designer) and is blocking or advisory; the orchestrator routes them.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError

from bookdesk.agents.dashboard_team.brief import Brief, MetricQuery, Text, schema_of
from bookdesk.agents.dashboard_team.checks import book_tables, code_findings, ratio_bounds, ratio_held, run_all
from bookdesk.agents.dashboard_team.context import TeamContext, ends
from bookdesk.agents.dashboard_team.designer import Design
from bookdesk.agents.senior.drafts import validation_text
from bookdesk.agents.senior.loop import Budget, ToolOutcome, compact, run_loop
from bookdesk.dashboards.builder import BuildEvent, ReviewFinding
from bookdesk.model.tool_use import Effort, ToolSpec

MAX_MODEL_FINDINGS = 5


class ModelFinding(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    owner: Literal["interpreter", "sql_engineer", "designer"]
    severity: Literal["blocking", "advisory"]
    tile_id: str | None = Field(default=None, description="The tile it concerns, when it concerns one")
    metric: str | None = Field(default=None, description="The brief's metric it concerns, when no tile")
    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=400)] = Field(
        description="What is wrong and what the owner should do, in one or two sentences"
    )
    topic: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=48)] = Field(
        description="What it is about in a few plain words for the banker, no column names or ids: "
        "'the outflow chart's title', 'the baseline months'"
    )


class ReviewDraft(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    findings: list[ModelFinding] = Field(default_factory=list, max_length=MAX_MODEL_FINDINGS)
    summary: Text = Field(description="One or two sentences for the banker on how well the dashboard answers")


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")[:24]


class Reviewer:
    name = "reviewer"

    def __init__(self, effort: Effort | None = "low") -> None:
        self.effort = effort

    def system_prompt(self, ctx: TeamContext) -> str:
        b = ctx.profile
        return f"""You are the reviewer of a team that builds a dashboard for {b.bank_name} ({b.country}, {b.currency}). The interpreter wrote the brief, the SQL engineer the queries, the designer the specification. Code has already checked the SQL guard, every tile's run, the figures in titles (ratios in words too), the encoding columns, units, title lengths, categories, series and colours, an acquired book counted across the month it arrived, a title's total, average, share or window against what its query computes, a KPI that names a comparison it does not show, and a share claimed over cut rows; its findings are listed for you and you do not repeat them.

What the renderer can draw, so ask only for what can be done: a KPI (the last row's figure, compared with the row before), a month line, month bars, a stacked month area, horizontal category bars, a table; one unit and one axis per chart; colours are automatic. It draws no annotations, event markers, reference lines, shading or second axis: a baseline or an event is shown by a series or a tile of its own (a query for the same months a year earlier, or for the months before the event), which is the SQL engineer's to write and the interpreter's to ask for.

You judge what code cannot, as a banker who would act on the dashboard:
- does every tile answer part of the brief, and does the dashboard answer the question first;
- are the comparisons honest (a baseline of like months, a driver over the same months, no cherry-picked window, a share against its own denominator);
- do the titles state the finding the rows show, rather than name the measure, and is that finding true of the rows?

Report only what matters, at most {MAX_MODEL_FINDINGS} findings, each owned by the agent that must fix it: the interpreter for a wrong or missing metric in the brief, the SQL engineer for a query whose rows do not measure what the brief defines, the designer for a chart, a title, an order or a context.

Blocking is for three things only: a title or a tile the rows contradict, including a title that claims what its chart does not draw; a comparison that is not like for like; the banker's question left without a tile that answers it. Everything else (a missing extra, a better chart, a sharper title, a caveat) is advisory. Never say the data cannot show something you have not looked for (an acquisition, a cause): say what the rows show. Block only on what the rows show: a point you cannot confirm from the rows (a filter you would like confirmed, a column you suspect) is advice. Two figures that measure different things (a balance today and a balance at the month of an event, an average and a total) are not a contradiction; check the rows before you call one. Write the findings and the summary in words, without figures: the banker reads them beside a dashboard that refreshes, and a figure you computed is not one the data holds. The summary describes the dashboard as it stands for the banker, not which earlier points were fixed or how many remain. Never restate a point code already found. In a later round, judge first whether what was sent back is fixed; raise a new point then only if it is blocking. A dashboard that answers honestly gets no findings. Call submit_review once."""

    def run(
        self,
        ctx: TeamContext,
        budget: Budget,
        brief: Brief,
        queries: Mapping[str, MetricQuery],
        design: Design,
        question: str,
        round_no: int,
        sent: Sequence[ReviewFinding] = (),
    ) -> tuple[list[ReviewFinding], str, dict[str, dict[str, Any]]]:
        def emit(text: str, kind: str = "step") -> None:
            ctx.emit(BuildEvent(agent="reviewer", round=round_no, text=text, kind=kind))  # type: ignore[arg-type]

        spec = design.spec
        emit(f"Running all {len(spec.tiles)} tiles once and checking them in code", "start")
        results = run_all(spec, ctx.run, ctx.check_cancelled)
        for r in results.values():
            if r.get("ok"):
                ctx.facts.add(compact(r.get("rows") or []))
        code = code_findings(
            spec,
            brief,
            design.tile_metrics,
            queries,
            results,
            ctx.facts,
            design.limit_reasons,
            ctx.queries,
            as_of=ctx.as_of,
            arrivals=ctx.arrivals,
            book=book_tables(ctx.book.columns),
        )
        tile_ids = {t.tile_id for t in spec.tiles}
        metric_keys = {m.key for m in brief.metrics}

        refused: list[ModelFinding] = []  # the blocking points of a refused submission, kept for the retry

        def submit_review(args: dict[str, Any]) -> ToolOutcome:
            try:
                drafted = ReviewDraft.model_validate(args)
            except ValidationError as err:
                refused.extend(f for f in salvage(args) if f.severity == "blocking")
                return ToolOutcome(
                    validation_text(err) + "\nFix the form only; keep every finding and its severity.", error=True
                )
            bad = [f.tile_id for f in drafted.findings if f.tile_id and f.tile_id not in tile_ids]
            bad += [f.metric for f in drafted.findings if f.metric and f.metric not in metric_keys]
            if bad:
                refused.extend(f for f in drafted.findings if f.severity == "blocking")
                return ToolOutcome(f"No such tile or metric: {bad}; use the ids given.", error=True)
            return ToolOutcome("Review received.", done=True, value=keep_severities(drafted, refused))

        tiles = [
            {
                "tile_id": t.tile_id,
                "metric": design.tile_metrics.get(t.tile_id),
                "title": t.title,
                "chart": t.chart,
                "encoding": t.encoding.model_dump(exclude_defaults=True),
                "unit": t.format.unit,
                "result": ends((results.get(t.tile_id) or {}).get("rows") or []),
            }
            for t in spec.tiles
        ]
        opening = (
            f"The banker asked: {question}\n\nThe brief:\n{compact(brief.model_dump(mode='json', exclude_none=True))}\n\n"
            f"The dashboard “{spec.title}”, rows {[list(r.tiles) for r in spec.layout]}:\n{compact(tiles)}\n\n"
            f"Code's findings: {compact([f.text for f in code]) if code else 'none'}\n\n"
            + (
                f"Round {round_no}. Sent back after the last review: {compact([f.text for f in sent])}\n\n"
                if sent
                else ""
            )
            + "Review it with submit_review."
        )
        drafted: ReviewDraft = run_loop(
            name=self.name,
            model=ctx.model,
            system=self.system_prompt(ctx),
            opening=opening,
            specs=[ToolSpec("submit_review", "Submit your findings and a short summary.", schema_of(ReviewDraft))],
            tools={"submit_review": submit_review},
            finish="submit_review",
            budget=budget,
            effort=self.effort,
        )
        model_findings = [
            ReviewFinding(
                # the owner, the tile (or metric) and the topic: two points on one tile are two findings; the
                # orchestrator keeps a new point on a tile it already sent back blocking (`orchestrator.target`)
                key=f"model:{f.owner}:{f.tile_id or f.metric or '*'}:{_slug(f.topic)}",
                owner=f.owner,
                severity=f.severity,
                text=f.text,
                topic=f.topic,
                tile_id=f.tile_id,
                metric=f.metric or (design.tile_metrics.get(f.tile_id) if f.tile_id else None),
                source="model",
            )
            for f in drafted.findings
        ]
        findings = _dedupe([*code, *[_guarded(f, ctx, results) for f in model_findings]])
        summary = drafted.summary
        if _unchecked(summary, ctx, results):
            summary = f"{summary} {UNCHECKED}"
        return findings, summary, results


UNCHECKED = "(The reviewer's own figures; they are not in the rows the tiles read.)"


def salvage(args: Mapping[str, Any]) -> list[ModelFinding]:
    """The findings of a submission that did not validate as a whole, each that validates on its own."""
    out: list[ModelFinding] = []
    raw = args.get("findings") if isinstance(args, Mapping) else None
    for item in raw if isinstance(raw, list) else []:
        if not isinstance(item, Mapping):
            continue
        fixed = dict(item)
        if isinstance(fixed.get("text"), str):
            fixed["text"] = fixed["text"][:400]
        if isinstance(fixed.get("topic"), str):
            fixed["topic"] = fixed["topic"][:48]
        try:
            out.append(ModelFinding.model_validate(fixed))
        except ValidationError:
            continue
    return out


def keep_severities(drafted: ReviewDraft, refused: Sequence[ModelFinding]) -> ReviewDraft:
    """
    A validation retry keeps what the refused submission blocked on (CAU-2203, OA-159): a point it called
    blocking about a tile (or metric) stays blocking in the retry, and comes back when the retry dropped it.
    """
    if not refused:
        return drafted

    def about(f: ModelFinding) -> tuple[str, str]:
        return f.owner, f.tile_id or f.metric or "*"

    findings = list(drafted.findings)
    for kept in refused:
        same = [i for i, f in enumerate(findings) if about(f) == about(kept)]
        if any(findings[i].severity == "blocking" for i in same):
            continue
        if same:
            findings[same[0]] = findings[same[0]].model_copy(update={"severity": "blocking"})
        elif len(findings) < MAX_MODEL_FINDINGS:
            findings.append(kept)
    return drafted.model_copy(update={"findings": findings})


def _unchecked(text: str, ctx: TeamContext, results: Mapping[str, Mapping[str, Any]]) -> bool:
    """Figures the team read nowhere, or a ratio in words no tile's rows hold: the number guard on the reviewer's text."""
    if ctx.facts.invented(text):
        return True
    tiles = [list(r.get("rows") or []) for r in results.values() if r.get("ok")]
    return any(not any(ratio_held(value, rows, op) for rows in tiles) for _, value, op in ratio_bounds(text))


def _guarded(f: ReviewFinding, ctx: TeamContext, results: Mapping[str, Mapping[str, Any]]) -> ReviewFinding:
    """A model finding whose figures are in nothing the team read says so: the number guard, for what the user reads."""
    if _unchecked(f.text, ctx, results):
        return f.model_copy(update={"text": f"{f.text} {UNCHECKED}"})
    return f


def _dedupe(findings: Sequence[ReviewFinding]) -> list[ReviewFinding]:
    """One finding per key: the texts of two points on one tile join, and the heavier severity wins."""
    seen: dict[str, ReviewFinding] = {}
    for f in findings:
        first = seen.get(f.key)
        if first is None:
            seen[f.key] = f
            continue
        severity = "blocking" if "blocking" in (first.severity, f.severity) else "advisory"
        seen[f.key] = first.model_copy(update={"text": f"{first.text} {f.text}", "severity": severity})
    return list(seen.values())
