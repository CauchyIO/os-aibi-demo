"""
The dashboard builder without a model: the `DashboardBuilder` of the pages (CAU-2163) until the
senior agent (CAU-2162) takes the slot in the app context. It matches the user's question against
the questions the bank's app folder prepared (`dashboards.py`), assembles that dashboard's tiles over
the bank's saved queries into a `DashboardSpec`, checks it against the queries and the OKR
configuration, and says in its note that no model built it. Any other question is a `NoBuildError`
naming the questions it knows, which the conversation shows as its error state. It spends nothing:
no tool call, no token.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime
from typing import Any

from bookdesk.dashboards.builder import Answer, BuildCost, BuildEvent, BuildResult, Progress
from bookdesk.dashboards.prepared import PreparedDashboard
from bookdesk.dashboards.schedule import utc_iso
from bookdesk.dashboards.spec import (
    DashboardSpec,
    LayoutRow,
    SpecProvenance,
    Tile,
    TileProvenance,
    check_references,
)
from bookdesk.data.sql_files import QueryCatalog
from bookdesk.genie.curated_genie import tokens
from bookdesk.okr.load import OkrConfigs
from bookdesk.profiles import PROFILES

AUTHOR = "prepared-dashboards"  # the provenance of what this builder writes: no agent, no model
WORDS = {1: "one", 2: "two", 3: "three", 4: "four", 5: "five"}
MATCH_AT = 0.3  # the share of a prepared question's keywords the user's words must hold, as the curated Ask


class NoBuildError(Exception):
    """The question is not one this builder can build; `suggestions` are the ones it can."""

    def __init__(self, message: str, suggestions: list[str]) -> None:
        super().__init__(message)
        self.suggestions = suggestions


def match_prepared(prepared: Sequence[PreparedDashboard], question: str) -> PreparedDashboard | None:
    """The prepared dashboard whose question this is, or whose keywords the question holds best."""
    wanted = question.strip().lower()
    for p in prepared:
        if p.question.lower() == wanted:
            return p
    words = set(tokens(question))
    best: tuple[PreparedDashboard, float] | None = None
    for p in prepared:
        score = sum(1 for k in p.keywords if k in words) / max(len(p.keywords), 1)
        if best is None or score > best[1]:
            best = (p, score)
    return best[0] if best and best[1] >= MATCH_AT else None


def _content(spec: DashboardSpec) -> dict[str, Any]:
    """The specification without its provenance, to tell a real change from a rebuild of the same dashboard."""
    data = spec.model_dump(mode="json", exclude={"provenance"})
    for tile in data["tiles"]:
        tile.pop("provenance", None)
    return data


class FixtureDashboardBuilder:
    """`DashboardBuilder` over each bank's prepared dashboards; `prepared` maps a bank to its folder's list."""

    kind = "prepared"  # what the New dashboard page tells the user builds their dashboards

    def __init__(
        self,
        prepared: Mapping[str, Sequence[PreparedDashboard]],
        queries: QueryCatalog,
        okr: OkrConfigs,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self.prepared = prepared
        self.queries = queries
        self.okr = okr
        self._clock = clock

    def suggestions(self, bank: str) -> list[str]:
        return [p.question for p in self.prepared.get(bank, ())]

    def assemble(self, bank: str, prepared: PreparedDashboard, question: str) -> DashboardSpec:
        """The prepared dashboard as a checked specification for `question`, written now."""
        now = utc_iso(self._clock())
        as_of = PROFILES[bank].window_to
        tiles = [
            Tile(
                tile_id=t.tile_id,
                title=t.title,
                chart=t.chart,
                query_key=t.query_key,
                parameters=t.parameters,
                encoding=t.encoding,
                format=t.format,
                max_rows=t.max_rows,
                provenance=TileProvenance(
                    written_by="agent", author=AUTHOR, written_at=now, query_keys=[t.query_key], built_as_of=as_of
                ),
                context=t.context,
            )
            for t in prepared.tiles
        ]
        spec = DashboardSpec(
            profile=bank,
            title=prepared.title,
            question=question.strip()[:500],
            tiles=tiles,
            layout=[LayoutRow(tiles=row) for row in prepared.layout],
            context=prepared.context,
            provenance=SpecProvenance(
                written_by="agent", author=AUTHOR, built_at=now, model=None, question_reading=prepared.reading
            ),
        )
        catalog = self.queries.for_bank(bank)
        config = self.okr.get(bank)
        problems = check_references(
            spec,
            {key: [p.name for p in q.params] for key, q in catalog.items()},
            {d.domain: [k.key for k in d.key_results] for d in config.domains} if config else {},
            {key: [p.name for p in q.params if p.default is None] for key, q in catalog.items()},
        )
        if problems:  # a prepared dashboard that refers to what its bank does not have is the folder's bug
            raise ValueError(f"the prepared dashboard '{prepared.question}' does not hold: {problems}")
        return spec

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
        """The seam's later arguments (CAU-2184) change nothing here: it never asks and finishes at once."""
        started = time.monotonic()

        def say(text: str, kind: str = "step") -> None:
            if progress is not None:
                progress(BuildEvent(agent="builder", round=1, text=text, kind=kind))  # type: ignore[arg-type]

        say("Matching your question to the bank's prepared dashboards", "start")
        prepared = self.prepared.get(bank, ())
        match = match_prepared(prepared, question)
        if match is None:
            text = (
                "Without a model, a change can only switch to another prepared dashboard; pick one below."
                if previous is not None
                else f"I can build these {WORDS.get(len(prepared), str(len(prepared)))} from the bank's saved queries; "
                "pick one below."
            )
            raise NoBuildError(text, self.suggestions(bank))
        say(f"Assembling {len(match.tiles)} tiles from the bank's saved queries")
        spec = self.assemble(bank, match, question)
        if previous is not None and _content(previous) == _content(
            spec.model_copy(update={"question": previous.question})
        ):
            spec = previous  # the same dashboard again: nothing to save as a new version
        note = (
            f"Your question matches the prepared dashboard “{match.question}”, assembled from "
            f"{len({t.query_key for t in match.tiles})} saved queries of the bank. {match.reading}"
        )
        return BuildResult(
            spec=spec,
            note=note,
            cost=BuildCost(tool_calls=0, input_tokens=0, output_tokens=0, seconds=round(time.monotonic() - started, 3)),
        )
