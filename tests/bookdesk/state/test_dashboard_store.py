"""Dashboards, versions, sharing, schedules, runs and the conversation, on both drivers."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from bookdesk.dashboards.schedule import ScheduleInput
from bookdesk.state.dashboard_store import EVERYONE, SCHEDULE, DashboardNotFoundError, DashboardStore, NotOwnerError
from bookdesk.state.db import StateDb

from .state_dbs import load_fixture, state_db  # noqa: F401

pytestmark = pytest.mark.unit

ANN, BOB, CY = "ann@bank.example", "bob@bank.example", "cy@bank.example"


class Clock:
    def __init__(self) -> None:
        self.now = datetime(2026, 10, 19, 20, 0, tzinfo=UTC)

    def __call__(self) -> datetime:
        self.now += timedelta(seconds=1)
        return self.now


@pytest.fixture
def store(state_db: StateDb) -> DashboardStore:  # noqa: F811
    return DashboardStore(state_db, clock=Clock())


def daily() -> ScheduleInput:
    return ScheduleInput(frequency="daily", time_of_day="07:00", timezone="Europe/Amsterdam", recipients=[ANN])


def test_private_until_shared_and_read_only_for_viewers(store: DashboardStore) -> None:
    d = store.create(load_fixture("cauchy_savings_since_rate_cut.json"), "agent", actor=ANN)
    assert d.role == "owner" and d.current_version == 1 and d.owner_email == ANN
    assert [s.dashboard_id for s in store.list_for("cauchy", ANN)] == [d.dashboard_id]
    assert store.list_for("cauchy", BOB) == []
    with pytest.raises(DashboardNotFoundError):
        store.get("cauchy", d.dashboard_id, BOB)
    assert store.share("cauchy", d.dashboard_id, ["Bob@Bank.example", ANN], actor=ANN) == [
        BOB
    ]  # the owner is never a grantee
    assert store.get("cauchy", d.dashboard_id, BOB).role == "viewer"
    with pytest.raises(DashboardNotFoundError):
        store.get("cauchy", d.dashboard_id, CY)
    for write in (
        lambda: store.save_version(d.dashboard_id, d.spec, "user", actor=BOB),
        lambda: store.share("cauchy", d.dashboard_id, [CY], actor=BOB),
        lambda: store.set_schedule("cauchy", d.dashboard_id, daily(), actor=BOB),
        lambda: store.start_run("cauchy", d.dashboard_id, "manual", "2026-09", actor=BOB),
        lambda: store.archive("cauchy", d.dashboard_id, actor=BOB),
    ):
        with pytest.raises(NotOwnerError):
            write()
    store.share("cauchy", d.dashboard_id, [EVERYONE], actor=ANN)  # everyone in this bank's app; Bob's own row goes
    assert store.shares("cauchy", d.dashboard_id, actor=ANN) == [EVERYONE]
    assert store.get("cauchy", d.dashboard_id, CY).role == "viewer"
    assert store.list_for("other", CY) == []  # a dashboard stays in the app it was built in
    summary = store.list_for("cauchy", ANN)[0]
    assert summary.shared_with == [EVERYONE] and store.list_for("cauchy", CY)[0].shared_with == []
    store.share("cauchy", d.dashboard_id, [], actor=ANN)
    assert store.list_for("cauchy", CY) == []


def test_a_changed_specification_is_a_new_version_and_an_unchanged_one_is_not(store: DashboardStore) -> None:
    spec = load_fixture("cauchy_savings_since_rate_cut.json")
    d = store.create(spec, "agent", note="first build", actor=ANN)
    assert store.save_version(d.dashboard_id, spec, "user", actor=ANN).current_version == 1
    retitled = spec.model_copy(update={"title": "Savings outflow ended in January"})
    d2 = store.save_version(d.dashboard_id, retitled, "user", note="new title", actor=ANN)
    assert d2.current_version == 2 and d2.title == "Savings outflow ended in January"
    versions = store.versions("cauchy", d.dashboard_id, ANN)
    assert [(v.version, v.written_by, v.note) for v in versions] == [
        (2, "user", "new title"),
        (1, "agent", "first build"),
    ]
    assert versions[1].spec == spec
    restored = store.save_version(d.dashboard_id, versions[1].spec, "user", note="restore 1", actor=ANN)
    assert restored.current_version == 3 and restored.spec == spec
    with pytest.raises(DashboardNotFoundError):  # looked up in the specification's bank, where it does not exist
        other = load_fixture("cauchy_scam_cases.json").model_copy(update={"profile": "other"})
        store.save_version(d.dashboard_id, other, "user", actor=ANN)


def test_schedules_are_written_for_the_job_and_stopped(store: DashboardStore) -> None:
    d = store.create(load_fixture("cauchy_customer_kpis.json"), "agent", actor=ANN)
    sc = store.set_schedule("cauchy", d.dashboard_id, daily(), actor=ANN)
    assert (sc.active, sc.owner_email, sc.recipients) == (True, ANN, [ANN])
    assert sc.next_run_at == "2026-10-20T05:00:00.000Z"  # 07:00 in Amsterdam, summer time
    weekly = ScheduleInput(
        frequency="weekly", weekday=1, time_of_day="08:30", timezone="America/New_York", recipients=[ANN, BOB]
    )
    sc = store.set_schedule("cauchy", d.dashboard_id, weekly, actor=ANN)  # the one schedule is replaced, not added
    assert (sc.frequency, sc.weekday, sc.recipients) == ("weekly", 1, [ANN, BOB])
    assert store.due_schedules("cauchy", datetime(2026, 10, 26, 12, 0, tzinfo=UTC)) == []
    due = store.due_schedules("cauchy", datetime(2026, 10, 26, 12, 31, tzinfo=UTC))
    assert [x.dashboard_id for x in due] == [d.dashboard_id]
    assert store.due_schedules("other", datetime(2026, 10, 26, 12, 31, tzinfo=UTC)) == []
    run = store.start_run("cauchy", d.dashboard_id, "schedule", "2026-09")
    assert run.triggered_by == SCHEDULE and run.owner_email == ANN
    ran = store.mark_schedule_ran(d.dashboard_id, run.run_id, datetime(2026, 10, 26, 12, 32, tzinfo=UTC))
    assert (ran.last_run_id, ran.next_run_at) == (run.run_id, "2026-11-02T13:30:00.000Z")  # after the clocks change
    store.stop_schedule("cauchy", d.dashboard_id, actor=ANN)
    stopped = store.schedule("cauchy", d.dashboard_id, ANN)
    assert stopped is not None and not stopped.active and stopped.next_run_at is None
    assert store.due_schedules("cauchy", datetime(2026, 12, 1, tzinfo=UTC)) == []


def test_runs_keep_results_interpretation_and_send_once(store: DashboardStore) -> None:
    d = store.create(load_fixture("cauchy_customer_kpis.json"), "agent", actor=ANN)
    ids = []
    for _ in range(4):
        run = store.start_run("cauchy", d.dashboard_id, "manual", "2026-09", actor=ANN)
        assert run.status == "running" and run.version == 1
        done = store.finish_run(
            run.run_id, "succeeded", [{"tile_id": "customers", "ok": True, "rows": [{"c": 1}]}], latency_ms=12, keep=3
        )
        ids.append(done.run_id)
    assert [r.run_id for r in store.runs("cauchy", d.dashboard_id, ANN)] == ids[
        :0:-1
    ]  # the oldest beyond three is gone
    last = store.runs("cauchy", d.dashboard_id, ANN)[0]
    assert last.results == [{"tile_id": "customers", "ok": True, "rows": [{"c": 1}]}] and last.latency_ms == 12
    noted = store.record_interpretation(last.run_id, "Customers steady.", "model", "claude-sonnet-5-5", 900, 120)
    assert (noted.interpretation, noted.input_tokens, noted.output_tokens) == ("Customers steady.", 900, 120)
    sent_at = datetime(2026, 10, 20, 5, 1, tzinfo=UTC)
    assert store.mark_sent(last.run_id, [ANN], sent_at) is True
    assert store.mark_sent(last.run_id, [ANN], sent_at) is False
    assert store.run(last.run_id).recipients == [ANN]
    assert store.list_for("cauchy", ANN)[0].last_run_at == last.started_at
    store.archive("cauchy", d.dashboard_id, actor=ANN)
    assert store.list_for("cauchy", ANN) == []
    with pytest.raises(DashboardNotFoundError):
        store.runs("cauchy", d.dashboard_id, ANN)


def test_the_conversation_is_private_and_ordered(store: DashboardStore) -> None:
    d = store.create(load_fixture("cauchy_savings_since_rate_cut.json"), "agent", actor=ANN)
    store.add_message("cauchy", "c-1", "user", {"text": "deposits since the cut?"}, actor=ANN)
    store.add_message(
        "cauchy", "c-1", "assistant", {"text": "Two tiles.", "spec_version": 1}, d.dashboard_id, actor=ANN
    )
    got = store.conversation("cauchy", "c-1", ANN)
    assert [(m.seq, m.role, m.content["text"]) for m in got] == [
        (1, "user", "deposits since the cut?"),
        (2, "assistant", "Two tiles."),
    ]
    assert store.conversation("cauchy", "c-1", BOB) == []
    with pytest.raises(NotOwnerError):
        store.add_message("cauchy", "c-1", "user", {"text": "me too"}, actor=BOB)
    store.share("cauchy", d.dashboard_id, [BOB], actor=ANN)
    with pytest.raises(NotOwnerError):  # a viewer cannot attach a conversation to someone else's dashboard
        store.add_message("cauchy", "c-2", "user", {"text": "edit it"}, d.dashboard_id, actor=BOB)


def test_a_dashboard_never_crosses_into_another_banks_app(store: DashboardStore) -> None:
    """In dev one API serves every bank over one state file: a known id or a share with everyone stays in its bank."""
    d = store.create(load_fixture("cauchy_customer_kpis.json"), "agent", actor=ANN)
    store.share("cauchy", d.dashboard_id, [EVERYONE], actor=ANN)
    store.set_schedule("cauchy", d.dashboard_id, daily(), actor=ANN)
    for read in (
        lambda: store.get("other", d.dashboard_id, BOB),
        lambda: store.get("other", d.dashboard_id, ANN),
        lambda: store.versions("other", d.dashboard_id, ANN),
        lambda: store.schedule("other", d.dashboard_id, ANN),
        lambda: store.runs("other", d.dashboard_id, ANN),
        lambda: store.share("other", d.dashboard_id, [CY], actor=ANN),
        lambda: store.start_run("other", d.dashboard_id, "manual", "2026-09", actor=ANN),
        lambda: store.start_run("other", d.dashboard_id, "schedule", "2026-09"),
        lambda: store.spec_for_run("other", d.dashboard_id),
        lambda: store.archive("other", d.dashboard_id, actor=ANN),
        lambda: store.add_message("other", "c-9", "user", {"text": "x"}, d.dashboard_id, actor=ANN),
    ):
        with pytest.raises(DashboardNotFoundError):
            read()
    assert store.list_for("other", BOB) == [] and store.list_for("other", ANN) == []
    assert store.due_schedules("other", datetime(2026, 12, 1, tzinfo=UTC)) == []
    store.add_message("cauchy", "c-1", "user", {"text": "hello"}, actor=ANN)
    with pytest.raises(NotOwnerError):  # a conversation stays in the bank it started in
        store.add_message("other", "c-1", "user", {"text": "hello again"}, actor=ANN)
    assert store.conversation("other", "c-1", ANN) == []


def test_record_cost_keeps_a_builds_model_cost(store: DashboardStore) -> None:
    d = store.create(load_fixture("cauchy_customer_kpis.json"), "agent", actor=ANN)
    run = store.start_run("cauchy", d.dashboard_id, "build", "2026-09", actor=ANN)
    costed = store.record_cost(run.run_id, "claude-sonnet-5-5", 12000, 900)
    assert (costed.model, costed.input_tokens, costed.output_tokens, costed.interpretation) == (
        "claude-sonnet-5-5",
        12000,
        900,
        None,
    )
