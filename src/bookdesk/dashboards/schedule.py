"""
"Schedule the interpretation" (CAU-2163): the user picks the frequency (daily, weekly on a
weekday, monthly on a day), the time in a time zone and the recipients; the row it writes in
`dashboard_schedules` carries `next_run_at` in UTC, which the hourly job (CAU-2164) compares with
the clock. Days of the month stop at 28 so every month has the day. Which day's data a run reads
is `run_as_of`: the last closed month before the run, never after the bank's data window.
"""

from __future__ import annotations

import re
from datetime import UTC, date, datetime, time, timedelta
from typing import Annotated, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator, model_validator

from bookdesk.okr.compute import shift_month

Frequency = Literal["daily", "weekly", "monthly"]
MAX_RECIPIENTS = 10
_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class ScheduleInput(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    frequency: Frequency
    weekday: int | None = Field(default=None, ge=1, le=7)  # ISO: 1 is Monday
    day_of_month: int | None = Field(default=None, ge=1, le=28)
    time_of_day: Annotated[str, StringConstraints(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")]
    timezone: str
    recipients: list[str] = Field(min_length=1, max_length=MAX_RECIPIENTS)

    @field_validator("timezone")
    @classmethod
    def _zone(cls, v: str) -> str:
        try:
            ZoneInfo(v)
        except (ZoneInfoNotFoundError, ValueError) as err:
            raise ValueError(f"not an IANA time zone: {v!r}") from err
        return v

    @field_validator("recipients")
    @classmethod
    def _addresses(cls, v: list[str]) -> list[str]:
        out: list[str] = []
        for raw in v:
            address = raw.strip().lower()
            if not _EMAIL.match(address):
                raise ValueError(f"not an email address: {raw!r}")
            if address not in out:
                out.append(address)
        return out

    @model_validator(mode="after")
    def _shape(self) -> ScheduleInput:
        if self.frequency == "weekly" and (self.weekday is None or self.day_of_month is not None):
            raise ValueError("a weekly schedule names a weekday and no day of the month")
        if self.frequency == "monthly" and (self.day_of_month is None or self.weekday is not None):
            raise ValueError("a monthly schedule names a day of the month and no weekday")
        if self.frequency == "daily" and (self.weekday is not None or self.day_of_month is not None):
            raise ValueError("a daily schedule names neither a weekday nor a day of the month")
        return self


def _runs_on(s: ScheduleInput, day: date) -> bool:
    if s.frequency == "weekly":
        return day.isoweekday() == s.weekday
    if s.frequency == "monthly":
        return day.day == s.day_of_month
    return True


def next_run_at(s: ScheduleInput, after: datetime) -> datetime:
    """The first scheduled moment strictly after `after` (aware), in UTC."""
    if after.tzinfo is None:
        raise ValueError("after must be timezone-aware")
    zone = ZoneInfo(s.timezone)
    hour, minute = (int(p) for p in s.time_of_day.split(":"))
    day = after.astimezone(zone).date()
    for _ in range(62):
        if _runs_on(s, day):
            moment = datetime.combine(day, time(hour, minute), tzinfo=zone).astimezone(UTC)
            if moment > after:
                return moment
        day += timedelta(days=1)
    raise RuntimeError("no run within 62 days")  # unreachable for a valid schedule


def run_as_of(run_at: datetime, window_to: str) -> str:
    """The month a run reads: the last closed month before the run, capped at the bank's last data month."""
    previous = shift_month(run_at.astimezone(UTC).strftime("%Y-%m"), -1)
    return min(previous, window_to)


def utc_iso(moment: datetime) -> str:
    """The stored form of a moment: ISO 8601 in UTC with milliseconds and a Z."""
    return moment.astimezone(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")
