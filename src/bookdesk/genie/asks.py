"""
The Ask panel's question while it is answered (CAU-2224; Victor, 2026-10-21: "let's do A", the steps live, never the
summary before its guard): `POST /api/genie/asks` starts it and returns its id with its first step at once, and
`GET /api/genie/asks/{id}` reads the steps so far, which the panel polls. The Apps documentation does not say a stream
passes its proxy unbuffered and recommends "an initial request to start the operation, then periodically query", so
the steps are polled, as a dashboard build's (bookdesk/dashboards/builds.py) and Genie One's side
(bookdesk/genie/answers.py) are. The answer is what `POST /api/genie/ask` returns for the same question.

Kept in this app's process: an app restart forgets the running ones (the trace is the record). Only the user who asked,
on the bank they asked, reads a run.
"""

from __future__ import annotations

import contextvars
import logging
import threading
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Literal

from bookdesk.api_types import AskRunState, AskStep, AskStepEvent, ComparedAnswer, GenieAnswer
from bookdesk.genie.steps import reporting_to
from bookdesk.profiles import ProfileKey

log = logging.getLogger(__name__)

KEEP_S = 3600.0  # an ended run is kept an hour for the panel to read
MAX_RUNS = 500  # and at most this many, the oldest ended ones forgotten first
MAX_RUNNING = 8  # Asks answered at once in this app, so a burst of questions cannot start threads without end
# the sentence `POST /api/genie/ask` answers a failure with (bookdesk/routes/genie.py)
ASK_FAILED = "Ask could not answer this question; the details are in the app log."


AnyAnswer = GenieAnswer | ComparedAnswer
RunStatus = Literal["running", "answered", "failed"]


class TooManyAsksError(Exception):
    pass


@dataclass
class AskRun:
    ask_id: str
    profile: ProfileKey
    owner: str | None
    started: float = field(default_factory=time.monotonic)
    steps: list[AskStepEvent] = field(default_factory=list)
    ended_at: float | None = None
    ended: threading.Event = field(default_factory=threading.Event)
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def add(self, step: AskStep, **payload: Any) -> None:
        """Records a step; the comparison's threads call it too, so it holds the lock."""
        event = AskStepEvent(step=step, seconds=round(time.monotonic() - self.started, 2), **payload)
        with self._lock:
            self.steps.append(event)

    def state(self) -> AskRunState:
        with self._lock:
            steps = list(self.steps)
        last = steps[-1].step if steps else None
        status: RunStatus = "answered" if last == "answer" else "failed" if last == "error" else "running"
        return AskRunState(ask_id=self.ask_id, status=status, steps=steps)


class AskRuns:
    def __init__(self, max_running: int = MAX_RUNNING) -> None:
        self._runs: dict[str, AskRun] = {}
        self._lock = threading.Lock()
        self.max_running = max_running

    def start(self, profile: ProfileKey, owner: str | None, answer: Callable[[], AnyAnswer]) -> AskRun:
        """Records `reading` and answers in a thread of its own, from a copy of this context (the signed-in user, their
        token); raises `TooManyAsksError` when `max_running` are already being answered."""
        run = AskRun(ask_id=uuid.uuid4().hex, profile=profile, owner=owner)
        with self._lock:
            self._prune()
            if sum(1 for r in self._runs.values() if r.ended_at is None) >= self.max_running:
                raise TooManyAsksError
            self._runs[run.ask_id] = run
        run.add("reading")
        context = contextvars.copy_context()
        threading.Thread(
            target=lambda: context.run(self._answer, run, answer), name=f"ask-{run.ask_id[:8]}", daemon=True
        ).start()
        return run

    def _answer(self, run: AskRun, answer: Callable[[], AnyAnswer]) -> None:
        try:
            with reporting_to(run.add):
                result = answer()
        except Exception:
            log.exception("Ask failed")
            run.add("error", error=ASK_FAILED)
        else:
            run.add("answer", answer=result)
        finally:
            with self._lock:
                run.ended_at = time.monotonic()
            run.ended.set()

    def get(self, ask_id: str, profile: ProfileKey, owner: str | None) -> AskRun | None:
        """The run, for the user who asked and the bank they asked; None for anyone else, as for an unknown id."""
        with self._lock:
            run = self._runs.get(ask_id)
        if run is None or run.profile != profile or run.owner != owner:
            return None
        return run

    def _prune(self) -> None:
        now = time.monotonic()
        for key in [k for k, r in self._runs.items() if r.ended_at is not None and now - r.ended_at > KEEP_S]:
            del self._runs[key]
        ended = sorted((r for r in self._runs.values() if r.ended_at is not None), key=lambda r: r.ended_at or 0.0)
        while len(self._runs) >= MAX_RUNS and ended:
            del self._runs[ended.pop(0).ask_id]
