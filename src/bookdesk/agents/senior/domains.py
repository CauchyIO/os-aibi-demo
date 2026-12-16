"""
The domain sub-agents. A domain is whatever the bank's `okr.yaml` declares (deposits, loans, primary
bank, mortgages, fraud, customers, as each bank has them): the engine names none. What a domain
analyst knows is derived from the bank's own declarations, so nothing is written twice: its objective,
key results and impediments from `okr.yaml`; its saved queries are the key results' queries plus the
queries of the agents those key results name (`agents.py`); its tables are the tables those queries
read. The analyst runs a bounded loop with three tools, `run_query`, `run_sql` and `propose_tiles`,
and returns tiles that have already run once and render.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

import mlflow
from mlflow.entities import SpanType
from pydantic import ValidationError

from bookdesk.agents.senior.book import CONVENTIONS, BookNotes
from bookdesk.agents.senior.drafts import (
    BankRefs,
    Facts,
    TilesProposal,
    check_tile,
    preview,
    preview_text,
    schema_of,
    validation_text,
)
from bookdesk.agents.senior.loop import Budget, ToolOutcome, compact, run_loop
from bookdesk.agents.types import AgentDefinition
from bookdesk.dashboards.schedule import utc_iso
from bookdesk.dashboards.spec import Tile
from bookdesk.data.query_service import QueryService
from bookdesk.data.sql_files import SavedQuery, referenced_tables
from bookdesk.model.guards import guard_sql
from bookdesk.model.tool_use import Effort, ToolModel, ToolSpec
from bookdesk.okr.schema import OkrConfig, OkrKeyResult
from bookdesk.profiles import BankProfile


@dataclass(frozen=True)
class Domain:
    key: str
    title: str
    objective: str
    impediments: list[str]
    key_results: list[OkrKeyResult]
    queries: list[str]  # the saved queries the analyst is briefed on, in order
    tables: list[str]  # the tables those queries read

    @property
    def tile_prefix(self) -> str:
        """The domain key as a tile id may carry it (`primary-bank` -> `primary_bank`)."""
        return self.key.replace("-", "_")


def describe_query(saved: SavedQuery) -> str:
    """The query's leading comment and its parameters, as one line of the analyst's brief."""
    lines = saved.sql.splitlines()
    about = " ".join(
        line.removeprefix("--").strip() for line in lines if line.startswith("--") and "@param" not in line
    ).strip()
    params = ", ".join(
        f"{p.name} {p.type}" + (f" = {p.default}" if p.default is not None else "") for p in saved.params
    )
    return f"{saved.key}: {about or '(no description)'}" + (f" Parameters: {params}." if params else "")


def bank_domains(
    okr: OkrConfig | None,
    agents: Sequence[AgentDefinition],
    queries: Mapping[str, SavedQuery],
    known_tables: Sequence[str] | None = None,
) -> list[Domain]:
    """Each domain of the bank's `okr.yaml`, with the queries and tables its key results and their agents read."""
    if okr is None:
        return []
    by_key = {a.key: a for a in agents}
    out: list[Domain] = []
    for d in okr.domains:
        keys: list[str] = []
        for kr in d.key_results:
            keys.append(kr.formula.query)
            agent = by_key.get(kr.agent or "")
            if agent is not None:
                keys.extend(agent.query_keys)
        ordered = [k for k in dict.fromkeys(keys) if k in queries]
        tables = sorted({t for k in ordered for t in referenced_tables(queries[k].sql)})
        if known_tables is not None:
            tables = [t for t in tables if t in set(known_tables)]
        out.append(
            Domain(
                key=d.domain,
                title=d.title,
                objective=d.objective,
                impediments=list(d.impediments),
                key_results=list(d.key_results),
                queries=ordered,
                tables=tables,
            )
        )
    return out


@dataclass(frozen=True)
class DomainAnswer:
    domain: str
    note: str
    tiles: list[Tile]
    rows: dict[str, list[dict[str, Any]]] = field(default_factory=dict)  # tile id -> the rows it gave


TILE_RULES = """Each tile:
- chart: month_line (a level over months), month_bars (a flow per month), month_area (parts of a whole over months, with series), category_bars (one value per category, drawn horizontally), kpi (one figure: the value column of the last row), table (rows, such as a list of customers)
- encoding: month charts: x the month column (month when omitted), y the value columns, series to pivot long rows into one line or band per value (then exactly one y); category_bars: x the category and one y; kpi: value; table: columns in the order shown
- format.unit: money (the bank's currency), count, share (0.123 is 12.3%), points (1.5 is 1.5%), per_1000, bps, number, text, month; column_units for table columns whose unit differs
- parameters: a fixed month such as '2025-11' when the question names a moment, '{as_of}' or '{as_of-N}' (the data month of each refresh, or N months before it) for a moving window; in SQL, months are :name parameters with these values, never literals for a window that should move
- a saved query keeps the bank's own definition: use it as it is whenever its rows answer, even when it returns more months or columns than asked; write SQL only for a shape no saved query has, and name the saved queries it derives from
- title: a message title, what the figure shows ("Savings outflow peaked in the three months after the cut"), never a figure: the dashboard refreshes and a figure in a title goes stale; a title with a figure that is not in the data you read is rejected
- context: computed (the formula in words), columns, window, unit (in words), direction (higher, lower or neither is better), how_to_read, caveats; or, for a tile that shows a key result exactly as the OKR defines it, only okr = {domain, key_result}; never targets or thresholds, which only a user sets
- query_keys: the saved queries the tile reads or its SQL derives from
- max_rows: the rows shown, at most 200
- a list of customers is for someone who will call them: show what each still holds beside what moved, the products that tie them to the bank, and who owns the relationship when the query has it; rank by what is still at stake rather than by what already left; show every customer the list is about, up to 200
- a flow or a level reads against a baseline (the same months a year earlier, or the months before the event) and a rate move against the rates it moved from (interest_rates: the bank's, the market's, the policy rate); offer those tiles when the request is about an event"""


class DomainAgent:
    """One domain analyst for one bank; `ask` runs its loop on the budget of the build it serves."""

    def __init__(
        self,
        domain: Domain,
        bank: BankProfile,
        service: QueryService,
        model: ToolModel,
        queries: Mapping[str, SavedQuery],
        refs: BankRefs,
        book: BookNotes,
        clock: Callable[[], datetime],
        effort: Effort | None = "low",
    ) -> None:
        self.domain = domain
        self.bank = bank
        self.service = service
        self.model = model
        self.queries = queries
        self.refs = refs
        self.book = book
        self.clock = clock
        self.effort = effort

    def system_prompt(self, as_of: str) -> str:
        d, b = self.domain, self.bank
        krs = "\n".join(
            f"- {kr.key} “{kr.title}” ({kr.unit}, {kr.direction} is better), from {kr.formula.query}. "
            f"How to read: {kr.how_to_read}"
            for kr in d.key_results
        )
        queries = "\n".join(f"- {describe_query(self.queries[k])}" for k in d.queries)
        impediments = "\n".join(f"- {i}" for i in d.impediments)
        return f"""You are the {d.title} analyst of {b.bank_name}'s book ({b.country}, {b.currency}). The data is synthetic and runs from {b.window_from} to {b.window_to}; a new dashboard's data month is {as_of}.

The senior analyst asks you for dashboard tiles that answer part of a user's question. Answer with one to four tiles from your domain. Prefer a saved query (query_key) with parameters; write SQL only when no saved query has the shape the question needs.

The domain's objective: {d.objective}

Its key results (the bank's OKRs, domain key {d.key}):
{krs}

What stands in the way, in the bank's own words (their figures are context, not data: never put one in a title):
{impediments}

Your saved queries:
{queries}

Your tables:
{self.book.tables_text(d.tables)}

Known values:
{self.book.values_text(d.tables)}

Conventions:
{CONVENTIONS}

How to work: run the queries you may use with run_query to see their columns and rows (two to four calls, not more), then call propose_tiles once. If it reports problems, fix them and call it again.

{TILE_RULES}"""

    def tools(self) -> list[ToolSpec]:
        return [
            ToolSpec(
                name="run_query",
                description="Run one of the bank's saved queries and see its columns and first rows.",
                input_schema={
                    "type": "object",
                    "properties": {
                        "query_key": {"type": "string"},
                        "parameters": {
                            "type": "object",
                            "description": "Values for the query's parameters; omitted ones take their defaults",
                        },
                    },
                    "required": ["query_key"],
                },
            ),
            ToolSpec(
                name="run_sql",
                description="Run one read-only SELECT over the bank's tables (guarded, at most 200 rows).",
                input_schema={"type": "object", "properties": {"sql": {"type": "string"}}, "required": ["sql"]},
            ),
            ToolSpec(
                name="propose_tiles",
                description="Hand your tiles to the senior analyst. Each tile is run once; problems come back.",
                input_schema=schema_of(TilesProposal),
            ),
        ]

    def ask(self, request: str, as_of: str, budget: Budget, facts: Facts) -> DomainAnswer:
        with mlflow.start_span(name=f"domain_analyst:{self.domain.key}", span_type=SpanType.AGENT) as span:
            span.set_inputs({"bank": self.bank.key, "domain": self.domain.key, "request": request, "as_of": as_of})
            answer = self._ask(request, as_of, budget, facts)
            span.set_outputs({"note": answer.note, "tiles": [t.tile_id for t in answer.tiles]})
            return answer

    def _ask(self, request: str, as_of: str, budget: Budget, facts: Facts) -> DomainAnswer:
        profile = self.bank.key

        def run_query(args: dict[str, Any]) -> ToolOutcome:
            key = str(args.get("query_key", ""))
            if key not in self.queries:
                return ToolOutcome(
                    f"The bank has no saved query {key!r}; your domain's are {', '.join(self.domain.queries)}.",
                    error=True,
                )
            parameters = args.get("parameters") or {}
            if not isinstance(parameters, dict):
                return ToolOutcome("parameters must be an object of name to value", error=True)
            rows = self.service.run_query(profile, key, parameters)
            text = preview_text(rows)
            facts.add(text)
            return ToolOutcome(text)

        def run_sql(args: dict[str, Any]) -> ToolOutcome:
            rows = self.service.run_sql(profile, guard_sql(str(args.get("sql", ""))))
            text = preview_text(rows)
            facts.add(text)
            return ToolOutcome(text)

        def propose_tiles(args: dict[str, Any]) -> ToolOutcome:
            try:
                proposal = TilesProposal.model_validate(args)
            except ValidationError as err:
                return ToolOutcome(validation_text(err), error=True)
            written_at = utc_iso(self.clock())
            tiles: list[Tile] = []
            rows: dict[str, list[dict[str, Any]]] = {}
            problems: list[str] = []
            for draft in proposal.tiles:
                try:
                    tile = draft.to_tile(self.domain.key, written_at, as_of)
                except ValidationError as err:
                    problems.append(f"{draft.tile_id}: {validation_text(err)}")
                    continue
                found, tile_rows = check_tile(tile, profile, self.refs, self.service, as_of, self.clock, facts)
                problems.extend(found)
                tiles.append(tile)
                rows[tile.tile_id] = tile_rows
            if problems:
                return ToolOutcome("Fix these and propose again:\n" + "\n".join(problems), error=True)
            answer = DomainAnswer(self.domain.key, proposal.note, tiles, rows)
            return ToolOutcome("Received.", done=True, value=answer)

        answer: DomainAnswer = run_loop(
            name=self.domain.key,
            model=self.model,
            system=self.system_prompt(as_of),
            opening=f"Request from the senior analyst: {request}",
            specs=self.tools(),
            tools={"run_query": run_query, "run_sql": run_sql, "propose_tiles": propose_tiles},
            finish="propose_tiles",
            budget=budget,
            effort=self.effort,
        )
        return answer


def answer_text(answer: DomainAnswer) -> str:
    """What the senior analyst reads of a domain's answer: the note, each tile in short and its first rows."""
    return compact(
        {
            "domain": answer.domain,
            "note": answer.note,
            "tiles": [
                {
                    "tile_id": t.tile_id,
                    "title": t.title,
                    "chart": t.chart,
                    "query_key": t.query_key,
                    "sql": t.sql,
                    "parameters": t.parameters,
                    "encoding": t.encoding.model_dump(exclude_defaults=True),
                    "unit": t.format.unit,
                    "query_keys": t.provenance.query_keys,
                    "result": preview(answer.rows.get(t.tile_id, []), limit=8),
                }
                for t in answer.tiles
            ],
        }
    )
