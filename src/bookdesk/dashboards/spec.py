"""
The dashboard specification: the JSON a user's dashboard is saved as, rendered by the app's own
components (Victor, 2026-10-19), re-run by "Refresh now" and the scheduled job, and read by the
interpretation agent. The design, with the reasons, is `docs/research/dashboards-design.md`.

Every tile is one existing component (`src/ui/components/`): `kpi` (a `Kpi` in a `KpiRow`),
`month_line` / `month_bars` / `month_area` (`MonthLine`, `MonthBars`, `MonthArea`: months left to
right; an area is parts of a whole over time), `category_bars` (`CategoryBars`, horizontal) and
`table` (`RowsTable`). A tile reads either a saved query of its bank (`query_key`,
the semantic layer) or one read-only SELECT (`sql`) that the SQL guard accepts. String parameters
may hold `{as_of}` or `{as_of-N}`, the run's month and N months before it, as the OKR configuration does.

The `context` of the dashboard and of each tile is never rendered on the dashboard: it is the
building agent's explanation of what each figure is (the formula in words, the columns, the window,
the unit, the direction, how to read it, the caveats), so the interpretation agent understands the
numbers in a fresh context. Targets and thresholds are optional and only ever given by the user;
an OKR tile names its key result in the bank's `okr.yaml` instead of copying it.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Annotated, Any, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StringConstraints, model_validator

from bookdesk.model.guards import MAX_ROWS, SqlGuardError, guard_sql
from bookdesk.okr.compute import resolve_parameters
from bookdesk.profiles import PROFILE_KEYS, is_profile_key

SPEC_VERSION: Literal[1] = 1
MAX_TILES = 12
MAX_TILES_PER_ROW = 4
MAX_ROWS_PER_TILE = MAX_ROWS  # the SQL guard's row cap: what a tile shows and a run stores
MAX_SQL_CHARS = 8_000
MAX_SPEC_BYTES = 256_000
KEEP_RUNS = 30  # dashboard_runs kept per dashboard; older ones are deleted after each run


@dataclass(frozen=True)
class BuildBudget:
    """What one dashboard build may spend: tool calls, tokens and, when set, wall time (0 for none)."""

    max_tool_calls: int = 24
    max_input_tokens: int = 200_000
    max_output_tokens: int = 16_000
    max_seconds: float = 0.0


# the build's total, raised for CAU-2184's team of four from its measured builds (the slice's § Live evidence);
# CAU-2162's single senior analyst spent 12 tool calls, 116k input tokens and 68 s on its acceptance question
BUILD_BUDGET = BuildBudget(max_tool_calls=60, max_input_tokens=700_000, max_output_tokens=48_000, max_seconds=360.0)

ChartKind = Literal["kpi", "month_line", "month_bars", "month_area", "category_bars", "table"]
MONTH_CHARTS: frozenset[str] = frozenset({"month_line", "month_bars", "month_area"})
# the OKR configuration's units (bookdesk/okr/schema.py), so a tile and a key result speak one language,
# plus `text` and `month` for table columns
Unit = Literal["money", "count", "share", "points", "per_1000", "bps", "number", "text", "month"]
Direction = Literal["higher", "lower", "neither"]
WrittenBy = Literal["agent", "user"]

Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2_000)]
Short = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=140)]
Column = Annotated[str, StringConstraints(pattern=r"^[A-Za-z_][A-Za-z0-9_]{0,62}$")]
Month = Annotated[str, StringConstraints(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")]
Timestamp = Annotated[str, StringConstraints(pattern=r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d{1,6})?Z$")]
TileId = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]{0,39}$")]
QueryKey = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]{0,79}$")]
ParamValue = str | int | float | bool


def _declared_bank(value: str) -> str:
    """A bank is whatever an app folder declares (`bookdesk/profiles.py`); the specification names none itself."""
    if not is_profile_key(value):
        raise ValueError(f"not a declared bank profile: {value!r} (declared: {', '.join(PROFILE_KEYS)})")
    return value


BankKey = Annotated[str, AfterValidator(_declared_bank)]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class OkrRef(_Strict):
    """A key result in the bank's `okr.yaml`; its formula, window, unit, rule and caveats are read from there."""

    domain: Short
    key_result: Short


class Target(_Strict):
    label: Short
    value: float
    horizon: Month | None = None
    given_by: Literal["user"]


class Thresholds(_Strict):
    """The OKR configuration's threshold rule, for a user-built tile: at or better is on track, at or worse breached."""

    on_track_at: float
    breached_at: float
    given_by: Literal["user"]


class TileContext(_Strict):
    okr: OkrRef | None = None
    computed: Text | None = None  # the formula in words
    columns: list[Column] = Field(default_factory=list)  # the columns it reads
    window: Text | None = None  # the months it covers, as a reader would say it
    unit: Text | None = None  # the unit in words (the bank's currency, a share of balances, ...)
    direction: Direction | None = None
    how_to_read: Text | None = None
    caveats: list[Text] = Field(default_factory=list)
    targets: list[Target] = Field(default_factory=list)
    thresholds: Thresholds | None = None

    @model_validator(mode="after")
    def _one_source(self) -> TileContext:
        written = {
            "computed": self.computed,
            "columns": self.columns,
            "window": self.window,
            "unit": self.unit,
            "direction": self.direction,
            "how_to_read": self.how_to_read,
            "caveats": self.caveats,
            "targets": self.targets,
            "thresholds": self.thresholds,
        }
        if self.okr is not None:
            copied = sorted(k for k, v in written.items() if v)
            if copied:
                raise ValueError(
                    f"an OKR tile's context comes from the bank's okr.yaml and is not copied: drop {copied}"
                )
            return self
        missing = sorted(
            k for k in ("computed", "columns", "window", "unit", "direction", "how_to_read") if not written[k]
        )
        if missing:
            raise ValueError(f"the context must say how the figure is computed and read: missing {missing}")
        return self


class DashboardContext(_Strict):
    purpose: Text  # the question it answers, for whom
    how_to_read: Text
    caveats: list[Text] = Field(default_factory=list)


class Encoding(_Strict):
    x: Column | None = None  # month charts: the month column (default `month`); category bars: the category
    y: list[Column] = Field(default_factory=list)  # the value columns (one when `series` pivots)
    series: Column | None = None  # long rows pivoted into one series per value of this column
    value: Column | None = None  # kpi: the column whose last row is the figure
    columns: list[Column] = Field(default_factory=list)  # table: the columns shown, in order (all when empty)


class TileFormat(_Strict):
    unit: Unit
    digits: int | None = Field(default=None, ge=0, le=4)
    column_units: dict[Column, Unit] = Field(default_factory=dict)  # table columns that differ from `unit`


class TileProvenance(_Strict):
    written_by: WrittenBy
    author: Short  # the agent's key or the user's address
    written_at: Timestamp
    query_keys: list[QueryKey] = Field(default_factory=list)  # the saved queries the tile reads or derives from
    built_as_of: Month | None = None  # the data month the tile was built against
    guard_note: Text | None = None  # the number guard's note when it rewrote the title (CAU-2163 shows it)


class Tile(_Strict):
    tile_id: TileId
    title: Short  # a message title: what the figure says, not what it is
    chart: ChartKind
    query_key: QueryKey | None = None
    sql: Annotated[str, StringConstraints(min_length=1, max_length=MAX_SQL_CHARS)] | None = None
    parameters: dict[Column, ParamValue] = Field(default_factory=dict)
    encoding: Encoding
    format: TileFormat
    max_rows: int = Field(default=MAX_ROWS_PER_TILE, ge=1, le=MAX_ROWS_PER_TILE)
    provenance: TileProvenance
    context: TileContext

    @model_validator(mode="after")
    def _rules(self) -> Tile:
        if (self.query_key is None) == (self.sql is None):
            raise ValueError("a tile reads exactly one of query_key or sql")
        if self.sql is not None:
            try:
                guard_sql(self.sql, self.max_rows)
            except SqlGuardError as err:
                raise ValueError(f"the SQL guard refuses this tile: {err}") from err
        if self.query_key is not None and self.query_key not in self.provenance.query_keys:
            raise ValueError("provenance.query_keys must name the saved query the tile reads")
        e = self.encoding
        if self.chart in MONTH_CHARTS or self.chart == "category_bars":
            if not e.y:
                raise ValueError(f"a {self.chart} tile needs encoding.y")
            if e.series and len(e.y) != 1:
                raise ValueError("a tile pivoted by series has exactly one y column")
            if self.chart == "category_bars" and (not e.x or len(e.y) != 1 or e.series):
                raise ValueError("a category_bars tile has one x (the category) and one y")
        if self.chart == "kpi" and not e.value:
            raise ValueError("a kpi tile needs encoding.value")
        if self.chart != "kpi" and e.value:
            raise ValueError("encoding.value belongs to a kpi tile")
        if self.chart != "table" and e.columns:
            raise ValueError("encoding.columns belongs to a table tile")
        return self

    def resolved_parameters(self, as_of: str) -> dict[str, Any]:
        return resolve_parameters(self.parameters, as_of)


class LayoutRow(_Strict):
    tiles: list[TileId] = Field(min_length=1, max_length=MAX_TILES_PER_ROW)


class SpecProvenance(_Strict):
    written_by: WrittenBy
    author: Short
    built_at: Timestamp
    model: Short | None = None
    question_reading: Text | None = None  # the agent's short note on how it read the question


class DashboardSpec(_Strict):
    spec_version: Literal[1] = SPEC_VERSION
    profile: BankKey  # the app it was built in; one bank's app never shows another's dashboard
    title: Short
    question: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
    tiles: list[Tile] = Field(min_length=1, max_length=MAX_TILES)
    layout: list[LayoutRow] = Field(min_length=1)
    context: DashboardContext
    provenance: SpecProvenance

    @model_validator(mode="after")
    def _layout(self) -> DashboardSpec:
        ids = [t.tile_id for t in self.tiles]
        if len(set(ids)) != len(ids):
            raise ValueError("tile_id values must be unique")
        placed = [tid for row in self.layout for tid in row.tiles]
        if sorted(placed) != sorted(ids):
            raise ValueError("the layout places every tile exactly once")
        charts = {t.tile_id: t.chart for t in self.tiles}
        for row in self.layout:
            kinds = {charts[tid] == "kpi" for tid in row.tiles}
            if len(kinds) > 1:
                raise ValueError("kpi tiles share a row only with kpi tiles (a KpiRow)")
        if len(canonical_json(self).encode("utf-8")) > MAX_SPEC_BYTES:
            raise ValueError(f"the specification is larger than {MAX_SPEC_BYTES} bytes")
        return self

    def tile(self, tile_id: str) -> Tile:
        for t in self.tiles:
            if t.tile_id == tile_id:
                return t
        raise KeyError(tile_id)


def canonical_json(spec: DashboardSpec) -> str:
    """The stored form: sorted keys, no spaces, so the same specification always hashes the same."""
    return json.dumps(spec.model_dump(mode="json"), ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def spec_hash(spec: DashboardSpec) -> str:
    return hashlib.sha256(canonical_json(spec).encode("utf-8")).hexdigest()


def parse_spec(data: str | bytes | Mapping[str, Any]) -> DashboardSpec:
    if isinstance(data, str | bytes):
        return DashboardSpec.model_validate_json(data)
    return DashboardSpec.model_validate(dict(data))


_PARAM = re.compile(r"(?<!:):([A-Za-z_][A-Za-z0-9_]*)")


def check_references(
    spec: DashboardSpec,
    query_parameters: Mapping[str, Iterable[str]],
    okr_key_results: Mapping[str, Iterable[str]],
    required_parameters: Mapping[str, Iterable[str]] | None = None,
) -> list[str]:
    """
    What the schema cannot see alone: every saved query exists and takes the parameters given, an
    ad-hoc SQL tile's `:name` parameters are all supplied, every OKR reference exists in the bank's
    configuration. `query_parameters` maps a query key to its parameter names; `okr_key_results`
    maps a domain to its key-result keys; `required_parameters` maps a query key to the parameters it
    has no default for, which the tile must then give. Returns the problems, empty when there are none.
    """
    problems: list[str] = []
    for t in spec.tiles:
        if t.query_key is not None:
            if t.query_key not in query_parameters:
                problems.append(f"{t.tile_id}: no saved query {t.query_key}")
            else:
                unknown = sorted(set(t.parameters) - set(query_parameters[t.query_key]))
                if unknown:
                    problems.append(f"{t.tile_id}: {t.query_key} takes no parameter {unknown}")
                absent = sorted(set((required_parameters or {}).get(t.query_key, ())) - set(t.parameters))
                if absent:
                    problems.append(f"{t.tile_id}: {t.query_key} needs the parameters {absent}")
        if t.sql is not None:
            needed = set(_PARAM.findall(re.sub(r"'(?:[^']|'')*'", "''", t.sql)))
            missing = sorted(needed - set(t.parameters))
            if missing:
                problems.append(f"{t.tile_id}: the SQL uses parameters it is not given: {missing}")
        for key in t.provenance.query_keys:
            if key not in query_parameters:
                problems.append(f"{t.tile_id}: provenance names no saved query {key}")
        ref = t.context.okr
        if ref is not None and ref.key_result not in set(okr_key_results.get(ref.domain, ())):
            problems.append(
                f"{t.tile_id}: no key result {ref.domain}/{ref.key_result} in src/apps/{spec.profile}/okr.yaml"
            )
    return problems
