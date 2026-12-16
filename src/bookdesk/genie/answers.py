"""
Genie One's side of each comparison while it runs in the background (CAU-2218; Victor, 2026-10-21): kept in this
app's process, as a dashboard build's thread is, because the Apps proxy cuts a request at 120 s and a Genie One
turn takes minutes. `POST /api/genie/ask` creates the entry and returns its id with our answer;
`GET /api/genie/answers/{id}` reads it until it ends. Only the user who asked, on the bank they asked, reads it.
An app restart forgets the running ones (the comparison is a demo surface, not a record; the trace is the record).
"""

from __future__ import annotations

import threading
import time
import uuid
from dataclasses import dataclass, field

from bookdesk.api_types import ComparedSide, GenieAnswerState
from bookdesk.profiles import ProfileKey

KEEP_S = 3600.0  # an ended answer is kept an hour for the panel to read
MAX_ANSWERS = 500  # and at most this many, the oldest ended ones forgotten first


@dataclass
class GenieRun:
    answer_id: str
    profile: ProfileKey
    owner: str | None
    started: float = field(default_factory=time.monotonic)
    trace_id: str | None = None
    side: ComparedSide | None = None  # set once, when the turn and its trace have ended
    ended_at: float | None = None
    ended: threading.Event = field(default_factory=threading.Event)
    withdrawn: threading.Event = field(default_factory=threading.Event)

    def state(self) -> GenieAnswerState:
        if self.side is not None:
            return GenieAnswerState(
                **self.side.model_dump(by_alias=False), genie_answer_id=self.answer_id, trace_id=self.trace_id
            )
        return GenieAnswerState(
            answerer="genie_one",
            status="running",
            reason=None,
            summary="",
            sql="",
            rows=[],
            seconds=round(time.monotonic() - self.started, 1),
            number_guard=None,
            catalog_check=None,
            genie_answer_id=self.answer_id,
            trace_id=self.trace_id,
        )


class GenieAnswers:
    def __init__(self) -> None:
        self._runs: dict[str, GenieRun] = {}
        self._lock = threading.Lock()

    def create(self, profile: ProfileKey, owner: str | None) -> GenieRun:
        run = GenieRun(answer_id=uuid.uuid4().hex, profile=profile, owner=owner)
        with self._lock:
            self._prune()
            self._runs[run.answer_id] = run
        return run

    def finish(self, run: GenieRun, side: ComparedSide) -> None:
        run.side = side
        run.ended_at = time.monotonic()
        run.ended.set()

    def get(self, answer_id: str, profile: ProfileKey, owner: str | None) -> GenieRun | None:
        """The run, for the user who asked and the bank they asked; None for anyone else, as for an unknown id."""
        with self._lock:
            run = self._runs.get(answer_id)
        if run is None or run.profile != profile or run.owner != owner:
            return None
        return run

    def wait(self, answer_id: str, timeout: float) -> ComparedSide | None:
        """Genie One's side once the turn and its trace have ended; None after `timeout` s (the script, the tests)."""
        with self._lock:
            run = self._runs.get(answer_id)
        if run is None or not run.ended.wait(timeout):
            return None
        return run.side

    def _prune(self) -> None:
        now = time.monotonic()
        for key in [k for k, r in self._runs.items() if r.ended_at is not None and now - r.ended_at > KEEP_S]:
            del self._runs[key]
        ended = sorted((r for r in self._runs.values() if r.ended_at is not None), key=lambda r: r.ended_at or 0.0)
        while len(self._runs) >= MAX_ANSWERS and ended:
            del self._runs[ended.pop(0).answer_id]
