"""
What the agents propose and how the engine turns it into a `DashboardSpec`. A draft tile is the
specification's own tile without its provenance: the engine stamps who wrote it, when and as of which
data month, adds a saved query to the queries it names, and applies every rule of `spec.py` (the SQL
guard among them). Then each tile runs once through `run_tile`, the refresh's own function, and its
rows must hold the columns its encoding names, so a proposed tile is one that renders. The number
guard checks every title against what the agents read.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError

from bookdesk.agents.senior.loop import compact
from bookdesk.dashboards.refresh import run_tile
from bookdesk.dashboards.spec import (
    MAX_ROWS_PER_TILE,
    MAX_SQL_CHARS,
    MAX_TILES,
    MONTH_CHARTS,
    ChartKind,
    DashboardContext,
    DashboardSpec,
    Encoding,
    LayoutRow,
    ParamValue,
    QueryKey,
    SpecProvenance,
    Tile,
    TileContext,
    TileFormat,
    TileId,
    TileProvenance,
    check_references,
)
from bookdesk.data.query_service import QueryService
from bookdesk.data.sql_files import SavedQuery
from bookdesk.model.guards import invented_numbers
from bookdesk.okr.schema import OkrConfig
from bookdesk.profiles import ProfileKey

Short = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=140)]
Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2_000)]
Column = Annotated[str, StringConstraints(pattern=r"^[A-Za-z_][A-Za-z0-9_]{0,62}$")]


class _Draft(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class TileDraft(_Draft):
    """A tile as an agent proposes it: everything of a `Tile` but its provenance, which the engine writes."""

    tile_id: TileId
    title: Short = Field(description="A message title: what the figure says, without figures of its own")
    chart: ChartKind
    query_key: QueryKey | None = Field(default=None, description="A saved query of the bank; or give sql")
    sql: Annotated[str, StringConstraints(min_length=1, max_length=MAX_SQL_CHARS)] | None = Field(
        default=None, description="One read-only SELECT over the bank's tables, when no saved query fits"
    )
    parameters: dict[Column, ParamValue] = Field(
        default_factory=dict, description="Values for the query's :parameters; '{as_of}' or '{as_of-N}' for months"
    )
    encoding: Encoding
    format: TileFormat
    max_rows: int = Field(default=MAX_ROWS_PER_TILE, ge=1, le=MAX_ROWS_PER_TILE)
    query_keys: list[QueryKey] = Field(
        default_factory=list, description="The saved queries the tile reads or its SQL derives from"
    )
    context: TileContext

    def to_tile(self, author: str, written_at: str, as_of: str, guard_note: str | None = None) -> Tile:
        keys = list(dict.fromkeys([*([self.query_key] if self.query_key else []), *self.query_keys]))
        return Tile(
            tile_id=self.tile_id,
            title=self.title,
            chart=self.chart,
            query_key=self.query_key,
            sql=self.sql,
            parameters=self.parameters,
            encoding=self.encoding,
            format=self.format,
            max_rows=self.max_rows,
            provenance=TileProvenance(
                written_by="agent",
                author=author,
                written_at=written_at,
                query_keys=keys,
                built_as_of=as_of,
                guard_note=guard_note,
            ),
            context=self.context,
        )


class TileRef(_Draft):
    """A tile a domain analyst proposed (or the dashboard being edited holds), used as it is or retitled."""

    use: TileId = Field(description="The tile_id of a tile ask_domain returned, or of the dashboard being edited")
    title: Short | None = Field(default=None, description="A new message title, when the tile's own does not fit")


class DashboardDraft(_Draft):
    title: Short = Field(description="A message title for the whole dashboard, without figures of its own")
    question_reading: Text = Field(
        description="One or two sentences for the user: how you read the question, and any assumption"
    )
    tiles: list[TileRef | TileDraft] = Field(min_length=1, max_length=MAX_TILES)
    layout: list[LayoutRow] = Field(min_length=1)
    context: DashboardContext


class TilesProposal(_Draft):
    note: Text = Field(description="One or two sentences for the senior analyst: what the tiles show and why")
    tiles: list[TileDraft] = Field(min_length=1, max_length=6)


def schema_of(model: type[BaseModel]) -> dict[str, Any]:
    """The JSON schema a tool takes, from the pydantic model the engine validates the call with."""
    return model.model_json_schema()


def validation_text(err: ValidationError) -> str:
    """The pydantic errors in a few lines the model can act on."""
    lines = []
    for e in err.errors()[:12]:
        where = ".".join(str(p) for p in e["loc"]) or "(the whole input)"
        lines.append(f"- {where}: {e['msg']}")
    return "The proposal does not validate:\n" + "\n".join(lines)


@dataclass
class Facts:
    """Everything the agents have read, as text: the source of every figure a title may carry."""

    parts: list[str] = field(default_factory=list)

    def add(self, text: str) -> None:
        self.parts.append(text)

    def invented(self, text: str) -> list[str]:
        return invented_numbers(text, "\n".join(self.parts))


def preview(rows: Sequence[Mapping[str, Any]], limit: int = 30) -> dict[str, Any]:
    """Rows as the model sees them: the count, the columns and the first rows."""
    head = [dict(r) for r in rows[:limit]]
    return {
        "row_count": len(rows),
        "columns": list(rows[0].keys()) if rows else [],
        "rows": head,
        "truncated": len(rows) > limit,
    }


def preview_text(rows: Sequence[Mapping[str, Any]], limit: int = 30) -> str:
    return compact(preview(rows, limit))


@dataclass(frozen=True)
class BankRefs:
    """What `check_references` needs of a bank: its queries' parameters, the required ones, its key results."""

    query_parameters: Mapping[str, Sequence[str]]
    required_parameters: Mapping[str, Sequence[str]]
    okr_key_results: Mapping[str, Sequence[str]]


def check_tile(
    tile: Tile,
    profile: ProfileKey,
    refs: BankRefs,
    service: QueryService,
    as_of: str,
    clock: Callable[[], datetime],
    facts: Facts,
) -> tuple[list[str], list[dict[str, Any]]]:
    """
    What stops the tile rendering (a reference `check_references` refuses, a failed run, no rows, a
    column the encoding names and the rows lack), and the rows it gave; the rows join the facts.
    """
    probe = DashboardSpec(
        profile=profile,
        title="probe",
        question="probe",
        tiles=[tile],
        layout=[LayoutRow(tiles=[tile.tile_id])],
        context=DashboardContext(purpose="probe", how_to_read="probe"),
        provenance=SpecProvenance(written_by="agent", author="probe", built_at="2000-01-01T00:00:00Z"),
    )
    problems = check_references(probe, refs.query_parameters, refs.okr_key_results, refs.required_parameters)
    if problems:
        return problems, []
    result = run_tile(service, profile, tile, as_of, clock)
    if not result["ok"]:
        return [f"{tile.tile_id}: the query failed: {result['error_class']}: {result['error']}"], []
    rows: list[dict[str, Any]] = result["rows"]
    facts.add(compact(rows))
    if not rows:
        return [f"{tile.tile_id}: the query returns no rows as of {as_of} with {result['parameters']}"], rows
    present = set(rows[0])
    e = tile.encoding
    wanted = [*e.y, *e.columns, *(c for c in (e.x, e.series, e.value) if c)]
    if tile.chart in MONTH_CHARTS and not e.x:
        wanted.append("month")
    missing = sorted(set(wanted) - present)
    if missing:
        return [f"{tile.tile_id}: the rows have no column {missing}; they have {sorted(present)}"], rows
    return [], rows


def title_inventions(titles: Mapping[str, str], facts: Facts) -> dict[str, list[str]]:
    """Per title (keyed by tile id, or `dashboard`), the figures that appear in nothing the agents read."""
    found = {key: facts.invented(text) for key, text in titles.items()}
    return {key: numbers for key, numbers in found.items() if numbers}


def bank_refs(queries: Mapping[str, SavedQuery], okr: OkrConfig | None) -> BankRefs:
    """The references of one bank: its saved queries (shared and its own) and its OKR configuration."""
    return BankRefs(
        query_parameters={key: [p.name for p in q.params] for key, q in queries.items()},
        required_parameters={key: [p.name for p in q.params if p.default is None] for key, q in queries.items()},
        okr_key_results={d.domain: [kr.key for kr in d.key_results] for d in (okr.domains if okr else [])},
    )
