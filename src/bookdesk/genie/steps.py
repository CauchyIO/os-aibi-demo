"""
The steps of the Ask that is running in this context (CAU-2224). `ModelGenie` and the curated matcher call `emit` as
they reach each step; a run of `bookdesk/genie/asks.py` sets the sink for its thread, and the comparison's own threads
copy it with the rest of the context. Without a sink `emit` does nothing, so `POST /api/genie/ask`, the Ask page and the
dashboard team's chat answer run exactly as before.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any

from bookdesk.api_types import AskStep

log = logging.getLogger(__name__)

StepSink = Callable[..., None]

_sink: ContextVar[StepSink | None] = ContextVar("ask_step_sink", default=None)


def emit(step: AskStep, **payload: Any) -> None:
    """Reports a step of the running Ask (`sql=`, `note=`, `rows=`, `row_count=`); nothing when no run listens."""
    sink = _sink.get()
    if sink is None:
        return
    try:
        sink(step, **payload)
    except Exception:  # a step that cannot be recorded never changes the answer
        log.warning("Ask: the step %s could not be recorded", step, exc_info=True)


@contextmanager
def reporting_to(sink: StepSink) -> Iterator[None]:
    """Within the block, this context's steps go to `sink`."""
    token = _sink.set(sink)
    try:
        yield
    finally:
        _sink.reset(token)
