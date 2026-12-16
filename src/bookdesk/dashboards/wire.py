"""
The wire of `/api/dashboards` (CAU-2163): pydantic twins of `src/ui/types/dashboard-types.ts`,
camelCase on the wire. A view is built for one reader: the owner sees addresses (recipients, the
people a dashboard is shared with); a viewer of a shared dashboard sees none, only the owner's name.
The hidden `context` of a specification never leaves the server: it is the interpretation agent's.
"""

from __future__ import annotations

import re
from typing import Any, Literal

from bookdesk.api_types import GenieAnswer, Row, Wire
from bookdesk.dashboards.builder import AGENT_TITLES, AgentCost, BuildCost, BuildResult, Review
from bookdesk.dashboards.spec import BuildBudget, DashboardSpec, Tile
from bookdesk.data.sql_files import QueryCatalog
from bookdesk.state.dashboard_store import EVERYONE, Dashboard, DashboardSummary, Run, Schedule, Version

Role = Literal["owner", "viewer"]
BuilderKind = Literal["prepared", "agent", "replay"]


def display_name(address: str) -> str:
    """A person's name from their address's local part, for views a prospect may see ("ann.lee" reads "Ann Lee")."""
    local = address.split("@", 1)[0]
    words = [w for w in local.replace("_", ".").replace("-", ".").split(".") if w]
    return " ".join(w[:1].upper() + w[1:] for w in words) or "Someone"


class TileView(Wire):
    tile_id: str
    title: str
    chart: str
    query_key: str | None
    query_title: str | None  # the saved query's first comment line, as a reader names it
    sql: str  # the saved query's text, or the tile's own SELECT: always shown behind a disclosure
    parameters: dict[str, Any]  # as written; a run's result carries them resolved
    x: str | None
    y: list[str]
    series: str | None
    value: str | None
    columns: list[str]
    unit: str
    digits: int | None
    column_units: dict[str, str]
    max_rows: int
    guard_note: str | None  # the number guard's note when it rewrote the title
    written_by: str
    built_as_of: str | None


class TileResult(Wire):
    tile_id: str
    ok: bool
    rows: list[Row] = []
    row_count: int = 0
    truncated: bool = False
    error: str | None = None
    error_class: str | None = None
    parameters: dict[str, Any] = {}
    ran_at: str | None = None


class RunView(Wire):
    run_id: str
    kind: str
    as_of: str  # the data month every tile read
    started_at: str
    finished_at: str | None
    status: str
    error: str | None
    results: list[TileResult]
    interpretation: str | None
    interpretation_authored_by: str | None


class ScheduleView(Wire):
    frequency: str
    weekday: int | None
    day_of_month: int | None
    time_of_day: str
    timezone: str
    recipients: list[str] | None  # the owner's view only
    active: bool
    next_run_at: str | None
    last_run_at: str | None
    last_run_id: str | None


class BuiltBy(Wire):
    written_by: str
    author: str
    model: str | None
    built_at: str
    question_reading: str | None


class SpecView(Wire):
    title: str
    question: str
    tiles: list[TileView]
    layout: list[list[str]]
    built_by: BuiltBy


class DashboardView(Wire):
    dashboard_id: str
    title: str
    question: str
    role: Role
    owner_name: str
    current_version: int
    created_at: str
    updated_at: str
    spec: SpecView
    last_run: RunView | None
    schedule: ScheduleView | None
    shared_with: list[str] | None  # the owner's view only: addresses, without `*`
    shared_with_everyone: bool | None


class DashboardListItem(Wire):
    dashboard_id: str
    title: str
    question: str
    role: Role
    owner_name: str
    current_version: int
    updated_at: str
    last_run_at: str | None
    schedule_active: bool
    next_run_at: str | None
    shared_with: list[str]  # names, for the owner's own rows; empty for a viewer
    shared_with_everyone: bool


class VersionView(Wire):
    version: int
    written_by: str
    note: str | None
    created_at: str
    title: str
    tiles: int
    current: bool


class BuildCostView(Wire):
    tool_calls: int
    input_tokens: int
    output_tokens: int
    seconds: float
    budget_tool_calls: int
    budget_input_tokens: int
    budget_output_tokens: int


class AgentCostView(Wire):
    agent: str
    title: str  # the agent as the page names it ("SQL engineer")
    runs: int
    tool_calls: int
    input_tokens: int
    output_tokens: int
    seconds: float


class FindingView(Wire):
    owner: str
    owner_title: str
    severity: str
    text: str
    tile_id: str | None
    source: str


class ReviewView(Wire):
    """The reviewer's last verdict on the dashboard proposed, with the findings left open (CAU-2184)."""

    verdict: str  # passed | open_findings
    stopped_by: str  # pass | budget | no_progress
    summary: str
    open_findings: list[FindingView]
    send_backs: int


class Proposal(Wire):
    """The builder's last proposal in a conversation, previewed over the data but not saved."""

    spec: SpecView
    note: str
    cost: BuildCostView
    as_of: str
    results: list[TileResult]
    review: ReviewView | None = None
    rounds: int = 0
    agents: list[AgentCostView] = []
    build_id: str | None = None  # the background build that wrote it, whose status lines the page can show


class ClarifyingQuestionView(Wire):
    question: str
    default: str


class ClarificationView(Wire):
    """The team's questions instead of a dashboard: answer them, or build with their defaults."""

    note: str
    questions: list[ClarifyingQuestionView]
    build_id: str | None


class ChatAnswerView(Wire):
    """A small question answered in the chat by Ask instead of a dashboard (CAU-2210), with why the team chose it."""

    answer: GenieAnswer
    reason: str  # the interpreter's one line: why a chat answer
    seconds: float  # how long the answer took, from the question to the rows
    failed: bool  # a query ran and gave nothing to show: it failed, or the model's retry could not be read
    build_id: str | None


class ConversationMessage(Wire):
    seq: int
    role: str
    text: str
    created_at: str


class Refusal(Wire):
    """The builder's last answer when it built nothing: why, and the questions it can build."""

    error: str
    suggestions: list[str]


class ConversationView(Wire):
    conversation_id: str
    dashboard_id: str | None
    messages: list[ConversationMessage]
    proposal: Proposal | None  # the last proposal, still keepable after a change the builder refused
    refusal: Refusal | None  # set when the builder's last answer was a refusal
    clarification: ClarificationView | None = None  # set when the builder's last answer was questions
    answer: ChatAnswerView | None = None  # set when the builder's last word was a chat answer (CAU-2210)
    active_build_id: str | None = None  # a build of this conversation still running, which a reload picks up
    last_build_id: str | None = None  # its latest build, whose status lines stay readable after it ended


class BuildEventView(Wire):
    seq: int
    at: str
    agent: str
    agent_title: str
    round: int
    kind: str
    text: str


class BuildView(Wire):
    """A background build as the page polls it: where it is, what it said, what it spent against the budget."""

    build_id: str
    conversation_id: str
    dashboard_id: str | None
    status: str  # running | succeeded | clarifying | failed | cancelled
    agent: str | None
    agent_title: str | None
    round: int
    events: list[BuildEventView]
    cost: BuildCostView
    seconds: float  # elapsed since it started, or until it ended
    budget_seconds: float
    started_at: str
    finished_at: str | None
    error: str | None


class BuilderSetup(Wire):
    builder: BuilderKind
    model_configured: bool
    model: str | None
    suggestions: list[str]
    default_timezone: str
    timezones: list[str]
    me: str | None  # the address the reader's own rows carry, for their own form; None when nothing may be written


def query_title(sql: str) -> str | None:
    """A saved query's first comment line without a bank prefix: "-- Cauchy: savings outflow ..." reads
    "Savings outflow ..."; None when the file opens with no comment."""
    for line in sql.splitlines():
        text = line.strip()
        if not text:
            continue
        if not text.startswith("--") or text.startswith("-- @param"):
            return None
        words = re.sub(r"^--\s*(\w+:\s+)?", "", text).split(". ")[0].rstrip(".:")
        return (words[:1].upper() + words[1:])[:140] or None
    return None


def tile_view(tile: Tile, queries: QueryCatalog, bank: str) -> TileView:
    saved = queries.get(bank, tile.query_key) if tile.query_key else None
    sql = tile.sql if tile.sql is not None else (saved.sql.strip() if saved else "")
    e, f = tile.encoding, tile.format
    return TileView(
        tile_id=tile.tile_id,
        title=tile.title,
        chart=tile.chart,
        query_key=tile.query_key,
        query_title=query_title(saved.sql) if saved else None,
        sql=sql,
        parameters=dict(tile.parameters),
        x=e.x,
        y=list(e.y),
        series=e.series,
        value=e.value,
        columns=list(e.columns),
        unit=f.unit,
        digits=f.digits,
        column_units=dict(f.column_units),
        max_rows=tile.max_rows,
        guard_note=tile.provenance.guard_note,
        written_by=tile.provenance.written_by,
        built_as_of=tile.provenance.built_as_of,
    )


def spec_view(spec: DashboardSpec, queries: QueryCatalog) -> SpecView:
    """The specification as a reader sees it; an author who is a person reads as a name, never an address."""
    p = spec.provenance
    author = display_name(p.author) if "@" in p.author else p.author
    return SpecView(
        title=spec.title,
        question=spec.question,
        tiles=[tile_view(t, queries, spec.profile) for t in spec.tiles],
        layout=[list(row.tiles) for row in spec.layout],
        built_by=BuiltBy(
            written_by=p.written_by,
            author=author,
            model=p.model,
            built_at=p.built_at,
            question_reading=p.question_reading,
        ),
    )


def tile_results(results: list[dict[str, Any]] | None) -> list[TileResult]:
    return [TileResult.model_validate(r) for r in results or []]


def run_view(run: Run) -> RunView:
    return RunView(
        run_id=run.run_id,
        kind=run.kind,
        as_of=run.as_of,
        started_at=run.started_at,
        finished_at=run.finished_at,
        status=run.status,
        error=run.error,
        results=tile_results(run.results),
        interpretation=run.interpretation,
        interpretation_authored_by=run.interpretation_authored_by,
    )


def schedule_view(s: Schedule, owner: bool) -> ScheduleView:
    return ScheduleView(
        frequency=s.frequency,
        weekday=s.weekday,
        day_of_month=s.day_of_month,
        time_of_day=s.time_of_day,
        timezone=s.timezone,
        recipients=list(s.recipients) if owner else None,
        active=s.active,
        next_run_at=s.next_run_at if s.active else None,
        last_run_at=s.last_run_at,
        last_run_id=s.last_run_id,
    )


def dashboard_view(
    d: Dashboard,
    queries: QueryCatalog,
    last_run: Run | None,
    schedule: Schedule | None,
    shares: list[str] | None,
) -> DashboardView:
    owner = d.role == "owner"
    return DashboardView(
        dashboard_id=d.dashboard_id,
        title=d.title,
        question=d.question,
        role=d.role,
        owner_name=display_name(d.owner_email),
        current_version=d.current_version,
        created_at=d.created_at,
        updated_at=d.updated_at,
        spec=spec_view(d.spec, queries),
        last_run=run_view(last_run) if last_run else None,
        schedule=schedule_view(schedule, owner) if schedule else None,
        shared_with=[g for g in shares if g != EVERYONE] if owner and shares is not None else None,
        shared_with_everyone=(EVERYONE in shares) if owner and shares is not None else None,
    )


def list_item(s: DashboardSummary) -> DashboardListItem:
    return DashboardListItem(
        dashboard_id=s.dashboard_id,
        title=s.title,
        question=s.question,
        role=s.role,
        owner_name=display_name(s.owner_email),
        current_version=s.current_version,
        updated_at=s.updated_at,
        last_run_at=s.last_run_at,
        schedule_active=s.schedule_active,
        next_run_at=s.next_run_at,
        shared_with=[display_name(g) for g in s.shared_with if g != EVERYONE],
        shared_with_everyone=EVERYONE in s.shared_with,
    )


def version_view(v: Version, current: int) -> VersionView:
    return VersionView(
        version=v.version,
        written_by=v.written_by,
        note=v.note,
        created_at=v.created_at,
        title=v.spec.title,
        tiles=len(v.spec.tiles),
        current=v.version == current,
    )


def agent_title(agent: str | None) -> str | None:
    return AGENT_TITLES.get(agent, agent) if agent else None


def cost_view(c: BuildCost, budget: BuildBudget) -> BuildCostView:
    return BuildCostView(
        tool_calls=c.tool_calls,
        input_tokens=c.input_tokens,
        output_tokens=c.output_tokens,
        seconds=c.seconds,
        budget_tool_calls=budget.max_tool_calls,
        budget_input_tokens=budget.max_input_tokens,
        budget_output_tokens=budget.max_output_tokens,
    )


def agent_cost_views(agents: list[AgentCost]) -> list[AgentCostView]:
    return [
        AgentCostView(
            agent=a.agent,
            title=AGENT_TITLES.get(a.agent, a.agent),
            runs=a.runs,
            tool_calls=a.tool_calls,
            input_tokens=a.input_tokens,
            output_tokens=a.output_tokens,
            seconds=a.seconds,
        )
        for a in agents
    ]


def review_view(review: Review | None) -> ReviewView | None:
    if review is None:
        return None
    return ReviewView(
        verdict=review.verdict,
        stopped_by=review.stopped_by,
        summary=review.summary,
        open_findings=[
            FindingView(
                owner=f.owner,
                owner_title=AGENT_TITLES.get(f.owner, f.owner),
                severity=f.severity,
                text=f.text,
                tile_id=f.tile_id,
                source=f.source,
            )
            for f in review.open_findings
        ],
        send_backs=review.send_backs,
    )


def proposal_view(
    result: BuildResult,
    queries: QueryCatalog,
    as_of: str,
    results: list[dict[str, Any]],
    budget: BuildBudget,
    build_id: str | None = None,
) -> Proposal:
    return Proposal(
        spec=spec_view(result.spec, queries),
        note=result.note,
        cost=cost_view(result.cost, budget),
        as_of=as_of,
        results=tile_results(results),
        review=review_view(result.review),
        rounds=result.rounds,
        agents=agent_cost_views(result.agents),
        build_id=build_id,
    )
