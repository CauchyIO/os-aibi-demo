"""
What the team's agents hand each other, as the engine validates it: the interpreter's brief (or its
clarifying questions), the SQL engineer's one query per metric, the designer's specification draft. The
types reuse the specification's own (`bookdesk/dashboards/spec.py`), so what an agent proposes is what a
`DashboardSpec` accepts.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from bookdesk.dashboards.builder import ClarifyingQuestion
from bookdesk.dashboards.spec import (
    MAX_ROWS_PER_TILE,
    MAX_SQL_CHARS,
    ChartKind,
    DashboardContext,
    Encoding,
    LayoutRow,
    OkrRef,
    ParamValue,
    QueryKey,
    TileContext,
    TileFormat,
    TileId,
    Unit,
)

Short = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=140)]
Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2_000)]
Column = Annotated[str, StringConstraints(pattern=r"^[A-Za-z_][A-Za-z0-9_]{0,62}$")]
MetricKey = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]{0,39}$")]
Grain = Literal["month", "category", "snapshot", "list"]
Form = Literal["answer", "dashboard"]
MAX_METRICS = 8
MAX_QUESTIONS = 3


class _Draft(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Metric(_Draft):
    key: MetricKey = Field(description="A short snake_case id for the metric, used by the other agents")
    name: Short = Field(description="The metric as the banker would name it")
    definition: Text = Field(description="How it is computed, in words: numerator, denominator, filters")
    window: Short = Field(description="The months it covers, as a reader would say it")
    unit: Unit = Field(
        description="money, count, share (0.123 is 12.3%), points (1.5 is 1.5%), per_1000, bps, number, text, month"
    )
    grain: Grain = Field(
        description="month: one value (or one per series) per month; category: one value per category; "
        "snapshot: one figure; list: rows such as customers"
    )
    comparison: Short | None = Field(
        default=None, description="What it is read against: a year earlier, the months before an event, the market"
    )
    okr: OkrRef | None = Field(default=None, description="The bank's key result it is, when it is one exactly")
    saved_query: QueryKey | None = Field(default=None, description="The bank's saved query that answers it, if any")


class Brief(_Draft):
    # the answer's form leads the brief, so it is decided first (CAU-2210); a brief recorded before it has none
    # and reads as a dashboard
    form: Form = Field(
        default="dashboard",
        description="answer: one figure, one short list or one short table answers the question, in the chat; "
        "dashboard: it needs several views, a trend with its drivers, or a page to keep and schedule",
    )
    form_reason: Short | None = Field(default=None, description="One line for the banker: why this form")
    purpose: Text = Field(description="The question the dashboard answers")
    audience: Short = Field(description="Who reads it")
    decision: Text = Field(description="The decision it supports")
    reading: Text = Field(
        description="For the banker, in one to three sentences: how you read the question, the assumptions "
        "(such as which month a moment is), what the data cannot show"
    )
    metrics: list[Metric] = Field(min_length=1, max_length=MAX_METRICS)
    assumptions: list[Short] = Field(default_factory=list)


class QuestionsDraft(_Draft):
    questions: list[ClarifyingQuestion] = Field(min_length=1, max_length=MAX_QUESTIONS)
    note: Short = Field(description="One sentence for the banker: why you ask before building")


class MetricQueryDraft(_Draft):
    metric: MetricKey
    query_key: QueryKey | None = Field(default=None, description="A saved query of the bank; or give sql")
    sql: Annotated[str, StringConstraints(min_length=1, max_length=MAX_SQL_CHARS)] | None = Field(
        default=None, description="One read-only SELECT over the bank's tables, when no saved query fits"
    )
    parameters: dict[Column, ParamValue] = Field(
        default_factory=dict, description="Values for the query's :parameters; '{as_of}' or '{as_of-N}' for months"
    )
    query_keys: list[QueryKey] = Field(
        default_factory=list, description="The saved queries it reads or its SQL derives from"
    )
    columns: list[Column] = Field(
        min_length=1, description="The columns its rows promise: the month, category or series first, then values"
    )
    value_columns: list[Column] = Field(
        min_length=1, description="The columns holding the metric's values, which are never null"
    )
    column_units: dict[Column, Unit] = Field(
        default_factory=dict,
        description="The unit of each value column whose unit is not the metric's (a count of movers beside an amount)",
    )


class QueriesDraft(_Draft):
    queries: list[MetricQueryDraft] = Field(min_length=1, max_length=MAX_METRICS)


class DesignTile(_Draft):
    tile_id: TileId
    metric: MetricKey = Field(description="The brief's metric this tile shows, read through its query")
    title: Short = Field(description="A message title: what the figure says, without figures of its own")
    chart: ChartKind
    encoding: Encoding
    format: TileFormat
    max_rows: int = Field(default=MAX_ROWS_PER_TILE, ge=1, le=MAX_ROWS_PER_TILE)
    context: TileContext
    limit_reason: Short | None = Field(
        default=None, description="Only when the chart must break a limit (one point, more than 12 categories): why"
    )


class DesignDraft(_Draft):
    title: Short = Field(description="A message title for the whole dashboard, without figures of its own")
    tiles: list[DesignTile] = Field(min_length=1, max_length=MAX_METRICS + 2)
    layout: list[LayoutRow] = Field(min_length=1)
    context: DashboardContext


@dataclass
class MetricQuery:
    """A metric's query as the SQL engineer submitted it, with the rows it gave and its own checks."""

    draft: MetricQueryDraft
    rows: list[dict[str, Any]]
    row_count: int
    checks: list[str] = field(default_factory=list)  # what the engineer's own checks warned of

    @property
    def saved(self) -> bool:
        return self.draft.query_key is not None

    def unit_of(self, column: str, metric_unit: str) -> str:
        """A value column's unit: the one the engineer gave it, else the metric's."""
        return self.draft.column_units.get(column, metric_unit)


def schema_of(model: type[BaseModel]) -> dict[str, Any]:
    return model.model_json_schema()
