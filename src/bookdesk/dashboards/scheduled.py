"""
The scheduled runs of one bank (CAU-2164), what the hourly job does per due schedule:

1. If the schedule's current slot already has a sent run (a job interrupted after the send and before
   the mark), mark the schedule with that run and send nothing.
2. Otherwise refresh the dashboard (`refresh_dashboard(kind="schedule")`: every tile re-run, a failed
   tile recorded and the others run), interpret the run (`interpret.py`, under the number guard), record
   the interpretation, render the mail (`mail.py`) and deliver it to the schedule's recipients.
3. `mark_sent` on the run, then `mark_schedule_ran`, which sets the next run from the schedule's rule.

A schedule whose run fails before the mark stays due and is tried again at the next hour; the others go
on. Nothing here knows whether the state is DuckDB or Lakebase, or the queries DuckDB or the warehouse.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal
from zoneinfo import ZoneInfo

from bookdesk.adapters.graph_mail import Delivery
from bookdesk.dashboards.interpret import interpret, tile_figures
from bookdesk.dashboards.mail import dashboard_link, render_dashboard_mail
from bookdesk.dashboards.refresh import refresh_dashboard
from bookdesk.dashboards.schedule import utc_iso
from bookdesk.data.query_service import QueryService
from bookdesk.model import ModelService
from bookdesk.okr.present import date_label
from bookdesk.okr.schema import OkrConfig
from bookdesk.profiles import PROFILES, ProfileKey
from bookdesk.state.dashboard_store import DashboardStore, Schedule

Deliver = Callable[[str, str, Sequence[str]], Delivery]
Action = Literal["sent", "written", "already sent", "failed"]


@dataclass(frozen=True)
class Outcome:
    dashboard_id: str
    action: Action
    line: str
    run_id: str | None = None


def run_due_schedules(
    store: DashboardStore,
    service: QueryService,
    profile: ProfileKey,
    *,
    okr: OkrConfig | None,
    model: ModelService,
    off_reason: str,
    deliver: Deliver,
    app_url: str,
    clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    log: Callable[[str], None] = print,
) -> list[Outcome]:
    """Every schedule of the bank due at the clock's now, each run once; an empty list when none is due."""
    now = clock()
    due = store.due_schedules(profile, now)
    if not due:
        log(f"no schedule due for {profile} at {utc_iso(now)}: nothing refreshed, nothing sent")
        return []
    log(f"{len(due)} schedule(s) due for {profile} at {utc_iso(now)}")
    outcomes: list[Outcome] = []
    for sc in due:
        try:
            outcome = run_schedule(
                store,
                service,
                profile,
                sc,
                okr=okr,
                model=model,
                off_reason=off_reason,
                deliver=deliver,
                app_url=app_url,
                clock=clock,
            )
        except Exception as err:  # one schedule's failure stops neither the others nor its next try
            outcome = Outcome(
                sc.dashboard_id, "failed", f"failed ({type(err).__name__}: {err}); it stays due for the next hour"
            )
        log(f"{sc.dashboard_id}: {outcome.line}")
        outcomes.append(outcome)
    return outcomes


def run_schedule(
    store: DashboardStore,
    service: QueryService,
    profile: ProfileKey,
    sc: Schedule,
    *,
    okr: OkrConfig | None,
    model: ModelService,
    off_reason: str,
    deliver: Deliver,
    app_url: str,
    clock: Callable[[], datetime],
) -> Outcome:
    """One due schedule: the slot's sent run marked, or a new run refreshed, interpreted, mailed and marked."""
    if sc.next_run_at is not None:
        prior = store.slot_run(sc.dashboard_id, sc.next_run_at)
        if prior is not None and prior.sent_at is not None:
            store.mark_schedule_ran(sc.dashboard_id, prior.run_id, clock())
            return Outcome(
                sc.dashboard_id,
                "already sent",
                f"run {prior.run_id} of this slot was sent at {prior.sent_at}; schedule marked, nothing sent again",
                prior.run_id,
            )
    run = refresh_dashboard(store, service, profile, sc.dashboard_id, "schedule", clock=clock)
    # the specification of the version the run ran, not one saved since, read without the visibility check, which
    # reads the shares the job's role may not (CAU-2164 review round 1)
    spec = store.version_spec(sc.dashboard_id, run.version)

    def run_query(key: str, parameters: dict[str, Any]) -> list[dict[str, Any]]:
        return service.run_query(profile, key, parameters)

    tiles = tile_figures(profile, spec, run.results or [], run.as_of, okr, run_query)
    reading = interpret(model, profile, spec, run.as_of, tiles, off_reason)
    store.record_interpretation(
        run.run_id,
        reading.as_text(tiles),
        reading.authored_by,
        reading.model,
        reading.input_tokens,
        reading.output_tokens,
    )
    day = date_label(clock().astimezone(ZoneInfo(sc.timezone)).date().isoformat(), PROFILES[profile])
    mail = render_dashboard_mail(
        profile, okr, spec, run.as_of, day, tiles, reading, dashboard_link(app_url, sc.dashboard_id)
    )
    delivery = deliver(mail.subject, mail.html, sc.recipients)
    store.mark_sent(run.run_id, sc.recipients, clock())
    store.mark_schedule_ran(sc.dashboard_id, run.run_id, clock())
    failed = sum(1 for t in tiles if not t.ok)
    return Outcome(
        sc.dashboard_id,
        "sent" if delivery.sent else "written",
        f"run {run.run_id} {run.status} as of {run.as_of} ({failed} of {len(tiles)} tiles failed), "
        f"interpretation by {reading.authored_by}"
        f"{f' ({reading.rejection})' if reading.rejection else ''}, {reading.input_tokens} input and "
        f"{reading.output_tokens} output tokens; to {len(sc.recipients)} recipient(s), {delivery.line()}; "
        f"link {mail.link or 'none (no app URL)'}",
        run.run_id,
    )
