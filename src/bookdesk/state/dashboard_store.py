"""
Personal dashboards over the state seam: the dashboards, their versions, shares, schedules, runs and
the conversations that build them (migration 0002; docs/research/dashboards-design.md § Tables).

Authorization lives here, because the app connects to Lakebase as its own principal and Postgres
cannot tell users apart (docs/research/lakebase.md § 3): a dashboard is private to its owner until
the owner shares it with named users of this app or with everyone in it (`*`); a viewer reads, only
the owner writes. A dashboard the reader may not see reads as absent, so its existence does not leak.
Every write carries `owner_email`: the caller passes the actor, or the store takes the signed-in
user (`acting_email`, X-Forwarded-Email; locally DEVELOPER_EMAIL). A job passes `SCHEDULE` instead.
"""

from __future__ import annotations

import json
import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal

from bookdesk.dashboards.schedule import ScheduleInput, next_run_at, utc_iso
from bookdesk.dashboards.spec import KEEP_RUNS, DashboardSpec, WrittenBy, canonical_json, parse_spec, spec_hash
from bookdesk.state.actor import acting_email, normalise_email
from bookdesk.state.db import StateDb, StateSession, fetch_all

EVERYONE = "*"  # a share with everyone in this bank's app
SCHEDULE = "schedule"  # `triggered_by` of a run the job started
Role = Literal["owner", "viewer"]
RunKind = Literal["build", "manual", "schedule"]
RunStatus = Literal["running", "succeeded", "partial", "failed"]
ChatRole = Literal["user", "assistant", "tool"]


class DashboardNotFoundError(LookupError):
    """No such dashboard, or not one the reader may see."""


class NotOwnerError(PermissionError):
    """Only the owner changes a dashboard, its shares, its schedule or its conversation."""


@dataclass(frozen=True)
class Dashboard:
    dashboard_id: str
    profile: str
    owner_email: str
    title: str
    question: str
    current_version: int
    created_at: str
    updated_at: str
    spec: DashboardSpec
    role: Role


@dataclass(frozen=True)
class DashboardSummary:
    dashboard_id: str
    owner_email: str
    title: str
    question: str
    current_version: int
    updated_at: str
    role: Role
    shared_with: list[str]
    schedule_active: bool
    next_run_at: str | None
    last_run_at: str | None


@dataclass(frozen=True)
class Version:
    version: int
    written_by: str
    note: str | None
    created_at: str
    spec: DashboardSpec


@dataclass(frozen=True)
class Schedule:
    dashboard_id: str
    profile: str
    owner_email: str
    frequency: str
    weekday: int | None
    day_of_month: int | None
    time_of_day: str
    timezone: str
    recipients: list[str]
    active: bool
    next_run_at: str | None
    last_run_at: str | None
    last_run_id: str | None


@dataclass(frozen=True)
class Run:
    run_id: str
    dashboard_id: str
    version: int
    profile: str
    owner_email: str
    kind: str
    triggered_by: str
    as_of: str
    started_at: str
    finished_at: str | None
    status: str
    results: list[dict[str, Any]] | None
    error: str | None
    latency_ms: int | None
    interpretation: str | None
    interpretation_authored_by: str | None
    model: str | None
    input_tokens: int | None
    output_tokens: int | None
    recipients: list[str] | None
    sent_at: str | None


@dataclass(frozen=True)
class ChatMessage:
    message_id: str
    conversation_id: str
    seq: int
    owner_email: str
    dashboard_id: str | None
    role: str
    content: Any
    created_at: str


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _opt_int(v: Any) -> int | None:
    return None if v is None else int(v)


def _run(row: dict[str, Any]) -> Run:
    return Run(
        run_id=row["run_id"],
        dashboard_id=row["dashboard_id"],
        version=int(row["version"]),
        profile=row["profile"],
        owner_email=row["owner_email"],
        kind=row["kind"],
        triggered_by=row["triggered_by"],
        as_of=row["as_of"],
        started_at=row["started_at"],
        finished_at=row["finished_at"],
        status=row["status"],
        results=None if row["results_json"] is None else json.loads(row["results_json"]),
        error=row["error"],
        latency_ms=_opt_int(row["latency_ms"]),
        interpretation=row["interpretation"],
        interpretation_authored_by=row["interpretation_authored_by"],
        model=row["model"],
        input_tokens=_opt_int(row["input_tokens"]),
        output_tokens=_opt_int(row["output_tokens"]),
        recipients=None if row["recipients_json"] is None else json.loads(row["recipients_json"]),
        sent_at=row["sent_at"],
    )


def _schedule(row: dict[str, Any]) -> Schedule:
    return Schedule(
        dashboard_id=row["dashboard_id"],
        profile=row["profile"],
        owner_email=row["owner_email"],
        frequency=row["frequency"],
        weekday=_opt_int(row["weekday"]),
        day_of_month=_opt_int(row["day_of_month"]),
        time_of_day=row["time_of_day"],
        timezone=row["timezone"],
        recipients=json.loads(row["recipients_json"]),
        active=bool(row["active"]),
        next_run_at=row["next_run_at"],
        last_run_at=row["last_run_at"],
        last_run_id=row["last_run_id"],
    )


# a dashboard is visible in its own bank's app only, to its owner or to whom it is shared with
_VISIBLE = (
    "d.profile = ? AND d.archived_at IS NULL AND (d.owner_email = ? OR EXISTS (SELECT 1 FROM dashboard_shares s "
    "WHERE s.dashboard_id = d.dashboard_id AND s.grantee IN (?, '*')))"
)


class DashboardStore:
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

    @staticmethod
    def _actor(actor: str | None) -> str:
        return normalise_email(actor) if actor else acting_email()

    # ---- reads -------------------------------------------------------------------------------

    def _visible_row(self, s: StateSession, viewer: str, profile: str, dashboard_id: str) -> dict[str, Any]:
        rows = s.fetch_all(
            f"SELECT d.* FROM dashboards d WHERE d.dashboard_id = ? AND {_VISIBLE}",
            [dashboard_id, profile, viewer, viewer],
        )
        if not rows:
            raise DashboardNotFoundError(dashboard_id)
        return rows[0]

    def _owned_row(self, s: StateSession, actor: str, profile: str, dashboard_id: str) -> dict[str, Any]:
        row = self._visible_row(s, actor, profile, dashboard_id)
        if row["owner_email"] != actor:
            raise NotOwnerError(dashboard_id)
        return row

    def get(self, profile: str, dashboard_id: str, viewer: str | None = None) -> Dashboard:
        who = self._actor(viewer)
        with self.db.session() as s:
            row = self._visible_row(s, who, profile, dashboard_id)
            spec_rows = s.fetch_all(
                "SELECT spec_json FROM dashboard_versions WHERE dashboard_id = ? AND version = ?",
                [dashboard_id, row["current_version"]],
            )
        return Dashboard(
            dashboard_id=row["dashboard_id"],
            profile=row["profile"],
            owner_email=row["owner_email"],
            title=row["title"],
            question=row["question"],
            current_version=int(row["current_version"]),
            created_at=row["created_at"],
            updated_at=row["updated_at"],
            spec=parse_spec(spec_rows[0]["spec_json"]),
            role="owner" if row["owner_email"] == who else "viewer",
        )

    def list_for(self, profile: str, viewer: str | None = None) -> list[DashboardSummary]:
        """The reader's own dashboards and those shared with them in this bank's app, newest first."""
        who = self._actor(viewer)
        with self.db.session() as s:
            rows = s.fetch_all(
                f"SELECT d.*, sc.active AS schedule_active, sc.next_run_at, "
                f"(SELECT MAX(r.started_at) FROM dashboard_runs r WHERE r.dashboard_id = d.dashboard_id) "
                f"AS last_run_at "
                f"FROM dashboards d LEFT JOIN dashboard_schedules sc ON sc.dashboard_id = d.dashboard_id "
                f"WHERE {_VISIBLE} ORDER BY d.updated_at DESC",
                [profile, who, who],
            )
            shares = s.fetch_all(
                "SELECT dashboard_id, grantee FROM dashboard_shares WHERE profile = ? ORDER BY grantee", [profile]
            )
        shared: dict[str, list[str]] = {}
        for r in shares:
            shared.setdefault(r["dashboard_id"], []).append(r["grantee"])
        return [
            DashboardSummary(
                dashboard_id=r["dashboard_id"],
                owner_email=r["owner_email"],
                title=r["title"],
                question=r["question"],
                current_version=int(r["current_version"]),
                updated_at=r["updated_at"],
                role="owner" if r["owner_email"] == who else "viewer",
                shared_with=shared.get(r["dashboard_id"], []) if r["owner_email"] == who else [],
                schedule_active=bool(r["schedule_active"]),
                next_run_at=r["next_run_at"] if r["schedule_active"] else None,
                last_run_at=r["last_run_at"],
            )
            for r in rows
        ]

    def versions(self, profile: str, dashboard_id: str, viewer: str | None = None) -> list[Version]:
        who = self._actor(viewer)
        with self.db.session() as s:
            self._visible_row(s, who, profile, dashboard_id)
            rows = s.fetch_all(
                "SELECT version, written_by, note, created_at, spec_json FROM dashboard_versions "
                "WHERE dashboard_id = ? ORDER BY version DESC",
                [dashboard_id],
            )
        return [
            Version(int(r["version"]), r["written_by"], r["note"], r["created_at"], parse_spec(r["spec_json"]))
            for r in rows
        ]

    # ---- writes by the owner -------------------------------------------------------------------

    def create(
        self, spec: DashboardSpec, written_by: WrittenBy, note: str | None = None, actor: str | None = None
    ) -> Dashboard:
        owner = self._actor(actor)
        dashboard_id = self._new_id()
        now = self._now()
        with self.db.session() as s:
            s.execute(
                "INSERT INTO dashboards (dashboard_id, profile, owner_email, title, question, current_version, "
                "created_at, updated_at, archived_at) VALUES (?, ?, ?, ?, ?, 1, ?, ?, NULL)",
                [dashboard_id, spec.profile, owner, spec.title, spec.question, now, now],
            )
            self._insert_version(s, dashboard_id, 1, spec, owner, written_by, note, now)
        return self.get(spec.profile, dashboard_id, owner)

    def _insert_version(
        self,
        s: StateSession,
        dashboard_id: str,
        version: int,
        spec: DashboardSpec,
        owner: str,
        written_by: str,
        note: str | None,
        now: str,
    ) -> None:
        s.execute(
            "INSERT INTO dashboard_versions (dashboard_id, version, profile, owner_email, spec_json, spec_hash, "
            "written_by, note, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [dashboard_id, version, spec.profile, owner, canonical_json(spec), spec_hash(spec), written_by, note, now],
        )

    def save_version(
        self,
        dashboard_id: str,
        spec: DashboardSpec,
        written_by: WrittenBy,
        note: str | None = None,
        actor: str | None = None,
    ) -> Dashboard:
        """A changed specification becomes the next version; an unchanged one changes nothing."""
        owner = self._actor(actor)
        now = self._now()
        with self.db.session() as s:
            # looked up in the specification's bank: a dashboard of another bank reads as absent
            row = self._owned_row(s, owner, spec.profile, dashboard_id)
            current = int(row["current_version"])
            last = s.fetch_all(
                "SELECT spec_hash FROM dashboard_versions WHERE dashboard_id = ? AND version = ?",
                [dashboard_id, current],
            )
            if not last or last[0]["spec_hash"] != spec_hash(spec):
                self._insert_version(s, dashboard_id, current + 1, spec, owner, written_by, note, now)
                s.execute(
                    "UPDATE dashboards SET current_version = ?, title = ?, question = ?, updated_at = ? "
                    "WHERE dashboard_id = ?",
                    [current + 1, spec.title, spec.question, now, dashboard_id],
                )
        return self.get(spec.profile, dashboard_id, owner)

    def archive(self, profile: str, dashboard_id: str, actor: str | None = None) -> None:
        """Delete, as the user sees it: the dashboard and its schedule stop; rows stay for the record."""
        owner = self._actor(actor)
        now = self._now()
        with self.db.session() as s:
            self._owned_row(s, owner, profile, dashboard_id)
            s.execute(
                "UPDATE dashboards SET archived_at = ?, updated_at = ? WHERE dashboard_id = ?", [now, now, dashboard_id]
            )
            s.execute(
                "UPDATE dashboard_schedules SET active = FALSE, updated_at = ? WHERE dashboard_id = ?",
                [now, dashboard_id],
            )

    def share(self, profile: str, dashboard_id: str, grantees: Sequence[str], actor: str | None = None) -> list[str]:
        """Replaces who may read the dashboard: addresses in this app, or `*` for everyone in it; empty is private."""
        owner = self._actor(actor)
        wanted = sorted({g.strip() if g.strip() == EVERYONE else normalise_email(g) for g in grantees} - {owner, ""})
        now = self._now()
        with self.db.session() as s:
            row = self._owned_row(s, owner, profile, dashboard_id)
            have = {
                r["grantee"]
                for r in s.fetch_all("SELECT grantee FROM dashboard_shares WHERE dashboard_id = ?", [dashboard_id])
            }
            for grantee in sorted(have - set(wanted)):
                s.execute(
                    "DELETE FROM dashboard_shares WHERE dashboard_id = ? AND grantee = ?", [dashboard_id, grantee]
                )
            for grantee in wanted:
                if grantee not in have:
                    s.execute(
                        "INSERT INTO dashboard_shares (dashboard_id, grantee, profile, owner_email, created_at) "
                        "VALUES (?, ?, ?, ?, ?)",
                        [dashboard_id, grantee, row["profile"], owner, now],
                    )
        return wanted

    def shares(self, profile: str, dashboard_id: str, actor: str | None = None) -> list[str]:
        owner = self._actor(actor)
        with self.db.session() as s:
            self._owned_row(s, owner, profile, dashboard_id)
            rows = s.fetch_all(
                "SELECT grantee FROM dashboard_shares WHERE dashboard_id = ? ORDER BY grantee", [dashboard_id]
            )
        return [r["grantee"] for r in rows]

    # ---- schedules -----------------------------------------------------------------------------

    def set_schedule(
        self, profile: str, dashboard_id: str, schedule: ScheduleInput, actor: str | None = None
    ) -> Schedule:
        owner = self._actor(actor)
        moment = self._clock()
        now = utc_iso(moment)
        upcoming = utc_iso(next_run_at(schedule, moment))
        with self.db.session() as s:
            row = self._owned_row(s, owner, profile, dashboard_id)
            s.execute(
                "INSERT INTO dashboard_schedules (dashboard_id, profile, owner_email, frequency, weekday, "
                "day_of_month, "
                "time_of_day, timezone, recipients_json, active, next_run_at, last_run_at, last_run_id, created_at, "
                "updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, TRUE, ?, NULL, NULL, ?, ?) "
                "ON CONFLICT (dashboard_id) DO UPDATE SET frequency = excluded.frequency, weekday = excluded.weekday, "
                "day_of_month = excluded.day_of_month, time_of_day = excluded.time_of_day, "
                "timezone = excluded.timezone, recipients_json = excluded.recipients_json, active = TRUE, "
                "next_run_at = excluded.next_run_at, updated_at = excluded.updated_at",
                [
                    dashboard_id,
                    row["profile"],
                    owner,
                    schedule.frequency,
                    schedule.weekday,
                    schedule.day_of_month,
                    schedule.time_of_day,
                    schedule.timezone,
                    _json(schedule.recipients),
                    upcoming,
                    now,
                    now,
                ],
            )
        found = self.schedule(profile, dashboard_id, owner)
        assert found is not None
        return found

    def stop_schedule(self, profile: str, dashboard_id: str, actor: str | None = None) -> None:
        owner = self._actor(actor)
        now = self._now()
        with self.db.session() as s:
            self._owned_row(s, owner, profile, dashboard_id)
            s.execute(
                "UPDATE dashboard_schedules SET active = FALSE, next_run_at = NULL, updated_at = ? "
                "WHERE dashboard_id = ?",
                [now, dashboard_id],
            )

    def schedule(self, profile: str, dashboard_id: str, viewer: str | None = None) -> Schedule | None:
        who = self._actor(viewer)
        with self.db.session() as s:
            self._visible_row(s, who, profile, dashboard_id)
            rows = s.fetch_all("SELECT * FROM dashboard_schedules WHERE dashboard_id = ?", [dashboard_id])
        return _schedule(rows[0]) if rows else None

    def due_schedules(self, profile: str, now: datetime) -> list[Schedule]:
        """For the job: every active schedule of this bank whose next run is at or before now."""
        rows = fetch_all(
            self.db,
            "SELECT sc.* FROM dashboard_schedules sc JOIN dashboards d ON d.dashboard_id = sc.dashboard_id "
            "WHERE sc.profile = ? AND sc.active = TRUE AND sc.next_run_at <= ? AND d.archived_at IS NULL "
            "ORDER BY sc.next_run_at",
            [profile, utc_iso(now)],
        )
        return [_schedule(r) for r in rows]

    def mark_schedule_ran(self, dashboard_id: str, run_id: str, ran_at: datetime) -> Schedule:
        """For the job: the run is recorded and the next one computed from the schedule's own rule."""
        with self.db.session() as s:
            rows = s.fetch_all("SELECT * FROM dashboard_schedules WHERE dashboard_id = ?", [dashboard_id])
            if not rows:
                raise DashboardNotFoundError(dashboard_id)
            sc = _schedule(rows[0])
            rule = ScheduleInput(
                frequency=sc.frequency,  # type: ignore[arg-type]
                weekday=sc.weekday,
                day_of_month=sc.day_of_month,
                time_of_day=sc.time_of_day,
                timezone=sc.timezone,
                recipients=sc.recipients,
            )
            s.execute(
                "UPDATE dashboard_schedules SET last_run_at = ?, last_run_id = ?, next_run_at = ?, updated_at = ? "
                "WHERE dashboard_id = ?",
                [utc_iso(ran_at), run_id, utc_iso(next_run_at(rule, ran_at)), utc_iso(ran_at), dashboard_id],
            )
            rows = s.fetch_all("SELECT * FROM dashboard_schedules WHERE dashboard_id = ?", [dashboard_id])
        return _schedule(rows[0])

    # ---- runs ----------------------------------------------------------------------------------

    def spec_for_run(self, profile: str, dashboard_id: str) -> tuple[str, int, DashboardSpec]:
        """For a refresh: the owner, the current version and its specification (start_run makes the owner check)."""
        with self.db.session() as s:
            rows = s.fetch_all(
                "SELECT d.owner_email, d.current_version, v.spec_json FROM dashboards d JOIN dashboard_versions v "
                "ON v.dashboard_id = d.dashboard_id AND v.version = d.current_version "
                "WHERE d.dashboard_id = ? AND d.profile = ? AND d.archived_at IS NULL",
                [dashboard_id, profile],
            )
        if not rows:
            raise DashboardNotFoundError(dashboard_id)
        r = rows[0]
        return r["owner_email"], int(r["current_version"]), parse_spec(r["spec_json"])

    def start_run(
        self,
        profile: str,
        dashboard_id: str,
        kind: RunKind,
        as_of: str,
        actor: str | None = None,
        version: int | None = None,
    ) -> Run:
        """
        A build or "Refresh now" by the owner (`actor`), or a scheduled run (`kind="schedule"`, no actor).
        `version` is the one the caller is about to run (default: the current one), so a save in between
        cannot make the run record a version it did not run.
        """
        triggered_by = SCHEDULE if kind == "schedule" else self._actor(actor)
        run_id = self._new_id()
        now = self._now()
        with self.db.session() as s:
            row = (
                s.fetch_all(
                    "SELECT * FROM dashboards WHERE dashboard_id = ? AND profile = ? AND archived_at IS NULL",
                    [dashboard_id, profile],
                )
                if kind == "schedule"
                else [self._owned_row(s, triggered_by, profile, dashboard_id)]
            )
            if not row:
                raise DashboardNotFoundError(dashboard_id)
            d = row[0]
            s.execute(
                "INSERT INTO dashboard_runs (run_id, dashboard_id, version, profile, owner_email, kind, triggered_by, "
                "as_of, started_at, status) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'running')",
                [
                    run_id,
                    dashboard_id,
                    int(d["current_version"]) if version is None else version,
                    d["profile"],
                    d["owner_email"],
                    kind,
                    triggered_by,
                    as_of,
                    now,
                ],
            )
        return self.run(run_id)

    def finish_run(
        self,
        run_id: str,
        status: RunStatus,
        results: list[dict[str, Any]],
        error: str | None = None,
        latency_ms: int | None = None,
        keep: int = KEEP_RUNS,
    ) -> Run:
        now = self._now()
        with self.db.session() as s:
            s.execute(
                "UPDATE dashboard_runs SET status = ?, results_json = ?, error = ?, latency_ms = ?, finished_at = ? "
                "WHERE run_id = ?",
                [status, _json(results), error, latency_ms, now, run_id],
            )
            rows = s.fetch_all("SELECT dashboard_id FROM dashboard_runs WHERE run_id = ?", [run_id])
            if rows:
                dashboard_id = rows[0]["dashboard_id"]
                s.execute(
                    "DELETE FROM dashboard_runs WHERE dashboard_id = ? AND run_id NOT IN (SELECT run_id FROM "
                    "dashboard_runs WHERE dashboard_id = ? ORDER BY started_at DESC, run_id DESC LIMIT ?)",
                    [dashboard_id, dashboard_id, keep],
                )
        return self.run(run_id)

    def record_interpretation(
        self,
        run_id: str,
        text: str,
        authored_by: str,
        model: str | None,
        input_tokens: int | None,
        output_tokens: int | None,
    ) -> Run:
        """For the job (CAU-2164): the interpretation it wrote for this run, and what the model cost."""
        with self.db.session() as s:
            s.execute(
                "UPDATE dashboard_runs SET interpretation = ?, interpretation_authored_by = ?, model = ?, "
                "input_tokens = ?, output_tokens = ? WHERE run_id = ?",
                [text, authored_by, model, input_tokens, output_tokens, run_id],
            )
        return self.run(run_id)

    def record_cost(self, run_id: str, model: str | None, input_tokens: int | None, output_tokens: int | None) -> Run:
        """For a build (CAU-2162): what the agent's model cost; a scheduled run's interpretation cost goes here too."""
        with self.db.session() as s:
            s.execute(
                "UPDATE dashboard_runs SET model = ?, input_tokens = ?, output_tokens = ? WHERE run_id = ?",
                [model, input_tokens, output_tokens, run_id],
            )
        return self.run(run_id)

    def mark_sent(self, run_id: str, recipients: Sequence[str], sent_at: datetime) -> bool:
        """For the job: once per run; False when it was already sent (an interrupted run sends nothing twice)."""
        with self.db.session() as s:
            changed = s.fetch_all(
                "UPDATE dashboard_runs SET recipients_json = ?, sent_at = ? WHERE run_id = ? AND sent_at IS NULL "
                "RETURNING run_id",
                [_json(list(recipients)), utc_iso(sent_at), run_id],
            )
        return len(changed) == 1

    def version_spec(self, dashboard_id: str, version: int) -> DashboardSpec:
        """For the job (CAU-2164): the specification of one version, read from `dashboard_versions` alone, since the
        job's role may not read the shares a visibility check needs; never a route's read."""
        rows = fetch_all(
            self.db,
            "SELECT spec_json FROM dashboard_versions WHERE dashboard_id = ? AND version = ?",
            [dashboard_id, version],
        )
        if not rows:
            raise DashboardNotFoundError(dashboard_id)
        return parse_spec(rows[0]["spec_json"])

    def slot_run(self, dashboard_id: str, due_at: str) -> Run | None:
        """For the job (CAU-2164): the newest scheduled run started at or after the schedule's due moment, which is
        a run of the slot not yet marked; an earlier slot's runs started before it, since `next_run_at` moved past
        them when they were marked."""
        rows = fetch_all(
            self.db,
            "SELECT * FROM dashboard_runs WHERE dashboard_id = ? AND kind = 'schedule' AND started_at >= ? "
            "ORDER BY started_at DESC, run_id DESC LIMIT 1",
            [dashboard_id, due_at],
        )
        return _run(rows[0]) if rows else None

    def run(self, run_id: str) -> Run:
        rows = fetch_all(self.db, "SELECT * FROM dashboard_runs WHERE run_id = ?", [run_id])
        if not rows:
            raise LookupError(run_id)
        return _run(rows[0])

    def runs(self, profile: str, dashboard_id: str, viewer: str | None = None, limit: int = 10) -> list[Run]:
        who = self._actor(viewer)
        capped = max(1, min(limit, KEEP_RUNS))
        with self.db.session() as s:
            self._visible_row(s, who, profile, dashboard_id)
            rows = s.fetch_all(
                f"SELECT * FROM dashboard_runs WHERE dashboard_id = ? ORDER BY started_at DESC, run_id DESC "
                f"LIMIT {capped}",
                [dashboard_id],
            )
        return [_run(r) for r in rows]

    # ---- the conversation ----------------------------------------------------------------------

    def add_message(
        self,
        profile: str,
        conversation_id: str,
        role: ChatRole,
        content: Any,
        dashboard_id: str | None = None,
        actor: str | None = None,
    ) -> ChatMessage:
        owner = self._actor(actor)
        message_id = self._new_id()
        now = self._now()
        with self.db.session() as s:
            existing = s.fetch_all(
                "SELECT owner_email, profile, MAX(seq) AS last FROM chat_messages WHERE conversation_id = ? "
                "GROUP BY owner_email, profile",
                [conversation_id],
            )
            if any(r["owner_email"] != owner or r["profile"] != profile for r in existing):
                raise NotOwnerError(conversation_id)
            seq = (int(existing[0]["last"]) + 1) if existing else 1
            if dashboard_id is not None:
                self._owned_row(s, owner, profile, dashboard_id)
            s.execute(
                "INSERT INTO chat_messages (message_id, conversation_id, seq, profile, owner_email, dashboard_id, "
                "role, "
                "content_json, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                [message_id, conversation_id, seq, profile, owner, dashboard_id, role, _json(content), now],
            )
        return ChatMessage(message_id, conversation_id, seq, owner, dashboard_id, role, content, now)

    def conversation(self, profile: str, conversation_id: str, viewer: str | None = None) -> list[ChatMessage]:
        """The reader's own conversation in order; someone else's reads as empty."""
        who = self._actor(viewer)
        rows = fetch_all(
            self.db,
            "SELECT * FROM chat_messages WHERE conversation_id = ? AND profile = ? AND owner_email = ? ORDER BY seq",
            [conversation_id, profile, who],
        )
        return [
            ChatMessage(
                r["message_id"],
                r["conversation_id"],
                int(r["seq"]),
                r["owner_email"],
                r["dashboard_id"],
                r["role"],
                json.loads(r["content_json"]),
                r["created_at"],
            )
            for r in rows
        ]
