"""
Wire types shared with the client; `src/ui/types/api-types.ts` is the contract and these are its
pydantic twins (camelCase on the wire, snake_case in Python). SQL results are plain rows.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel

Row = dict[str, Any]
Severity = Literal["info", "watch", "act"]
FindingStatus = Literal["new", "acknowledged", "dismissed"]
Source = Literal["duckdb", "databricks"]


class Wire(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, serialize_by_alias=True)


class QueryResponse(Wire):
    query_key: str
    rows: list[Row]
    row_count: int
    source: Source
    elapsed_ms: int


class FindingEvidence(Wire):
    label: str
    value: str


class FindingResolution(Wire):
    """The agent's own word that a thread's condition no longer holds (CAU-2195)."""

    # the first run that found the condition cleared, and the latest run that still did (its figures below)
    since_month: str
    as_of_month: str
    # the figure that cleared it, and the rule's other figures the sentence quotes
    figure: FindingEvidence
    evidence: list[FindingEvidence]
    sentence: str
    resolved_at: str


class Finding(Wire):
    """One output of one agent run: what happened, why, what to do, and the SQL that proves it."""

    finding_id: str
    profile: str
    agent_key: str
    agent_name: str
    severity: Severity
    title: str
    explanation: str
    proposal: str
    evidence: list[FindingEvidence]
    rows: list[Row]
    query_keys: list[str]
    detected_at: str
    as_of_month: str | None
    status: FindingStatus
    report_path: str | None
    # who wrote the explanation and proposal: "rules", or the model that rewrote them from the figures
    authored_by: str
    # what the finding is about within its agent (a product, a cohort); runs on one subject thread together
    thread_key: str
    # set on a thread's latest finding when a later run of its agent saw the condition cleared
    resolution: FindingResolution | None = None


class AgentInfo(Wire):
    key: str
    name: str
    purpose: str
    schedule: str
    profiles: list[str]
    query_keys: list[str]


class AgentRunResult(Wire):
    agent_key: str
    profile: str
    started_at: str
    elapsed_ms: int
    findings: list[Finding]
    error: str | None = None
    # the threads this run resolved: each thread's latest finding, its resolution set (CAU-2195)
    resolved: list[Finding] = Field(default_factory=list)


class GenieAnswer(Wire):
    question: str
    sql: str
    summary: str
    rows: list[Row]
    provider: Literal["curated-local", "model", "genie"]
    model: str | None
    matched_question: str | None
    note: str | None
    suggestions: list[str]


# The page the user asks from (CAU-2215): caps in characters, a breach refused with 400 by `POST /api/genie/ask`;
# `src/ui/types/api-types.ts` clips to the same caps (`PAGE_CONTEXT_CAPS`), so a long page never breaches them.
PAGE_PANELS_MAX = 16


class PagePanel(Wire):
    """One panel of the page: its message title, its subject line and the saved query its figures came from."""

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, serialize_by_alias=True, extra="forbid")

    message: str = Field(min_length=1, max_length=300)
    subject: str | None = Field(default=None, max_length=400)
    source: str = Field(max_length=64, pattern=r"^[a-z][a-z0-9_]*$")


class PageContext(Wire):
    """What the page shows (CAU-2215): the context of a question asked from the Ask panel; text for the prompts,
    never SQL, and never evidence for the number guard."""

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, serialize_by_alias=True, extra="forbid")

    path: str = Field(max_length=120, pattern=r"^/[A-Za-z0-9_./:%-]*$")
    title: str = Field(min_length=1, max_length=80)
    question: str | None = Field(default=None, max_length=300)
    as_of: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}$")
    panels: list[PagePanel] = Field(default_factory=list, max_length=PAGE_PANELS_MAX)


class NumberGuard(Wire):
    """Whether every figure in an answer's summary is in its rows (bookdesk/model/guards.py), and those that are not."""

    passed: bool
    invented: list[str]
    # figures the summary quotes from the page it was asked on, not from its rows (CAU-2219); they do not fail it
    from_page: list[str] = []


CatalogStatus = Literal["inside", "outside", "unknown"]


class CatalogCheck(Wire):
    """Which catalogs an answer's SQL reads (bookdesk/genie/checks.py): `outside` is "outside this bank's data"."""

    status: CatalogStatus
    bank_catalog: str
    catalogs: list[str]
    outside: list[str]
    # tables named without a catalog where none is implied (Genie One's SQL); `unknown` when any is left
    unresolved: list[str]


Answerer = Literal["book_desk", "genie_one"]
# running: Genie One is still thinking (poll `GET /api/genie/answers/{id}`); answered: a reply to show; failed: an
# error, said in `reason`; timeout: no reply within the deadline; login_required: Genie One asked the user to sign
# in again (MCP -32042); unavailable: no user's token to ask with
AnswerStatus = Literal["running", "answered", "failed", "timeout", "login_required", "unavailable"]


class ComparedSide(Wire):
    """One answerer's answer to the compared question (CAU-2218): what CAU-2219's panel shows in each column."""

    answerer: Answerer
    status: AnswerStatus
    reason: str | None
    summary: str
    sql: str
    rows: list[Row]
    # the time it took; while running, the time so far
    seconds: float
    # null only while running: there is nothing to check yet
    number_guard: NumberGuard | None
    catalog_check: CatalogCheck | None
    # Genie One's link back into the workspace, when it gave one
    deep_link: str | None = None
    # the time is the one measured when this answer was recorded live (the laptop's replay, CAU-2219)
    recorded: bool = False
    # the answer rests on a query whose SQL Genie One did not return, so its catalog is not checked (CAU-2219)
    answer_sql_missing: bool = False


class Comparison(Wire):
    # the parent trace both answers are spans of; the vote's key (null when tracing is off)
    trace_id: str | None
    # how the question went to Genie One: with the bank's preamble, or as the user wrote it
    genie_mode: Literal["preamble", "plain"]
    book_desk: ComparedSide
    # Genie One's side as the first response leaves it: running, or already ended without an answer (no token)
    genie: ComparedSide
    # the key of `GET /api/genie/answers/{id}`, which gives Genie One's side until it ends
    genie_answer_id: str


class GenieAnswerState(ComparedSide):
    """`GET /api/genie/answers/{id}`: Genie One's side of a comparison, running until it ends (CAU-2218)."""

    genie_answer_id: str
    trace_id: str | None


class ComparedAnswer(GenieAnswer):
    """`POST /api/genie/ask` with the bank's comparison on: today's answer, unchanged, plus both sides."""

    comparison: Comparison


# The steps of one Ask while it runs (CAU-2224), in their order: reading the question, the SQL written and guarded, the
# query running, its rows, the summary being written and checked, then the answer (or the error that ended it). A
# query that failed or was refused is written again: `reading` again (with the reason), then `sql` and `running`.
AskStep = Literal["reading", "sql", "running", "rows", "summarising", "answer", "error"]


class AskStepEvent(Wire):
    """One step of a running Ask; null where it carries nothing. Only `answer` carries a summary, after its guard."""

    step: AskStep
    # seconds since the Ask started
    seconds: float
    # `sql`: the guarded SQL and the model's reading of the question
    sql: str | None = None
    note: str | None = None
    # `rows`: what the query returned, and how many
    rows: list[Row] | None = None
    row_count: int | None = None
    # `answer`: what `POST /api/genie/ask` returns for the same question, byte for byte the same model
    answer: ComparedAnswer | GenieAnswer | None = None
    # `error`: why the Ask ended without an answer, in words for the user; on a later `reading`, why the query failed
    # and is being written again
    error: str | None = None


class AskRunState(Wire):
    """`POST /api/genie/asks` (202) and `GET /api/genie/asks/{id}`: the steps so far of the panel's Ask (CAU-2224)."""

    ask_id: str
    status: Literal["running", "answered", "failed"]
    steps: list[AskStepEvent]


VoteChoice = Literal["Book Desk", "Genie", "Same"]


class VoteRecorded(Wire):
    trace_id: str
    choice: VoteChoice


class ModelInfo(Wire):
    provider: Literal["anthropic", "databricks", "none"]
    model: str


class IdentityInfo(Wire):
    """The identity the app sees on this request: the forwarded user, and whether their token came with it."""

    email: str | None
    user: str | None
    on_behalf_of: bool


class Health(Wire):
    ok: bool
    queries: int
    source: Source
    profile: str | None
    model: ModelInfo
    identity: IdentityInfo
    # the laptop replays recorded Ask answers for their questions (`ASK_REPLAY`, CAU-2215); never on Databricks
    ask_replay: bool = False


class WhoAmI(Wire):
    user: str
    email: str
    execution_identity: str
    source: Literal["local", "databricks"]
