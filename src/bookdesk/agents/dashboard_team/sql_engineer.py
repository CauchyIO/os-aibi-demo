"""
The SQL engineer: one query per metric of the brief, the bank's saved queries first (shared and its own),
then one guarded read-only SELECT. It runs what it needs with `run_query` and `run_sql`, then submits;
the engine runs each submitted query through the refresh's `run_tile` (the SQL guard again) and sends a
failure, an empty result or a promised column that is missing straight back. Its own checks of the shape
against the brief (grain, months, nulls, units) are sent back once; what still fails the second time is
accepted with the warning and left to the reviewer, who owns the verdict.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from pydantic import ValidationError

from bookdesk.agents.dashboard_team.brief import Brief, MetricQuery, MetricQueryDraft, QueriesDraft, schema_of
from bookdesk.agents.dashboard_team.checks import (
    AS_OF_IN_SQL,
    acquired_problem,
    book_tables,
    fixed_month_defaults,
    month_words,
    shape_problems,
    tile_months,
    tile_sql,
)
from bookdesk.agents.dashboard_team.context import TeamContext
from bookdesk.agents.senior.book import CONVENTIONS
from bookdesk.agents.senior.drafts import check_tile, preview, preview_text, validation_text
from bookdesk.agents.senior.loop import Budget, ToolOutcome, compact, run_loop
from bookdesk.dashboards.builder import BuildEvent, ReviewFinding
from bookdesk.model.guards import guard_sql
from bookdesk.model.tool_use import Effort, ToolSpec


def _ordinal_line(index: int, total: int, metric: str, problem: str) -> str:
    return f"Query {index} of {total} ({metric}) {problem}; rewriting it"


class SqlEngineer:
    name = "sql_engineer"

    def __init__(self, effort: Effort | None = "low") -> None:
        self.effort = effort

    def system_prompt(self, ctx: TeamContext) -> str:
        b = ctx.profile
        return f"""You are the SQL engineer of a team that builds a dashboard for {b.bank_name} ({b.country}, {b.currency}). The interpreter wrote a brief with metrics; you write exactly one query per metric. The designer lays out your results and a reviewer checks them.

The data is synthetic and runs from {b.window_from} to {b.window_to}; the dashboard's data month is {ctx.as_of}.

The bank's saved queries (the bank's own definitions: use one as it is whenever its rows answer the metric, even with more months or columns than asked, and give its parameters):
{ctx.saved_queries_text()}

The bank's domains and key results:
{ctx.domains_text()}

The book's tables:
{ctx.book.tables_text()}

Known values:
{ctx.book.values_text()}
{ctx.arrivals_text()}

Conventions:
{CONVENTIONS}

How to work: run the saved queries you consider with run_query to see their columns and rows, and run_sql to try a SELECT when no saved query has the shape; two to six calls, not more. Then submit_queries once with one query per metric: query_key and parameters for a saved query, or sql with :name parameters; parameters may be '{{as_of}}' or '{{as_of-N}}' (the data month of each refresh, or N months before it) so the window moves; never a month literal for a moving window. Name the columns the rows hold (the month, category or series column first) and the value columns, which must never be null; give column_units for every value column whose unit is not the metric's (a count of customers beside an amount). When a metric's comparison names a baseline (the same months a year earlier, the months before an event, the market's rate), return it in the same rows as a column beside the value (net_flow and net_flow_year_earlier), so the designer can draw both and the reviewer can check the comparison; where the baseline has no data (the first year of the window), leave it out of those months rather than show zero. A metric a KPI shows returns one row (filter to what it shows, such as the savings product), or one row per month. A list of customers someone will call is ranked by what each still holds and shows the products that tie them to the bank and who owns the relationship when the data has it. Check the shape against the brief: a monthly metric returns one row per month (and series), a share is a ratio (0.123 for 12.3%), points are percent (2.5 for 2.5%), money is in whole units of {b.currency}."""

    def run(
        self,
        ctx: TeamContext,
        budget: Budget,
        brief: Brief,
        round_no: int,
        previous: Mapping[str, MetricQuery] | None = None,
        findings: Sequence[ReviewFinding] = (),
    ) -> dict[str, MetricQuery]:
        metrics = {m.key: m for m in brief.metrics}
        kept: dict[str, MetricQuery] = dict(previous or {})
        # on a rework the metrics the findings name (or the brief added) are the ones to rewrite; a finding
        # that names none leaves the engineer to choose; the queries it does not resubmit stay as they were
        named = [m.key for m in brief.metrics if m.key not in kept or any(f.metric == m.key for f in findings)]
        todo = named if previous and named else [m.key for m in brief.metrics]
        required = [k for k in todo if k not in kept]
        warned: set[str] = set()
        book = book_tables(ctx.book.columns)

        def emit(text: str, kind: str = "step") -> None:
            ctx.emit(BuildEvent(agent="sql_engineer", round=round_no, text=text, kind=kind))  # type: ignore[arg-type]

        def run_query(args: dict[str, Any]) -> ToolOutcome:
            key = str(args.get("query_key", ""))
            if key not in ctx.queries:
                return ToolOutcome(f"The bank has no saved query {key!r}.", error=True)
            parameters = args.get("parameters") or {}
            if not isinstance(parameters, dict):
                return ToolOutcome("parameters must be an object of name to value", error=True)
            rows = ctx.service.run_query(ctx.bank, key, parameters)
            text = preview_text(rows)
            ctx.facts.add(text)
            return ToolOutcome(text)

        def run_sql(args: dict[str, Any]) -> ToolOutcome:
            rows = ctx.service.run_sql(ctx.bank, guard_sql(str(args.get("sql", ""))))
            text = preview_text(rows)
            ctx.facts.add(text)
            return ToolOutcome(text)

        def submit_queries(args: dict[str, Any]) -> ToolOutcome:
            try:
                drafted = QueriesDraft.model_validate(args)
            except ValidationError as err:
                return ToolOutcome(validation_text(err), error=True)
            by_metric: dict[str, MetricQueryDraft] = {}
            problems: list[str] = []
            for q in drafted.queries:
                if q.metric not in metrics:
                    problems.append(f"{q.metric}: not a metric of the brief ({', '.join(metrics)})")
                elif q.metric in by_metric:
                    problems.append(f"{q.metric}: one query per metric")
                elif (q.query_key is None) == (q.sql is None):
                    problems.append(f"{q.metric}: give exactly one of query_key or sql")
                else:
                    by_metric[q.metric] = q
            absent = [k for k in required if k not in by_metric]
            if absent:
                problems.append(f"no query for {absent}")
            if problems:
                return ToolOutcome("Fix these and submit again:\n" + "\n".join(problems), error=True)
            total = len(by_metric)
            saved = sum(1 for q in by_metric.values() if q.query_key)
            from_saved = f" ({saved} from the bank's saved queries)" if saved else ""
            emit(f"Writing {total} {'query' if total == 1 else 'queries'}{from_saved}")
            ran: dict[str, MetricQuery] = {}
            hard: list[str] = []
            soft: list[str] = []
            for i, (key, q) in enumerate(by_metric.items(), start=1):
                ctx.check_cancelled()  # each query runs on the warehouse: a cancel stops between two
                try:
                    tile = ctx.probe_tile(f"q_{i}", q)
                except ValidationError as err:
                    hard.append(f"{key}: {validation_text(err)}")
                    emit(_ordinal_line(i, total, metrics[key].name, "is refused"), "warning")
                    continue
                if q.sql and AS_OF_IN_SQL.search(q.sql):
                    hard.append(
                        f"{key}: the SQL writes {{as_of}} inside its text, where it is never replaced; use a :parameter "
                        "and give it '{as_of}' or '{as_of-N}' as its value"
                    )
                    emit(_ordinal_line(i, total, metrics[key].name, "writes {as_of} inside its SQL"), "warning")
                    continue
                defaulted = fixed_month_defaults(q.query_key, q.parameters, ctx.queries)
                if defaulted:
                    hard.append(f"{key}: give {defaulted}; left out, they take the saved query's fixed default month")
                    emit(_ordinal_line(i, total, metrics[key].name, "leaves a month to its default"), "warning")
                    continue
                found, rows = check_tile(tile, ctx.bank, ctx.refs, ctx.service, ctx.as_of, ctx.clock, ctx.facts)
                if found:
                    hard.extend(found)
                    reason = "returned no rows" if any("no rows" in f for f in found) else "failed"
                    emit(_ordinal_line(i, total, metrics[key].name, reason), "warning")
                    continue
                mq = MetricQuery(draft=q, rows=rows, row_count=len(rows))
                shape = shape_problems(metrics[key], mq)
                mq.checks = [p.text for p in shape]
                if metrics[key].grain != "list":
                    crossed = acquired_problem(
                        tile_sql(tile, ctx.queries),
                        rows,
                        tile_months(tile, rows, ctx.as_of),
                        ctx.arrivals,
                        book,
                        drawn=list(q.value_columns),
                        split_by=[c for c in q.columns if c not in q.value_columns],
                    )
                    if crossed:
                        mq.checks.append(
                            f"it compares months across {month_words(crossed[1])}, when the acquired book "
                            f"{crossed[0].removeprefix('acquired:')} arrived, with that book counted in: split it out "
                            "by origin, or leave the acquired books out"
                        )
                if any(p.severity == "blocking" for p in shape) and key not in warned:
                    warned.add(key)
                    soft.extend(f"{key}: {p.text}" for p in shape if p.severity == "blocking")
                    emit(_ordinal_line(i, total, metrics[key].name, "does not match the brief"), "warning")
                elif len(mq.checks) > len(shape) and key not in warned:
                    warned.add(key)
                    soft.append(f"{key}: {mq.checks[-1]}")
                    emit(
                        _ordinal_line(i, total, metrics[key].name, "counts an acquired book across its arrival"),
                        "warning",
                    )
                ran[key] = mq
            if hard or soft:
                lines = [
                    *hard,
                    *(f"{s} (your own check: fix it, or submit it unchanged if the brief is wrong)" for s in soft),
                ]
                return ToolOutcome("Fix these and submit again:\n" + "\n".join(lines), error=True)
            return ToolOutcome(
                "Accepted." + "".join(f"\n{k}: {'; '.join(mq.checks)}" for k, mq in ran.items() if mq.checks),
                done=True,
                value=ran,
            )

        wanted = [metrics[k] for k in todo]
        emit(f"Writing queries for {len(wanted)} {'metric' if len(wanted) == 1 else 'metrics'}", "start")
        opening = (
            f"The brief:\n{compact(brief.model_dump(mode='json', exclude_none=True))}\n\nWrite one query per metric."
        )
        if previous:
            listed = "\n".join(f"- {f.text}" for f in findings if f.owner == "sql_engineer")
            mine = {
                k: {**q.draft.model_dump(mode="json", exclude_none=True), "result": preview(q.rows, limit=6)}
                for k, q in kept.items()
                if k in todo
            }
            opening = (
                f"The brief:\n{compact(brief.model_dump(mode='json', exclude_none=True))}\n\n"
                f"Your queries for these metrics were:\n{compact(mine)}\n\n"
                f"The reviewer sends them back for:\n{listed or '- the brief changed'}\n\n"
                f"Submit the queries you change (of {', '.join(todo)}); the others keep theirs."
            )
        result: dict[str, MetricQuery] = run_loop(
            name=self.name,
            model=ctx.model,
            system=self.system_prompt(ctx),
            opening=opening,
            specs=[
                ToolSpec(
                    "run_query",
                    "Run one of the bank's saved queries and see its columns and first rows.",
                    {
                        "type": "object",
                        "properties": {
                            "query_key": {"type": "string"},
                            "parameters": {
                                "type": "object",
                                "description": "Values for its parameters; give every month parameter (an omitted one takes a fixed default month)",
                            },
                        },
                        "required": ["query_key"],
                    },
                ),
                ToolSpec(
                    "run_sql",
                    "Run one read-only SELECT over the bank's tables (guarded, at most 200 rows).",
                    {"type": "object", "properties": {"sql": {"type": "string"}}, "required": ["sql"]},
                ),
                ToolSpec(
                    "submit_queries",
                    "Submit one query per metric. Each runs once; problems come back.",
                    schema_of(QueriesDraft),
                ),
            ],
            tools={"run_query": run_query, "run_sql": run_sql, "submit_queries": submit_queries},
            finish="submit_queries",
            budget=budget,
            effort=self.effort,
        )
        kept.update(result)
        out = {m.key: kept[m.key] for m in brief.metrics if m.key in kept}
        rows = sum(q.row_count for q in out.values())
        emit(f"{len(out)} {'query' if len(out) == 1 else 'queries'} ran: {rows:,} rows in all", "done")
        return out
