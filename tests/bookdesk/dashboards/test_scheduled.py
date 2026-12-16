"""The scheduled runs of a bank (CAU-2164): a due schedule is refreshed, interpreted, mailed once and marked; a
failed tile leaves the run partial and is named in the mail; nothing due sends nothing and says so; a run
interrupted after its send is not sent again; one schedule's failure leaves it due and the others run."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from bookdesk.adapters.graph_mail import Delivery, deliver
from bookdesk.banks import okr_configs
from bookdesk.dashboards.schedule import ScheduleInput, utc_iso
from bookdesk.dashboards.scheduled import Outcome, run_due_schedules
from bookdesk.model import ModelService, NoModel
from bookdesk.state.dashboard_store import DashboardStore, Schedule
from bookdesk.state.db import DuckDbStateDb
from bookdesk.state.migrate import apply_migrations

from .dashboard_fakes import FixedService, RecordedModel, reply
from .spec_fixtures import load_fixture

pytestmark = pytest.mark.unit

OWNER = "ann@bank.example"
OKR = okr_configs()
SCHEDULED_AT = datetime(2026, 10, 20, 6, 0, tzinfo=UTC)  # the schedule is set an hour before its run
DUE = datetime(2026, 10, 20, 7, 5, tzinfo=UTC)  # the hourly job, five minutes after the 09:00 Amsterdam run


class Clock:
    def __init__(self, now: datetime) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now


class Outbox:
    """`deliver` with the adapter's file sink, every call recorded."""

    def __init__(self, out_dir: Path) -> None:
        self.out_dir = out_dir
        self.mails: list[tuple[str, str, list[str]]] = []

    def __call__(self, subject: str, html: str, to: Sequence[str]) -> Delivery:
        self.mails.append((subject, html, list(to)))
        return deliver(subject, html, list(to), environ={}, out_dir=self.out_dir)


def scheduled(clock: Clock, name: str = "cauchy_savings_since_rate_cut.json") -> tuple[DashboardStore, str]:
    store = DashboardStore(DuckDbStateDb.open(":memory:"), clock=clock)
    apply_migrations(store.db)
    d = store.create(load_fixture(name), "agent", actor=OWNER)
    rule = ScheduleInput(
        frequency="daily", time_of_day="09:00", timezone="Europe/Amsterdam", recipients=[OWNER, "bob@bank.example"]
    )
    store.set_schedule("cauchy", d.dashboard_id, rule, actor=OWNER)
    return store, d.dashboard_id


def run(
    store: DashboardStore, outbox: Outbox, clock: Clock, model: ModelService, lines: list[str], fail: str | None = None
) -> list[Outcome]:
    return run_due_schedules(
        store,
        FixedService(fail),
        "cauchy",
        okr=OKR["cauchy"],
        model=model,
        off_reason="no model configured",
        deliver=outbox,
        app_url="http://localhost:5174",
        clock=clock,
        log=lines.append,
    )


def test_a_due_schedule_is_refreshed_interpreted_mailed_and_marked(tmp_path: Path) -> None:
    clock = Clock(SCHEDULED_AT)
    store, dashboard_id = scheduled(clock)
    assert store.schedule("cauchy", dashboard_id, OWNER).next_run_at == "2026-10-20T07:00:00.000Z"  # type: ignore[union-attr]
    clock.now = DUE
    outbox, lines = Outbox(tmp_path), list[str]()
    (outcome,) = run(store, outbox, clock, RecordedModel(reply("clean")), lines)
    assert outcome.action == "written" and outcome.run_id is not None
    r = store.run(outcome.run_id)
    assert (r.kind, r.triggered_by, r.status, r.as_of) == ("schedule", "schedule", "succeeded", "2026-09")
    assert r.sent_at == utc_iso(DUE) and r.recipients == [OWNER, "bob@bank.example"]
    assert r.interpretation_authored_by == "claude-sonnet-5-5" and (r.input_tokens, r.output_tokens) == (1200, 180)
    assert r.interpretation and r.interpretation.startswith("What to look at first: Look at the savings net flow")
    # the recorded reply holds only the run's figures, so it is the one that is sent
    ((subject, html, to),) = outbox.mails
    assert to == [OWNER, "bob@bank.example"] and subject.endswith("Cauchy Bank dashboard, data as of Sep 2026")
    assert "money is still leaving savings" in html
    assert f'href="http://localhost:5174/dashboards/{dashboard_id}"' in html
    sc = store.schedule("cauchy", dashboard_id, OWNER)
    assert sc is not None and (sc.last_run_id, sc.last_run_at, sc.next_run_at) == (
        r.run_id,
        utc_iso(DUE),
        "2026-10-21T07:00:00.000Z",
    )
    assert "1 schedule(s) due for cauchy at 2026-10-20T07:05:00.000Z" in lines[0]
    assert "interpretation by claude-sonnet-5-5" in lines[1] and "not sent (token source none)" in lines[1]


def test_an_invented_figure_sends_the_figures_only(tmp_path: Path) -> None:
    clock = Clock(SCHEDULED_AT)
    store, _ = scheduled(clock)
    clock.now = DUE
    outbox: Outbox = Outbox(tmp_path)
    (outcome,) = run(store, outbox, clock, RecordedModel(reply("invented")), [])
    ((_, html, _),) = outbox.mails
    assert "3,4 mln" not in html and "Written by the rules (the model&#x27;s text used a number" in html
    assert store.run(outcome.run_id or "").interpretation_authored_by == "rules"


def test_one_failed_tile_leaves_the_run_partial_and_the_mail_names_it(tmp_path: Path) -> None:
    clock = Clock(SCHEDULED_AT)
    store, _ = scheduled(clock)
    clock.now = DUE
    outbox: Outbox = Outbox(tmp_path)
    service = FixedService("sql")
    (outcome,) = run_due_schedules(
        store,
        service,
        "cauchy",
        okr=OKR["cauchy"],
        model=NoModel(),
        off_reason="no model configured",
        deliver=outbox,
        app_url="",
        clock=clock,
        log=lambda line: None,
    )
    assert service.calls == ["deposits_by_product_month", "sql"]  # the other tile still ran
    r = store.run(outcome.run_id or "")
    assert (r.status, r.error) == ("partial", "1 of 2 tiles failed")
    ((_, html, _),) = outbox.mails
    title = "Savings lost money every month, most of it from November to January"
    assert f"{title}</p>" in html and "Not refreshed: the tile's query failed with TimeoutError" in html
    assert "1 of 2 tiles could not be refreshed" in html
    assert "Open the dashboard" not in html  # no app URL configured, no link


def test_two_runs_with_nothing_due_send_nothing_and_say_so(tmp_path: Path) -> None:
    clock = Clock(SCHEDULED_AT)
    store, _ = scheduled(clock)
    outbox, lines = Outbox(tmp_path), list[str]()
    for minutes in (5, 50):  # before the schedule's 07:00 UTC, twice
        clock.now = SCHEDULED_AT + timedelta(minutes=minutes)
        assert run(store, outbox, clock, NoModel(), lines) == []
    assert outbox.mails == [] and not list(tmp_path.iterdir())
    assert lines == [
        "no schedule due for cauchy at 2026-10-20T06:05:00.000Z: nothing refreshed, nothing sent",
        "no schedule due for cauchy at 2026-10-20T06:50:00.000Z: nothing refreshed, nothing sent",
    ]


def test_a_run_interrupted_after_its_send_is_not_sent_again(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    clock = Clock(SCHEDULED_AT)
    store, dashboard_id = scheduled(clock)
    clock.now = DUE
    outbox: Outbox = Outbox(tmp_path)

    def interrupted(dashboard_id: str, run_id: str, ran_at: datetime) -> Schedule:
        raise KeyboardInterrupt  # the job dies after the send and its sent_at, before the schedule is marked

    original = store.mark_schedule_ran
    monkeypatch.setattr(store, "mark_schedule_ran", interrupted)
    with pytest.raises(KeyboardInterrupt):
        run(store, outbox, clock, NoModel(), [])
    assert len(outbox.mails) == 1
    sent = store.slot_run(dashboard_id, "2026-10-20T07:00:00.000Z")
    assert sent is not None and sent.sent_at == utc_iso(DUE)
    assert store.schedule("cauchy", dashboard_id, OWNER).next_run_at == "2026-10-20T07:00:00.000Z"  # type: ignore[union-attr]

    monkeypatch.setattr(store, "mark_schedule_ran", original)
    clock.now = DUE + timedelta(hours=1)  # the next hourly run finds the schedule still due
    lines: list[str] = []
    (outcome,) = run(store, outbox, clock, NoModel(), lines)
    assert outcome.action == "already sent" and outcome.run_id == sent.run_id
    assert len(outbox.mails) == 1  # nothing sent again
    sc = store.schedule("cauchy", dashboard_id, OWNER)
    assert sc is not None and sc.last_run_id == sent.run_id and sc.next_run_at == "2026-10-21T07:00:00.000Z"
    assert f"run {sent.run_id} of this slot was sent at {sent.sent_at}" in lines[1]
    assert len(store.runs("cauchy", dashboard_id, OWNER)) == 1  # and no second run was made


def test_a_failing_schedule_stays_due_and_the_job_says_so(tmp_path: Path) -> None:
    clock = Clock(SCHEDULED_AT)
    store, dashboard_id = scheduled(clock)
    clock.now = DUE

    def refused(subject: str, html: str, to: Sequence[str]) -> Delivery:
        raise RuntimeError("Graph answered 403: denied")

    lines: list[str] = []
    (outcome,) = run_due_schedules(
        store,
        FixedService(),
        "cauchy",
        okr=OKR["cauchy"],
        model=NoModel(),
        off_reason="no model configured",
        deliver=refused,
        app_url="",
        clock=clock,
        log=lines.append,
    )
    assert outcome.action == "failed" and "RuntimeError: Graph answered 403" in outcome.line
    sc = store.schedule("cauchy", dashboard_id, OWNER)
    assert sc is not None and sc.next_run_at == "2026-10-20T07:00:00.000Z"  # tried again at the next hour
