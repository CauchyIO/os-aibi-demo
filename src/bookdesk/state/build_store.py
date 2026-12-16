"""
The background dashboard builds (CAU-2184) over the state seam: one row per build and its status lines
(migration 0004). The owner reads their own builds only; another user's, or another bank's, reads as
absent. A cancel marks the row at once, so the page says so without waiting for the build's thread,
and a result that arrives after it is dropped (`finish` only moves a running build). A running build
whose row has not moved for `STALE_AFTER_S` (the app restarted, or the thread died) reads as failed. One
conversation runs one build at a time: `start` claims the conversation's `running_key` (migration 0005) in the
same statement that inserts the row, so two simultaneous starts cannot both run (CAU-2203, OA-154).
"""

from __future__ import annotations

import json
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from bookdesk.dashboards.schedule import utc_iso
from bookdesk.state.db import StateDb, fetch_all

BuildStatus = Literal["running", "succeeded", "clarifying", "failed", "cancelled"]
# longer than the longest model turn (`anthropic_model.TOOL_TURN_TIMEOUT_S`, 300 s) a build may wait on
STALE_AFTER_S = 330
STALE_TEXT = "The build stopped without finishing (the app restarted or the build hung); start it again."


class BuildNotFoundError(LookupError):
    pass


class BuildAlreadyRunningError(Exception):
    """The conversation already has a running build: the second start inserted nothing."""


@dataclass(frozen=True)
class BuildEventRow:
    seq: int
    created_at: str
    agent: str
    round_no: int
    kind: str
    line: str


@dataclass(frozen=True)
class BuildRow:
    build_id: str
    profile: str
    owner_email: str
    conversation_id: str
    dashboard_id: str | None
    status: BuildStatus
    agent: str | None
    round_no: int
    cost: dict[str, Any]
    error: str | None
    started_at: str
    updated_at: str
    finished_at: str | None


def _row(r: dict[str, Any]) -> BuildRow:
    return BuildRow(
        build_id=r["build_id"],
        profile=r["profile"],
        owner_email=r["owner_email"],
        conversation_id=r["conversation_id"],
        dashboard_id=r["dashboard_id"],
        status=r["status"],
        agent=r["agent"],
        round_no=int(r["round_no"]),
        cost=json.loads(r["cost_json"]),
        error=r["error"],
        started_at=r["started_at"],
        updated_at=r["updated_at"],
        finished_at=r["finished_at"],
    )


class BuildStore:
    def __init__(
        self,
        db: StateDb,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        new_id: Callable[[], str] = lambda: uuid.uuid4().hex,
    ) -> None:
        self.db = db
        self._clock = clock
        self._new_id = new_id

    def _now(self) -> str:
        return utc_iso(self._clock())

    def start(self, profile: str, owner: str, conversation_id: str, dashboard_id: str | None) -> BuildRow:
        """A new running build, or `BuildAlreadyRunningError` when the conversation runs one (a stale one is ended
        first, as a read ends it)."""
        self.running_in(profile, owner, conversation_id)  # ends a stale build that still holds the conversation
        build_id = self._new_id()
        now = self._now()
        with self.db.session() as s:
            inserted = s.fetch_all(
                "INSERT INTO dashboard_builds (build_id, profile, owner_email, conversation_id, dashboard_id, status, "
                "agent, round_no, cost_json, error, started_at, updated_at, finished_at, running_key) "
                "VALUES (?, ?, ?, ?, ?, 'running', NULL, 1, '{}', NULL, ?, ?, NULL, ?) "
                "ON CONFLICT DO NOTHING RETURNING build_id",
                [
                    build_id,
                    profile,
                    owner,
                    conversation_id,
                    dashboard_id,
                    now,
                    now,
                    _running_key(profile, owner, conversation_id),
                ],
            )
        if not inserted:
            raise BuildAlreadyRunningError(conversation_id)
        return self.get(profile, build_id, owner)

    def get(
        self, profile: str, build_id: str, owner: str, on_stale: Callable[[BuildRow], None] | None = None
    ) -> BuildRow:
        """The owner's build; a running one that stopped moving is ended here, once, and `on_stale` hears of it."""
        rows = fetch_all(
            self.db,
            "SELECT * FROM dashboard_builds WHERE build_id = ? AND profile = ? AND owner_email = ?",
            [build_id, profile, owner],
        )
        if not rows:
            raise BuildNotFoundError(build_id)
        row = _row(rows[0])
        if row.status == "running" and self._stale(row):
            if self.finish(build_id, "failed", STALE_TEXT) and on_stale is not None:
                on_stale(row)
            return self.get(profile, build_id, owner)
        return row

    def _stale(self, row: BuildRow) -> bool:
        updated = datetime.fromisoformat(row.updated_at.replace("Z", "+00:00"))
        return self._clock() - updated > timedelta(seconds=STALE_AFTER_S)

    def running_in(
        self, profile: str, owner: str, conversation_id: str, on_stale: Callable[[BuildRow], None] | None = None
    ) -> BuildRow | None:
        """The conversation's build still running, if any (the page resumes it after a reload)."""
        rows = fetch_all(
            self.db,
            "SELECT * FROM dashboard_builds WHERE profile = ? AND owner_email = ? AND conversation_id = ? "
            "AND status = 'running' ORDER BY started_at DESC",
            [profile, owner, conversation_id],
        )
        for r in rows:
            row = self.get(profile, r["build_id"], owner, on_stale)  # ends a stale one
            if row.status == "running":
                return row
        return None

    def latest_in(self, profile: str, owner: str, conversation_id: str) -> str | None:
        rows = fetch_all(
            self.db,
            "SELECT build_id FROM dashboard_builds WHERE profile = ? AND owner_email = ? AND conversation_id = ? "
            "ORDER BY started_at DESC LIMIT 1",
            [profile, owner, conversation_id],
        )
        return str(rows[0]["build_id"]) if rows else None

    def running_count(self) -> int:
        """Builds running now in this app, leaving out stale rows nobody has read since they stopped moving."""
        cutoff = utc_iso(self._clock() - timedelta(seconds=STALE_AFTER_S))
        rows = fetch_all(
            self.db,
            "SELECT COUNT(*) AS n FROM dashboard_builds WHERE status = 'running' AND updated_at > ?",
            [cutoff],
        )
        return int(rows[0]["n"]) if rows else 0

    def add_event(self, build_id: str, agent: str, round_no: int, kind: str, line: str, cost: dict[str, Any]) -> None:
        now = self._now()
        with self.db.session() as s:
            last = s.fetch_all("SELECT MAX(seq) AS last FROM dashboard_build_events WHERE build_id = ?", [build_id])
            seq = int(last[0]["last"]) + 1 if last and last[0]["last"] is not None else 1
            s.execute(
                "INSERT INTO dashboard_build_events (build_id, seq, created_at, agent, round_no, kind, line) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                [build_id, seq, now, agent, round_no, kind, line],
            )
            s.execute(
                "UPDATE dashboard_builds SET agent = ?, round_no = ?, cost_json = ?, updated_at = ? "
                "WHERE build_id = ? AND status = 'running'",
                [agent, round_no, json.dumps(cost), now, build_id],
            )

    def events(self, build_id: str, after: int = 0) -> list[BuildEventRow]:
        rows = fetch_all(
            self.db,
            "SELECT * FROM dashboard_build_events WHERE build_id = ? AND seq > ? ORDER BY seq",
            [build_id, after],
        )
        return [
            BuildEventRow(int(r["seq"]), r["created_at"], r["agent"], int(r["round_no"]), r["kind"], r["line"])
            for r in rows
        ]

    def is_cancelled(self, build_id: str) -> bool:
        rows = fetch_all(self.db, "SELECT status FROM dashboard_builds WHERE build_id = ?", [build_id])
        return bool(rows) and rows[0]["status"] == "cancelled"

    def cancel(self, profile: str, build_id: str, owner: str) -> BuildRow:
        row = self.get(profile, build_id, owner)
        if row.status == "running":
            self.finish(build_id, "cancelled", None)
        return self.get(profile, build_id, owner)

    def finish(self, build_id: str, status: BuildStatus, error: str | None, cost: dict[str, Any] | None = None) -> bool:
        """
        Moves a running build to its end; False when it had already ended (cancelled first, or stale). The
        update is conditional on `running` and says whether it moved the row, so a cancel and the build's own
        end never both win.
        """
        now = self._now()
        with self.db.session() as s:
            moved = s.fetch_all(
                "UPDATE dashboard_builds SET status = ?, error = ?, cost_json = COALESCE(?, cost_json), "
                "updated_at = ?, finished_at = ?, running_key = NULL WHERE build_id = ? AND status = 'running' "
                "RETURNING build_id",
                [status, error, json.dumps(cost) if cost is not None else None, now, now, build_id],
            )
        return bool(moved)


def _running_key(profile: str, owner: str, conversation_id: str) -> str:
    return f"{profile}|{owner}|{conversation_id}"
