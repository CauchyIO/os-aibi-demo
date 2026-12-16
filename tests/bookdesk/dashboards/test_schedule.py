"""The schedule rule: the next run in the user's time zone, stored in UTC, and the month a run reads."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from bookdesk.dashboards.schedule import ScheduleInput, next_run_at, run_as_of, utc_iso

pytestmark = pytest.mark.unit

AFTER = datetime(2026, 10, 19, 21, 30, tzinfo=UTC)


def rule(**kw: object) -> ScheduleInput:
    base: dict[str, object] = {
        "frequency": "daily",
        "time_of_day": "07:00",
        "timezone": "Europe/Amsterdam",
        "recipients": ["a@b.io"],
    }
    base.update(kw)
    return ScheduleInput.model_validate(base)


def test_daily_weekly_and_monthly_next_runs() -> None:
    assert utc_iso(next_run_at(rule(), AFTER)) == "2026-10-20T05:00:00.000Z"
    assert utc_iso(next_run_at(rule(time_of_day="23:45"), AFTER)) == "2026-10-19T21:45:00.000Z"  # later today
    weekly = rule(frequency="weekly", weekday=5, time_of_day="09:00", timezone="America/New_York")
    assert utc_iso(next_run_at(weekly, AFTER)) == "2026-10-23T13:00:00.000Z"  # Friday, EDT
    monthly = rule(frequency="monthly", day_of_month=1, time_of_day="06:00")
    assert utc_iso(next_run_at(monthly, AFTER)) == "2026-11-01T05:00:00.000Z"  # CET after the clocks change


def test_the_next_run_is_strictly_after_the_last_one() -> None:
    first = next_run_at(rule(), AFTER)
    assert next_run_at(rule(), first) > first


def test_the_shape_of_each_frequency_is_checked() -> None:
    cases: list[dict[str, object]] = [
        {"frequency": "weekly"},
        {"frequency": "monthly", "day_of_month": 31},
        {"frequency": "daily", "weekday": 1},
        {"timezone": "Mars/Olympus"},
        {"time_of_day": "7am"},
        {"recipients": []},
        {"recipients": ["not an address"]},
    ]
    for bad in cases:
        with pytest.raises(ValidationError):
            rule(**bad)
    assert rule(recipients=["A@B.io", "a@b.io", "c@d.io"]).recipients == ["a@b.io", "c@d.io"]


def test_a_run_reads_the_last_closed_month_within_the_data() -> None:
    assert run_as_of(datetime(2026, 10, 19, tzinfo=UTC), "2026-09") == "2026-09"
    assert run_as_of(datetime(2026, 12, 2, tzinfo=UTC), "2026-09") == "2026-09"  # the data stops there
    assert run_as_of(datetime(2026, 3, 1, tzinfo=UTC), "2026-09") == "2026-02"
