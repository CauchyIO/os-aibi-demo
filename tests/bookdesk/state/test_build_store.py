"""The background builds' rows and status lines (CAU-2184): owner-only reads, cancel wins, stale reads as failed;
one running build per conversation, however many starts race for it (CAU-2203, OA-154)."""

from __future__ import annotations

import threading
from datetime import UTC, datetime, timedelta

import pytest

from bookdesk.state.build_store import (
    STALE_AFTER_S,
    STALE_TEXT,
    BuildAlreadyRunningError,
    BuildNotFoundError,
    BuildStore,
)
from bookdesk.state.db import StateDb

from .state_dbs import state_db  # noqa: F401  # the fixture, over DuckDB and (when configured) Postgres

pytestmark = pytest.mark.unit


class Clock:
    def __init__(self) -> None:
        self.now = datetime(2026, 10, 20, 9, 0, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.now


def test_a_build_keeps_its_lines_and_only_its_owner_reads_it(state_db: StateDb) -> None:  # noqa: F811
    store = BuildStore(state_db)
    row = store.start("cauchy", "ann@bank.example", "c" * 32, None)
    assert (row.status, row.round_no, row.agent) == ("running", 1, None)
    store.add_event(row.build_id, "interpreter", 1, "start", "Reading your question", {"input_tokens": 10})
    store.add_event(row.build_id, "designer", 2, "done", "Laid out 6 tiles in 3 rows", {"input_tokens": 99})
    got = store.get("cauchy", row.build_id, "ann@bank.example")
    assert (got.agent, got.round_no, got.cost["input_tokens"]) == ("designer", 2, 99)
    assert [(e.seq, e.line) for e in store.events(row.build_id)] == [
        (1, "Reading your question"),
        (2, "Laid out 6 tiles in 3 rows"),
    ]
    assert [e.seq for e in store.events(row.build_id, after=1)] == [2]
    assert store.running_in("cauchy", "ann@bank.example", "c" * 32) is not None
    for who, bank in (("bob@bank.example", "cauchy"), ("ann@bank.example", "other")):
        with pytest.raises(BuildNotFoundError):
            store.get(bank, row.build_id, who)


def test_cancel_wins_over_a_result_that_arrives_after_it(state_db: StateDb) -> None:  # noqa: F811
    store = BuildStore(state_db)
    row = store.start("cauchy", "ann@bank.example", "c" * 32, None)
    assert store.cancel("cauchy", row.build_id, "ann@bank.example").status == "cancelled"
    assert store.is_cancelled(row.build_id)
    assert store.finish(row.build_id, "succeeded", None, {"input_tokens": 5}) is False
    assert store.get("cauchy", row.build_id, "ann@bank.example").status == "cancelled"
    assert store.running_in("cauchy", "ann@bank.example", "c" * 32) is None


def test_the_first_end_wins_and_records_the_cost(state_db: StateDb) -> None:  # noqa: F811
    store = BuildStore(state_db)
    row = store.start("cauchy", "ann@bank.example", "c" * 32, None)
    assert store.finish(row.build_id, "succeeded", None, {"input_tokens": 5}) is True
    assert store.finish(row.build_id, "failed", "late", None) is False
    done = store.get("cauchy", row.build_id, "ann@bank.example")
    assert (done.status, done.cost, done.error) == ("succeeded", {"input_tokens": 5}, None)
    assert done.finished_at is not None and "#" not in done.finished_at


def test_a_running_build_that_stopped_moving_reads_as_failed(state_db: StateDb) -> None:  # noqa: F811
    clock = Clock()
    store = BuildStore(state_db, clock=clock)
    row = store.start("cauchy", "ann@bank.example", "c" * 32, None)
    assert store.running_count() == 1
    clock.now += timedelta(seconds=STALE_AFTER_S + 1)
    assert store.running_count() == 0  # a stale row no longer holds a place
    got = store.get("cauchy", row.build_id, "ann@bank.example")
    assert (got.status, got.error) == ("failed", STALE_TEXT)


def test_one_running_build_per_conversation(state_db: StateDb) -> None:  # noqa: F811
    clock = Clock()
    store = BuildStore(state_db, clock=clock)
    first = store.start("cauchy", "ann@bank.example", "c" * 32, None)
    with pytest.raises(BuildAlreadyRunningError):
        store.start("cauchy", "ann@bank.example", "c" * 32, None)
    store.start("cauchy", "ann@bank.example", "d" * 32, None)  # another conversation runs its own
    store.start("cauchy", "bob@bank.example", "c" * 32, None)  # another user's conversation of the same id
    assert store.finish(first.build_id, "succeeded", None) is True
    second = store.start("cauchy", "ann@bank.example", "c" * 32, None)  # an ended build frees the conversation
    clock.now += timedelta(seconds=STALE_AFTER_S + 1)
    third = store.start("cauchy", "ann@bank.example", "c" * 32, None)  # a stale one is ended, then replaced
    assert store.get("cauchy", second.build_id, "ann@bank.example").status == "failed"
    assert store.running_in("cauchy", "ann@bank.example", "c" * 32) == store.get(
        "cauchy", third.build_id, "ann@bank.example"
    )


def test_simultaneous_starts_in_one_conversation_start_one_build(state_db: StateDb) -> None:  # noqa: F811
    store = BuildStore(state_db)
    gate = threading.Barrier(4)
    started: list[str] = []
    refused: list[str] = []

    def start() -> None:
        gate.wait(5)
        try:
            started.append(store.start("cauchy", "ann@bank.example", "e" * 32, None).build_id)
        except BuildAlreadyRunningError:
            refused.append("refused")

    threads = [threading.Thread(target=start) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(10)
    assert (len(started), len(refused)) == (1, 3)
