"""
The senior analytical agent: it reads a banker's question, plans a dashboard, asks the bank's domain
analysts for tiles, checks what it needs with guarded SQL, and proposes the specification. It is the
`DashboardBuilder` of `bookdesk/dashboards/builder.py` (CAU-2163's pages call `build`).

The engine, not the model, makes the proposal a specification: it stamps the provenance, applies the
schema's rules and `check_references`, runs every tile once through the refresh's own `run_tile` (the
SQL guard again), and checks every title with the number guard against everything the agents read.
A first title with an invented figure is sent back once and the rewritten tile carries a `guard_note`;
a second fails the build. The whole build stays inside `SENIOR_BUDGET`, which the result reports.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import mlflow
from mlflow.entities import SpanType
from pydantic import ValidationError

from bookdesk.agents.senior.book import CONVENTIONS, BookCache
from bookdesk.agents.senior.domains import (
    TILE_RULES,
    Domain,
    DomainAgent,
    DomainAnswer,
    answer_text,
    bank_domains,
)
from bookdesk.agents.senior.drafts import (
    BankRefs,
    DashboardDraft,
    Facts,
    TileRef,
    bank_refs,
    check_tile,
    preview_text,
    schema_of,
    title_inventions,
    validation_text,
)
from bookdesk.agents.senior.loop import Budget, BuildError, ToolOutcome, compact, run_loop
from bookdesk.agents.types import AgentDefinition
from bookdesk.dashboards.builder import Answer, BuildResult, Progress
from bookdesk.dashboards.schedule import run_as_of, utc_iso
from bookdesk.dashboards.spec import (
    BuildBudget,
    DashboardSpec,
    SpecProvenance,
    Tile,
    check_references,
)
from bookdesk.data.query_service import QueryService
from bookdesk.data.sql_files import QueryCatalog
from bookdesk.model.guards import guard_sql
from bookdesk.model.model_service import ModelService
from bookdesk.model.tool_use import Effort, ToolModel, ToolSpec, as_tool_model
from bookdesk.okr.load import OkrConfigs
from bookdesk.profiles import PROFILES, BankProfile, ProfileKey, is_profile_key
from bookdesk.tracing import tag_trace

SENIOR = "senior_analyst"
# CAU-2162's own budget, kept when CAU-2184 raised `BUILD_BUDGET` for the team of four
SENIOR_BUDGET = BuildBudget(max_tool_calls=24, max_input_tokens=200_000, max_output_tokens=16_000)
MAX_QUESTION_CHARS = 500  # DashboardSpec.question
GUARD_NOTE = (
    "The number guard sent back this tile's first title for a figure that is not in the data the agents read; "
    "the agent rewrote it."
)
DASHBOARD_GUARD_NOTE = "The number guard sent back the first dashboard title for a figure not in the data."

_autolog_lock = threading.Lock()
_autologged = False


def _autolog() -> None:
    """Trace every Anthropic call under the build's spans; once per process, harmless when tracing is off."""
    global _autologged
    with _autolog_lock:
        if not _autologged:
            import mlflow.anthropic

            mlflow.anthropic.autolog()
            _autologged = True


@dataclass
class _Guard:
    retried: bool = False
    rejected: frozenset[str] = frozenset()


class SeniorAnalyst:
    """Builds a dashboard specification from a question; implements `DashboardBuilder`."""

    def __init__(
        self,
        service: QueryService,
        model: ModelService,
        queries: QueryCatalog,
        okr: OkrConfigs,
        agents: Mapping[ProfileKey, Sequence[AgentDefinition]],
        limits: BuildBudget = SENIOR_BUDGET,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        monotonic: Callable[[], float] = time.monotonic,
        effort: Effort | None = "medium",
        domain_effort: Effort | None = "low",
    ) -> None:
        self.service = service
        self.model = model
        self.queries = queries
        self.okr = okr
        self.agents = agents
        self.limits = limits
        self.clock = clock
        self.monotonic = monotonic
        self.effort = effort
        self.domain_effort = domain_effort
        self.books = BookCache(service)

    def build(
        self,
        *,
        bank: str,
        owner: str,
        question: str,
        previous: DashboardSpec | None = None,
        answers: Sequence[Answer] = (),
        may_ask: bool = True,
        progress: Progress | None = None,
        cancelled: Callable[[], bool] | None = None,
    ) -> BuildResult:
        """
        Plans and assembles a dashboard for `question` in `bank`'s app. When `previous` is given the
        question is an edit of that dashboard: its tiles can be kept, and its own question stays the
        dashboard's question. Raises `BuildError` when no model is configured, before any call. The
        seam's later arguments (CAU-2184) are accepted for compatibility: the senior analyst never asks,
        reports no progress and is not cancelled between steps.
        """
        tool_model = as_tool_model(self.model)
        if tool_model is None:
            raise BuildError(
                "No model is configured: the senior analyst needs one (MODEL_PROVIDER=databricks or ANTHROPIC_API_KEY)"
            )
        if not is_profile_key(bank):
            raise BuildError(f"Not a bank this app serves: {bank!r}")
        if not question.strip() or len(question) > MAX_QUESTION_CHARS:
            raise BuildError(f"A question is 1 to {MAX_QUESTION_CHARS} characters")
        if previous is not None and previous.profile != bank:
            raise BuildError("The dashboard being edited belongs to another bank")
        _autolog()
        with mlflow.start_span(name="dashboard_build", span_type=SpanType.AGENT) as span:
            span.set_inputs({"bank": bank, "question": question, "editing": previous is not None})
            tag_trace(bank, SENIOR, owner)
            result = self._build(tool_model, bank, question, previous)
            span.set_outputs(
                {
                    "title": result.spec.title,
                    "tiles": [t.tile_id for t in result.spec.tiles],
                    "note": result.note,
                    "cost": result.cost.model_dump(),
                }
            )
            return result

    def ask_domain(self, *, bank: str, domain: str, request: str) -> DomainAnswer:
        """One domain analyst alone, on a budget of its own: the sub-agent's face (`DomainResponsesAgent`)."""
        tool_model = as_tool_model(self.model)
        if tool_model is None:
            raise BuildError(
                "No model is configured: the domain analyst needs one (MODEL_PROVIDER=databricks or ANTHROPIC_API_KEY)"
            )
        if not is_profile_key(bank):
            raise BuildError(f"Not a bank this app serves: {bank!r}")
        _autolog()
        profile = PROFILES[bank]
        queries = self.queries.for_bank(bank)
        okr = self.okr.get(bank)
        book = self.books.get(bank)
        domains = {d.key: d for d in bank_domains(okr, self.agents.get(bank, []), queries, list(book.columns))}
        found = domains.get(domain)
        if found is None:
            raise BuildError(f"No domain {domain!r} in {bank}; its domains are {', '.join(domains)}")
        agent = DomainAgent(
            found,
            profile,
            self.service,
            tool_model,
            queries,
            bank_refs(queries, okr),
            book,
            self.clock,
            self.domain_effort,
        )
        as_of = run_as_of(self.clock(), profile.window_to)
        return agent.ask(request, as_of, Budget(self.limits, clock=self.monotonic), Facts([request]))

    def _build(self, model: ToolModel, bank: ProfileKey, question: str, previous: DashboardSpec | None) -> BuildResult:
        profile = PROFILES[bank]
        as_of = run_as_of(self.clock(), profile.window_to)
        queries = self.queries.for_bank(bank)
        okr = self.okr.get(bank)
        book = self.books.get(bank)
        domains = {d.key: d for d in bank_domains(okr, self.agents.get(bank, []), queries, list(book.columns))}
        refs = bank_refs(queries, okr)
        budget = Budget(self.limits, clock=self.monotonic)
        facts = Facts([question])
        pool: dict[str, Tile] = {t.tile_id: t for t in previous.tiles} if previous else {}
        checked: set[str] = set()
        guard = _Guard()

        def list_domains(_: dict[str, Any]) -> ToolOutcome:
            return ToolOutcome(
                compact(
                    [
                        {
                            "domain": d.key,
                            "title": d.title,
                            "objective": d.objective,
                            "key_results": {kr.key: kr.title for kr in d.key_results},
                            "queries": d.queries,
                        }
                        for d in domains.values()
                    ]
                )
            )

        def ask_domain(args: dict[str, Any]) -> ToolOutcome:
            key = str(args.get("domain", ""))
            domain = domains.get(key)
            if domain is None:
                return ToolOutcome(f"No domain {key!r}; the bank's are {', '.join(domains)}.", error=True)
            agent = DomainAgent(
                domain, profile, self.service, model, queries, refs, book, self.clock, self.domain_effort
            )
            answer = agent.ask(str(args.get("request", "")), as_of, budget, facts)
            tiles: list[Tile] = []
            for tile in answer.tiles:
                renamed = _unique_id(tile.tile_id, domain, pool)
                if renamed != tile.tile_id:
                    answer.rows[renamed] = answer.rows.pop(tile.tile_id, [])
                    tile = tile.model_copy(update={"tile_id": renamed})
                pool[tile.tile_id] = tile
                checked.add(tile.tile_id)
                tiles.append(tile)
            answer.tiles[:] = tiles
            return ToolOutcome(answer_text(answer))

        def run_sql(args: dict[str, Any]) -> ToolOutcome:
            rows = self.service.run_sql(bank, guard_sql(str(args.get("sql", ""))))
            text = preview_text(rows)
            facts.add(text)
            return ToolOutcome(text)

        def propose_dashboard(args: dict[str, Any]) -> ToolOutcome:
            return self._propose(args, bank, question, previous, as_of, refs, facts, pool, checked, guard)

        specs = [
            ToolSpec(
                name="list_domains",
                description="The bank's domains with their objective, key results and saved queries.",
                input_schema={"type": "object", "properties": {}},
            ),
            ToolSpec(
                name="ask_domain",
                description=(
                    "Ask a domain analyst for tiles that answer part of the question. It runs its own queries and "
                    "returns tiles that have run once, each with its first rows."
                ),
                input_schema={
                    "type": "object",
                    "properties": {
                        "domain": {"type": "string", "enum": list(domains)},
                        "request": {"type": "string", "description": "Exactly what the tiles should show"},
                    },
                    "required": ["domain", "request"],
                },
            ),
            ToolSpec(
                name="run_sql",
                description="Run one read-only SELECT over the bank's tables (guarded, at most 200 rows).",
                input_schema={"type": "object", "properties": {"sql": {"type": "string"}}, "required": ["sql"]},
            ),
            ToolSpec(
                name="propose_dashboard",
                description="Propose the dashboard. The engine checks and runs every tile; problems come back.",
                input_schema=schema_of(DashboardDraft),
            ),
        ]
        opening = f"The banker asks: {question}"
        if previous is not None:
            opening = (
                f'The banker is editing this dashboard (keep a tile with {{"use": tile_id}}):\n'
                f"{compact(_summary(previous))}\n\nThe banker asks: {question}"
            )
        spec, note = run_loop(
            name=SENIOR,
            model=model,
            system=self.system_prompt(profile, as_of, list(domains.values()), book.tables_text(), book.values_text()),
            opening=opening,
            specs=specs,
            tools={
                "list_domains": list_domains,
                "ask_domain": ask_domain,
                "run_sql": run_sql,
                "propose_dashboard": propose_dashboard,
            },
            finish="propose_dashboard",
            budget=budget,
            effort=self.effort,
        )
        return BuildResult(spec=spec, note=note, cost=budget.cost())

    def _propose(
        self,
        args: dict[str, Any],
        bank: ProfileKey,
        question: str,
        previous: DashboardSpec | None,
        as_of: str,
        refs: BankRefs,
        facts: Facts,
        pool: dict[str, Tile],
        checked: set[str],
        guard: _Guard,
    ) -> ToolOutcome:
        try:
            draft = DashboardDraft.model_validate(args)
        except ValidationError as err:
            return ToolOutcome(validation_text(err), error=True)
        written_at = utc_iso(self.clock())
        tiles: list[Tile] = []
        problems: list[str] = []
        for item in draft.tiles:
            if isinstance(item, TileRef):
                found = pool.get(item.use)
                if found is None:
                    problems.append(f"{item.use}: no such tile; the tiles you can use are {', '.join(pool) or 'none'}")
                    continue
                tiles.append(found.model_copy(update={"title": item.title}) if item.title else found)
            else:
                try:
                    tiles.append(item.to_tile(SENIOR, written_at, as_of))
                except ValidationError as err:
                    problems.append(f"{item.tile_id}: {validation_text(err)}")
        for tile in tiles:
            if tile.tile_id not in checked:
                problems.extend(check_tile(tile, bank, refs, self.service, as_of, self.clock, facts)[0])
        if problems:
            return ToolOutcome("Fix these and propose again:\n" + "\n".join(problems), error=True)
        inventions = title_inventions({"dashboard": draft.title, **{t.tile_id: t.title for t in tiles}}, facts)
        if inventions:
            listed = "; ".join(f"{key}: {', '.join(numbers)}" for key, numbers in inventions.items())
            if guard.retried:
                raise BuildError(f"The number guard refused the titles twice ({listed})")
            guard.retried = True
            guard.rejected = frozenset(inventions)
            return ToolOutcome(
                f"These titles carry figures that are in nothing you or the analysts read ({listed}). Rewrite them "
                "without figures, which go stale at the next refresh anyway, and propose again. This is the only retry.",
                error=True,
            )
        tiles = [
            t.model_copy(update={"provenance": t.provenance.model_copy(update={"guard_note": GUARD_NOTE})})
            if t.tile_id in guard.rejected
            else t
            for t in tiles
        ]
        try:
            spec = DashboardSpec(
                profile=bank,
                title=draft.title,
                question=previous.question if previous is not None else question,
                tiles=tiles,
                layout=draft.layout,
                context=draft.context,
                provenance=SpecProvenance(
                    written_by="agent",
                    author=SENIOR,
                    built_at=written_at,
                    model=self.model.model,
                    question_reading=draft.question_reading,
                ),
            )
        except ValidationError as err:
            return ToolOutcome(validation_text(err), error=True)
        references = check_references(spec, refs.query_parameters, refs.okr_key_results, refs.required_parameters)
        if references:
            return ToolOutcome("Fix these and propose again:\n" + "\n".join(references), error=True)
        note = draft.question_reading
        if "dashboard" in guard.rejected:
            note = f"{note} {DASHBOARD_GUARD_NOTE}"
        return ToolOutcome("Accepted.", done=True, value=(spec, note))

    def system_prompt(self, bank: BankProfile, as_of: str, domains: Sequence[Domain], tables: str, values: str) -> str:
        listed = "\n".join(f"- {d.key}: {d.title}" for d in domains)
        return f"""You are the senior analyst of {bank.bank_name}'s book ({bank.country}, {bank.currency}). A banker asked for a dashboard in plain words; you plan it, delegate to the domain analysts and assemble it. The data is synthetic and runs from {bank.window_from} to {bank.window_to}; the dashboard's data month is {as_of}, and each refresh moves it to the last closed month.

The bank's domains (ask_domain with the key; list_domains gives each one's objective, key results and saved queries):
{listed}

The book, for your own checks with run_sql:
{tables}

Known values:
{values}

Conventions:
{CONVENTIONS}

How to work:
1. Read the question: what the banker wants to see, over which months, at which level (the book, a product, customers). Decide which domain answers which part; usually one or two, never more than three.
2. ask_domain for each part, saying exactly what the tiles should show and over which months.
3. run_sql only to check something no analyst covers.
4. A dashboard answers the question and the first questions a practitioner asks next. Beside an effect, its driver: for a rate move, the bank's rate, the market's and the policy rate (interest_rates) over the same months. Beside a flow or a level, its baseline: the same months a year earlier, or the months before the event, so the reader sees what is abnormal. The key results the question touches, as tiles that show them (with okr = {{domain, key_result}} when a tile shows one exactly as the OKR defines it). Ask the analysts for these too.
5. propose_dashboard: two to six tiles, mostly the analysts' tiles by reference ({{"use": tile_id}}, with a new title when the dashboard needs one), a tile of your own only when none fits; a layout of rows of at most four tile ids, each tile placed once, KPI tiles in a row of their own; a context (purpose: the question it answers and for whom; how_to_read; caveats); question_reading: how you read the question, in one to three sentences for the banker, with any assumption (such as which month a moment in the question is) and what the data cannot show (a month it stops at, an event it does not record). If problems come back, fix them and propose again.

Titles are message titles: what the dashboard or tile shows, never a figure. The dashboard refreshes, so a figure in a title goes stale, and a title with a figure that is not in the data you read is sent back.

For a tile you write yourself:
{TILE_RULES}"""


def _unique_id(tile_id: str, domain: Domain, pool: Mapping[str, Tile]) -> str:
    """The tile's id, or one prefixed with its domain (and numbered) when another tile already has it."""
    if tile_id not in pool:
        return tile_id
    base = f"{domain.tile_prefix}_{tile_id}"[:37]
    candidate, n = base, 2
    while candidate in pool:
        candidate, n = f"{base}_{n}", n + 1
    return candidate


def _summary(spec: DashboardSpec) -> dict[str, Any]:
    return {
        "title": spec.title,
        "question": spec.question,
        "tiles": [
            {"tile_id": t.tile_id, "title": t.title, "chart": t.chart, "query_key": t.query_key, "sql": t.sql}
            for t in spec.tiles
        ],
        "layout": [row.tiles for row in spec.layout],
    }


def senior_from_banks(service: QueryService, model: ModelService, **options: Any) -> SeniorAnalyst:
    """The senior analyst over every bank this process serves (`bookdesk/banks.py`)."""
    from bookdesk.banks import banks, okr_configs, query_catalog

    catalog = query_catalog()
    return SeniorAnalyst(
        service,
        model,
        catalog,
        okr_configs(catalog),
        {key: b.agents for key, b in banks().items()},
        **options,
    )
