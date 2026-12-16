"""
Prepared dashboards: the questions a bank's app folder answers without a model (`dashboards.py`
beside its `ask.py`), each a set of tiles over the bank's saved queries. The fixture builder
(`fixture_builder.py`) turns one into a `DashboardSpec` when the user asks its question; the empty
state of My dashboards offers them as the suggested questions. The engine names no bank: what a
bank prepares is its folder's to say.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from bookdesk.dashboards.spec import (
    MAX_ROWS_PER_TILE,
    ChartKind,
    DashboardContext,
    Encoding,
    ParamValue,
    TileContext,
    TileFormat,
)


@dataclass(frozen=True)
class PreparedTile:
    """A tile without its provenance, which the builder writes when it assembles the dashboard."""

    tile_id: str
    title: str
    chart: ChartKind
    query_key: str
    encoding: Encoding
    format: TileFormat
    context: TileContext
    parameters: dict[str, ParamValue] = field(default_factory=dict)
    max_rows: int = MAX_ROWS_PER_TILE


@dataclass(frozen=True)
class PreparedDashboard:
    question: str  # the suggested question, as the empty state shows it
    keywords: list[str]  # matched against the user's words, as the curated Ask questions are
    title: str  # the dashboard's message title
    reading: str  # how the builder read the question: the note the conversation shows
    context: DashboardContext
    tiles: list[PreparedTile]
    layout: list[list[str]]  # rows of tile ids
