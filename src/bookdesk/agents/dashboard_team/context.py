"""
What every agent of the team knows about the bank and the build, read once per build from the bank's own
declarations (CAU-2162's domain knowledge): its profile, saved queries, OKR domains with their key results
and queries, the book's tables and values, and the data month. `emit` carries the status lines the page
shows; `run_tile` is the refresh's own function, so a query runs here as it will at every refresh.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from bookdesk.agents.dashboard_team.brief import MetricQueryDraft
from bookdesk.agents.senior.book import BookNotes
from bookdesk.agents.senior.domains import Domain, describe_query
from bookdesk.agents.senior.drafts import BankRefs, Facts
from bookdesk.dashboards.builder import BuildCancelledError, BuildEvent
from bookdesk.dashboards.refresh import run_tile
from bookdesk.dashboards.spec import (
    MAX_ROWS_PER_TILE,
    Encoding,
    Tile,
    TileContext,
    TileFormat,
    TileProvenance,
)
from bookdesk.data.query_service import QueryService
from bookdesk.data.sql_files import SavedQuery
from bookdesk.model.tool_use import ToolModel
from bookdesk.okr.schema import OkrConfig
from bookdesk.profiles import BankProfile, ProfileKey

TEAM_AUTHOR = "dashboard_team"


class BuildQueryCache:
    """
    The query service for one build: a statement the build already ran (the same saved query or SQL with the
    same parameters) answers from the first run, so a round that changes only the design does not run the
    warehouse again. It lives as long as the build; the next build reads the data afresh.
    """

    def __init__(self, inner: QueryService) -> None:
        self.inner = inner
        self._rows: dict[str, list[Any]] = {}

    @property
    def source(self) -> Any:
        return self.inner.source

    def _key(self, kind: str, what: str, parameters: Mapping[str, Any] | None) -> str:
        return json.dumps([kind, what, sorted((parameters or {}).items())], default=str)

    def run_query(self, profile: ProfileKey, query_key: str, parameters: dict[str, Any] | None = None) -> list[Any]:
        key = self._key("query", query_key, parameters)
        if key not in self._rows:
            self._rows[key] = self.inner.run_query(profile, query_key, parameters)
        return list(self._rows[key])

    def run_sql(self, profile: ProfileKey, sql: str, parameters: dict[str, Any] | None = None) -> list[Any]:
        key = self._key("sql", sql, parameters)
        if key not in self._rows:
            self._rows[key] = self.inner.run_sql(profile, sql, parameters)
        return list(self._rows[key])

    def close(self) -> None:  # the app's service outlives the build
        return None


WHOLE = 36  # a series up to three years of months is read whole, so a title is judged on every month
WHOLE_ROWS = 300  # several series over those months (the palette has 7 colours a chart) are read whole too
_MONTH = re.compile(r"^\d{4}-\d{2}$")


def distinct_months(rows: Sequence[Mapping[str, Any]]) -> int:
    """How many months a result spans: the distinct `YYYY-MM` values of its month column (0 without one)."""
    best = 0
    for column in rows[0].keys() if rows else []:
        values = {str(r.get(column)) for r in rows}
        if all(_MONTH.match(v) for v in values):
            best = max(best, len(values))
    return best


def ends(rows: Sequence[Mapping[str, Any]], each: int = 6) -> dict[str, Any]:
    """Rows as the designer and the reviewer read them: every row of a short result, and of any result of up to
    36 distinct months (series side by side), else the count, the columns, the first and the last rows, so a title
    about the latest months is judged on the latest months."""
    if len(rows) <= WHOLE or (len(rows) <= WHOLE_ROWS and 0 < distinct_months(rows) <= WHOLE):
        return {
            "row_count": len(rows),
            "columns": list(rows[0].keys()) if rows else [],
            "rows": [dict(r) for r in rows],
        }
    head = [dict(r) for r in rows[:each]]
    tail = [dict(r) for r in rows[max(each, len(rows) - each) :]]
    return {
        "row_count": len(rows),
        "columns": list(rows[0].keys()) if rows else [],
        "first_rows": head,
        "last_rows": tail,
    }


@dataclass
class TeamContext:
    profile: BankProfile
    service: QueryService
    model: ToolModel
    queries: Mapping[str, SavedQuery]
    okr: OkrConfig | None
    domains: list[Domain]
    book: BookNotes
    refs: BankRefs
    as_of: str
    clock: Callable[[], datetime]
    facts: Facts
    emit: Callable[[BuildEvent], None]
    stop: Callable[[], bool] = lambda: False  # true once the user cancelled the build
    arrivals: dict[str, str] = field(default_factory=dict)  # an acquired book's origin -> the month it arrived

    @property
    def bank(self) -> ProfileKey:
        return self.profile.key

    def check_cancelled(self) -> None:
        """Between two pieces of engine work (a tile's run): a cancelled build stops here."""
        if self.stop():
            raise BuildCancelledError("The build was cancelled")

    def arrivals_text(self) -> str:
        if not self.arrivals:
            return ""
        books = "; ".join(f"{o} from {m}" for o, m in sorted(self.arrivals.items(), key=lambda kv: kv[1]))
        return f"The acquired books (origin values) and the month each arrived in the data: {books}."

    def saved_queries_text(self) -> str:
        """Every saved query of the bank in one line each: its key, what it returns, its parameters."""
        return "\n".join(f"- {describe_query(q)}" for q in self.queries.values())

    def domains_text(self) -> str:
        lines: list[str] = []
        for d in self.domains:
            lines.append(f"- {d.key}: {d.title}. Objective: {d.objective}")
            for kr in d.key_results:
                lines.append(
                    f"  - key result {d.key}/{kr.key} “{kr.title}” ({kr.unit}, {kr.direction} is better), "
                    f"query {kr.formula.query}"
                )
        return "\n".join(lines)

    def probe_tile(self, tile_id: str, q: MetricQueryDraft) -> Tile:
        """The metric's query as a table tile, so it runs through `run_tile` exactly as a refresh runs it."""
        keys = list(dict.fromkeys([*([q.query_key] if q.query_key else []), *q.query_keys]))
        return Tile(
            tile_id=tile_id,
            title="probe",
            chart="table",
            query_key=q.query_key,
            sql=q.sql,
            parameters=q.parameters,
            encoding=Encoding(columns=list(q.columns)),
            format=TileFormat(unit="number"),
            max_rows=MAX_ROWS_PER_TILE,
            provenance=TileProvenance(
                written_by="agent", author=TEAM_AUTHOR, written_at="2000-01-01T00:00:00Z", query_keys=keys
            ),
            context=TileContext(
                computed="probe",
                columns=list(q.columns),
                window="probe",
                unit="probe",
                direction="neither",
                how_to_read="probe",
            ),
        )

    def run(self, tile: Tile) -> dict[str, Any]:
        return run_tile(self.service, self.bank, tile, self.as_of, self.clock)


ACQUIRED = "acquired:"


def read_arrivals(service: QueryService, profile: ProfileKey, book: BookNotes) -> dict[str, str]:
    """
    The month each acquired book (an `origin` value starting `acquired:`) first appears, from every table of the
    book with an `origin` and a `month` column; nothing is read when the book's values hold no acquired origin.
    """
    acquired = any(v.startswith(ACQUIRED) for (_, c), vs in book.values.items() if c == "origin" for v in vs)
    tables = [t for t, cols in book.columns.items() if {"origin", "month"} <= {c for c, _ in cols}]
    if not acquired or not tables:
        return {}
    union = " UNION ALL ".join(
        f"SELECT origin, MIN(month) AS first_month FROM {t} WHERE origin LIKE '{ACQUIRED}%' GROUP BY origin"
        for t in tables
    )
    out: dict[str, str] = {}
    for r in service.run_sql(
        profile, f"SELECT origin, MIN(first_month) AS first_month FROM ({union}) AS a GROUP BY origin"
    ):
        if r.get("origin") and r.get("first_month"):
            out[str(r["origin"])] = str(r["first_month"])[:7]
    return out
