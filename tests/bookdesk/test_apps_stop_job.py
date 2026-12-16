"""The night and weekend app stop (CAU-2254): two jobs over one definition, differing only in name and schedule,
UNPAUSED in Europe/Amsterdam, serverless on environment 6 with nothing installed, no `run_as` (the target's, the
deploy principal), failure mail to Victor only; and the two Quartz schedules read over a fixed 7x24 grid of the
week fire every hour outside working hours (Mon-Fri 00-06 and 19-23, all of Sat-Sun: 108 hours) and none inside
it."""

from pathlib import Path
from typing import Any

import pytest
import yaml

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[2]
FILE = ROOT / "resources" / "apps_stop.job.yml"
JOBS: dict[str, Any] = yaml.safe_load(FILE.read_text("utf-8"))["resources"]["jobs"]

WEEK = ("MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN")
# Quartz numbers the days of the week from Sunday: 1 = SUN ... 7 = SAT
QUARTZ_DAY = {"SUN": 1, "MON": 2, "TUE": 3, "WED": 4, "THU": 5, "FRI": 6, "SAT": 7}
WEEKDAYS = range(5)  # indices into WEEK
WORKING_HOURS = range(7, 19)  # 07:00 to 18:59


def values(spec: str, low: int, high: int, names: dict[str, int] | None = None) -> set[int]:
    """The values a Quartz field of lists, ranges, single values and `*` names; anything else is refused, so an
    expression this reader does not understand fails the test instead of being misread."""
    result: set[int] = set()
    for part in spec.split(","):
        if part == "*":
            result |= set(range(low, high + 1))
            continue
        start, _, end = part.partition("-")
        first = names[start] if names and start in names else int(start)
        last = (names[end] if names and end in names else int(end)) if end else first
        assert low <= first <= last <= high, f"unsupported Quartz part {part!r}"
        result |= set(range(first, last + 1))
    return result


def fires(expression: str) -> set[tuple[int, int]]:
    """The (day of the week, hour) cells of the 7x24 grid a Quartz expression fires in, once at minute 0."""
    fields = expression.split()
    assert len(fields) == 6, expression  # seconds minutes hours day-of-month month day-of-week, no year
    seconds, minutes, hours, day_of_month, month, day_of_week = fields
    assert (seconds, minutes) == ("0", "0")  # on the hour, once
    assert (day_of_month, month) == ("?", "*")  # the days are the day-of-week field's, every month
    on_hours = values(hours, 0, 23)
    on_days = values(day_of_week, 1, 7, QUARTZ_DAY)
    return {
        (day, hour)
        for day, name in enumerate(WEEK)
        for hour in range(24)
        if QUARTZ_DAY[name] in on_days and hour in on_hours
    }


def expected_window() -> set[tuple[int, int]]:
    weekday_nights = {(day, hour) for day in WEEKDAYS for hour in range(24) if hour not in WORKING_HOURS}
    weekends = {(day, hour) for day in (5, 6) for hour in range(24)}
    return weekday_nights | weekends


def test_the_grid_reader_reads_a_known_expression() -> None:
    office = fires("0 0 9-17 ? * MON-FRI")
    assert len(office) == 45 and (0, 9) in office and (4, 17) in office and (5, 9) not in office
    assert fires("0 0 * ? * SUN") == {(6, hour) for hour in range(24)}
    with pytest.raises(AssertionError):
        fires("0 0 * ? * FRI-MON")  # a wrapping range is refused, not misread


def test_two_jobs_over_one_definition() -> None:
    assert list(JOBS) == ["apps_stop_nights", "apps_stop_weekends"]
    nights, weekends = (
        {k: v for k, v in job.items() if k not in ("name", "description", "schedule")} for job in JOBS.values()
    )
    assert nights == weekends
    assert [job["name"] for job in JOBS.values()] == ["book-desk apps stop nights", "book-desk apps stop weekends"]


def test_the_schedules_are_unpaused_in_amsterdam() -> None:
    assert JOBS["apps_stop_nights"]["schedule"] == {
        "quartz_cron_expression": "0 0 0-6,19-23 ? * MON-FRI",
        "timezone_id": "Europe/Amsterdam",
        "pause_status": "UNPAUSED",
    }
    assert JOBS["apps_stop_weekends"]["schedule"] == {
        "quartz_cron_expression": "0 0 * ? * SAT,SUN",
        "timezone_id": "Europe/Amsterdam",
        "pause_status": "UNPAUSED",
    }


def test_the_fires_cover_exactly_the_hours_outside_working_hours() -> None:
    nights = fires(JOBS["apps_stop_nights"]["schedule"]["quartz_cron_expression"])
    weekends = fires(JOBS["apps_stop_weekends"]["schedule"]["quartz_cron_expression"])
    assert not nights & weekends  # no hour fires twice
    week = nights | weekends
    assert week == expected_window()
    assert len(week) == 7 * 24 - 5 * 12 == 108
    assert not {(day, hour) for day, hour in week if day in WEEKDAYS and hour in WORKING_HOURS}


def test_serverless_with_nothing_installed_as_the_deployer_with_failure_mail_to_victor_only() -> None:
    for job in JOBS.values():
        assert (
            "run_as" not in job
        )  # the target's, the deploy principal: the mail sender may not stop another user's app
        assert job["email_notifications"] == {"on_failure": ["victor@cauchy.io"]}
        assert "webhook_notifications" not in job and "notification_settings" not in job
        assert job["environments"] == [{"environment_key": "stop", "spec": {"environment_version": "6"}}]
        assert "job_clusters" not in job and "parameters" not in job
        assert job["max_concurrent_runs"] == 1 and job["timeout_seconds"] < 3600  # done before the next hour
        assert job["tasks"] == [
            {
                "task_key": "stop_apps",
                "environment_key": "stop",
                "max_retries": 0,  # the next hour's run is the retry
                "spark_python_task": {"python_file": "../src/jobs/stop_apps.py"},  # no --dry-run, no --profile
            }
        ]
    assert (FILE.parent / "../src/jobs/stop_apps.py").resolve().is_file()


def test_the_file_is_included() -> None:
    bundle = yaml.safe_load((ROOT / "databricks.yml").read_text("utf-8"))
    assert "resources/apps_stop.job.yml" in bundle["include"]
