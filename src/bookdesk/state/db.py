"""
The storage seam of the app's own state: one interface, two drivers. In dev a DuckDB file
(`data/out/app-state.duckdb`, next to the bank files, never inside them); on Databricks Postgres on
Lakebase through the app's `postgres` resource (`bookdesk/state/postgres.py`). Everything above it
writes plain SQL in the subset both engines accept (`TEXT`, `INTEGER`, `BOOLEAN`, `CREATE ... IF NOT
EXISTS`, `ON CONFLICT ... DO UPDATE`) with `?` positional parameters, and a store never knows which
engine it runs on. The design is `docs/research/dashboards-design.md` § Storage.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Iterator, Mapping, Sequence
from contextlib import AbstractContextManager, contextmanager
from pathlib import Path
from typing import Any, Literal, Protocol

import duckdb

log = logging.getLogger(__name__)

Engine = Literal["duckdb", "postgres"]
Params = Sequence[object]


class StateConfigError(Exception):
    """The environment names a backend the app cannot open; the app does not start without its state."""


class StateSession(Protocol):
    """One transaction: every statement in it commits together or not at all."""

    def execute(self, sql: str, params: Params = ()) -> None: ...

    def fetch_all(self, sql: str, params: Params = ()) -> list[dict[str, Any]]: ...


class StateDb(Protocol):
    @property
    def engine(self) -> Engine: ...

    @property
    def location(self) -> str:
        """Where the state is, for a log line; never a credential."""
        ...

    def session(self) -> AbstractContextManager[StateSession]: ...

    def ensure_schema(self) -> None:
        """The owner's step before the migrations: the namespace the tables go in exists."""
        ...

    def close(self) -> None: ...


def fetch_all(db: StateDb, sql: str, params: Params = ()) -> list[dict[str, Any]]:
    with db.session() as s:
        return s.fetch_all(sql, params)


def execute(db: StateDb, sql: str, params: Params = ()) -> None:
    with db.session() as s:
        s.execute(sql, params)


def _connect_with_retry(path: str, attempts: int = 50, pause: float = 0.1) -> duckdb.DuckDBPyConnection:
    """Another process may hold the file for a moment (the CLI next to the API): wait for it, briefly."""
    for attempt in range(attempts):
        try:
            return duckdb.connect(path)
        except duckdb.IOException as err:
            if "lock" not in str(err).lower() or attempt == attempts - 1:
                raise
            time.sleep(pause)
    raise duckdb.IOException(f"Could not open {path}")


class _DuckDbSession:
    def __init__(self, con: duckdb.DuckDBPyConnection) -> None:
        self._con = con

    def execute(self, sql: str, params: Params = ()) -> None:
        self._con.execute(sql, list(params))

    def fetch_all(self, sql: str, params: Params = ()) -> list[dict[str, Any]]:
        cur = self._con.execute(sql, list(params))
        columns = [d[0] for d in cur.description or []]
        return [dict(zip(columns, record, strict=True)) for record in cur.fetchall()]


class DuckDbStateDb:
    """
    DuckDB admits one writing process per file, so the connection is opened for each session and
    closed after it: the API, the agents CLI and a second pinned server share the dev file by taking
    turns. An in-memory database keeps its one connection, since closing it would drop the tables.
    """

    def __init__(self, path: Path | str) -> None:
        self._path = str(path)
        self._lock = threading.Lock()
        self._memory: duckdb.DuckDBPyConnection | None = (
            duckdb.connect(":memory:") if self._path == ":memory:" else None
        )

    @classmethod
    def open(cls, path: Path | str) -> DuckDbStateDb:
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        return cls(path)

    @property
    def engine(self) -> Engine:
        return "duckdb"

    @property
    def location(self) -> str:
        return self._path

    @contextmanager
    def session(self) -> Iterator[StateSession]:
        with self._lock:
            con = self._memory if self._memory is not None else _connect_with_retry(self._path)
            try:
                con.execute("BEGIN TRANSACTION")
                try:
                    yield _DuckDbSession(con)
                except BaseException:
                    con.execute("ROLLBACK")
                    raise
                con.execute("COMMIT")
            finally:
                if self._memory is None:
                    con.close()

    def ensure_schema(self) -> None:
        """DuckDB keeps the tables in the file's own `main` schema."""

    def close(self) -> None:
        with self._lock:
            if self._memory is not None:
                self._memory.close()
                self._memory = None


def state_backend(env: Mapping[str, str]) -> Engine:
    """`STATE_BACKEND` when set; else Postgres when the platform injected `PGHOST` (the app's `postgres` resource)."""
    chosen = (env.get("STATE_BACKEND") or "").strip().lower()
    if chosen in ("duckdb", "postgres"):
        return chosen  # type: ignore[return-value]
    if chosen:
        raise StateConfigError(f"STATE_BACKEND must be duckdb or postgres, not {chosen!r}")
    return "postgres" if env.get("PGHOST") else "duckdb"


def open_state_db(env: Mapping[str, str], duckdb_path: Path | str, migrate: bool = True) -> StateDb:
    """
    The app's state database for this environment, migrated to the latest version unless told not to. The
    owner who migrates also grants the dashboard job's principal (`STATE_JOB_PRINCIPAL`) its access on
    Postgres (`bookdesk/state/job_access.py`, CAU-2164); a grant that fails is logged and the app starts,
    since the pages do not need it (fallback by design, memory-bank/SYSTEM-PATTERNS.md § Exceptions).
    """
    from bookdesk.state.job_access import JOB_PRINCIPAL_ENV, grant_job_access
    from bookdesk.state.migrate import apply_migrations
    from bookdesk.state.postgres import PostgresStateDb

    db: StateDb = PostgresStateDb.from_env(env) if state_backend(env) == "postgres" else DuckDbStateDb.open(duckdb_path)
    if migrate:
        apply_migrations(db)
        principal = (env.get(JOB_PRINCIPAL_ENV) or "").strip()
        if principal and isinstance(db, PostgresStateDb):
            try:
                log.info("state: %s", grant_job_access(db, principal))
            except Exception as err:  # the app serves its pages without the job's grant; the log says why
                log.error("state: the dashboard job's grant failed (%s: %s)", type(err).__name__, err)
    return db
