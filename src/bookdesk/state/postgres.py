"""
The Postgres driver of the state seam, for Lakebase on Databricks (and any Postgres in a test).

On Databricks Apps the `postgres` app resource injects `PGHOST`, `PGPORT`, `PGDATABASE`, `PGUSER`
(the app's service principal) and `PGSSLMODE`, and no password: the app mints a one-hour OAuth
token for the endpoint named by `LAKEBASE_ENDPOINT` (`value_from: postgres`, the endpoint path) with
`w.postgres.generate_database_credential`, as its own principal. Lakebase checks the token only at
login, so one connection is kept and a new token is minted whenever it has to reconnect. A plain
Postgres (the laptop, a test container) takes `PGPASSWORD` or a conninfo string instead.

The tables live in the schema `bookdesk`, created by the app's migrations (`ensure_schema`), so the
app's principal owns it (`CAN_CONNECT_AND_CREATE` lets it create, not use others' schemas:
docs/research/lakebase.md § 3).
"""

from __future__ import annotations

import re
import threading
import time
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from typing import Any

import psycopg
from psycopg import sql as pgsql
from psycopg.rows import dict_row

from bookdesk.state.db import Engine, Params, StateConfigError, StateSession

DEFAULT_SCHEMA = "bookdesk"
_IDENT = re.compile(r"^[a-z_][a-z0-9_]{0,62}$")
_PRE_PING_AFTER_S = 60.0  # an idle connection may have been closed by a scale to zero: check before use

PasswordSource = Callable[[], str]


def to_psycopg(sql: str) -> str:
    """`?` placeholders to psycopg's `%s`, outside string literals; a literal `%` doubled."""
    out: list[str] = []
    in_literal = False
    for ch in sql:
        if ch == "'":
            in_literal = not in_literal
            out.append(ch)
        elif ch == "%":
            out.append("%%")
        elif ch == "?" and not in_literal:
            out.append("%s")
        else:
            out.append(ch)
    return "".join(out)


class LakebaseCredential:
    """An OAuth token for one Lakebase endpoint, minted by the Databricks SDK as the running principal."""

    def __init__(self, endpoint: str, client: Any | None = None) -> None:
        self.endpoint = endpoint
        self._client = client

    def __call__(self) -> str:
        if self._client is None:
            from databricks.sdk import WorkspaceClient

            self._client = WorkspaceClient()
        credential = self._client.postgres.generate_database_credential(endpoint=self.endpoint)
        token = getattr(credential, "token", None)
        if not token:
            raise StateConfigError(f"Lakebase returned no credential for {self.endpoint}")
        return str(token)


class _PostgresSession:
    def __init__(self, conn: psycopg.Connection[dict[str, Any]]) -> None:
        self._conn = conn

    def execute(self, sql: str, params: Params = ()) -> None:
        self._conn.execute(to_psycopg(sql), list(params))

    def fetch_all(self, sql: str, params: Params = ()) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = self._conn.execute(to_psycopg(sql), list(params)).fetchall()
        return rows


class PostgresStateDb:
    def __init__(
        self,
        conninfo: str = "",
        connect_kwargs: Mapping[str, Any] | None = None,
        password: PasswordSource | None = None,
        schema: str = DEFAULT_SCHEMA,
        describe: str = "postgres",
    ) -> None:
        if not _IDENT.match(schema):
            raise StateConfigError(f"Not a plain schema name: {schema!r}")
        self._conninfo = conninfo
        self._kwargs = dict(connect_kwargs or {})
        self._password = password
        self.schema = schema
        self._describe = describe
        self._lock = threading.Lock()
        self._conn: psycopg.Connection[dict[str, Any]] | None = None
        self._last_used = 0.0

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> PostgresStateDb:
        """The app's database from the variables the `postgres` resource injects (or a developer sets)."""
        host = env.get("PGHOST")
        if not host:
            raise StateConfigError("STATE_BACKEND is postgres but PGHOST is not set")
        endpoint = env.get("LAKEBASE_ENDPOINT")
        if not endpoint and not env.get("PGPASSWORD"):
            raise StateConfigError(
                "PGHOST is set but neither LAKEBASE_ENDPOINT (value_from: postgres) nor PGPASSWORD is: "
                "the app cannot authenticate to its state database"
            )
        kwargs: dict[str, Any] = {"host": host, "connect_timeout": 30}
        for key, var in (("port", "PGPORT"), ("dbname", "PGDATABASE"), ("user", "PGUSER")):
            if env.get(var):
                kwargs[key] = env[var]
        kwargs["sslmode"] = env.get("PGSSLMODE") or ("require" if endpoint else "prefer")
        kwargs["application_name"] = env.get("PGAPPNAME") or "bookdesk"
        password: PasswordSource | None = LakebaseCredential(endpoint) if endpoint else None
        if password is None:
            kwargs["password"] = env["PGPASSWORD"]
        where = f"{'lakebase' if endpoint else 'postgres'} {host}/{kwargs.get('dbname', '')}"
        return cls(
            connect_kwargs=kwargs, password=password, schema=env.get("STATE_SCHEMA") or DEFAULT_SCHEMA, describe=where
        )

    @classmethod
    def for_job(cls, endpoint: str, database: str, client: Any | None = None) -> PostgresStateDb:
        """
        A job's connection (CAU-2164; docs/research/lakebase.md § 4): the endpoint's host from
        `postgres.get_endpoint`, the running principal's name as the Postgres user (a service principal's
        application id), and its OAuth token from `generate_database_credential`, minted again whenever it
        reconnects. `client` is the job's `WorkspaceClient` (on a laptop, a CLI profile's).
        """
        if client is None:
            from databricks.sdk import WorkspaceClient

            client = WorkspaceClient()
        status = client.postgres.get_endpoint(name=endpoint).status
        hosts = status.hosts if status is not None else None
        host = hosts.host if hosts is not None else None
        user = client.current_user.me().user_name
        if not host or not user:
            raise StateConfigError(f"Lakebase endpoint {endpoint} gave no host, or the principal no name")
        kwargs: dict[str, Any] = {
            "host": host,
            "dbname": database,
            "user": user,
            "sslmode": "require",
            "connect_timeout": 30,
            "application_name": "bookdesk-job",
        }
        return cls(
            connect_kwargs=kwargs,
            password=LakebaseCredential(endpoint, client),
            describe=f"lakebase {host}/{database} as {user}",
        )

    @property
    def engine(self) -> Engine:
        return "postgres"

    @property
    def location(self) -> str:
        return f"{self._describe} (schema {self.schema})"

    def _connect(self) -> psycopg.Connection[dict[str, Any]]:
        kwargs = dict(self._kwargs)
        if self._password is not None:
            kwargs["password"] = self._password()
        conn = psycopg.connect(self._conninfo, row_factory=dict_row, autocommit=False, **kwargs)
        conn.execute(pgsql.SQL("SET search_path TO {}").format(pgsql.Identifier(self.schema)))
        conn.commit()
        return conn

    def _connection(self) -> psycopg.Connection[dict[str, Any]]:
        conn = self._conn
        if conn is not None and not conn.closed and not conn.broken:
            if time.monotonic() - self._last_used < _PRE_PING_AFTER_S:
                return conn
            try:
                conn.execute("SELECT 1")
                conn.rollback()
                return conn
            except psycopg.Error:
                pass
        if conn is not None:
            conn.close()
        self._conn = self._connect()
        return self._conn

    @contextmanager
    def session(self) -> Iterator[StateSession]:
        with self._lock:
            conn = self._connection()
            try:
                with conn.transaction():
                    yield _PostgresSession(conn)
            finally:
                self._last_used = time.monotonic()

    def ensure_schema(self) -> None:
        """
        The owner's step, run by the migrations: create the schema if it is missing. Postgres checks
        CREATE on the database before `IF NOT EXISTS`, so a reader (a job's own role with USAGE and
        DML on the schema) never runs it and connects without that privilege.
        """
        with self._lock:
            conn = self._connection()
            with conn.transaction():
                exists = conn.execute("SELECT 1 FROM pg_namespace WHERE nspname = %s", [self.schema]).fetchall()
                if not exists:
                    conn.execute(pgsql.SQL("CREATE SCHEMA {}").format(pgsql.Identifier(self.schema)))

    def drop_schema(self) -> None:
        """Tests only: remove the schema and everything in it."""
        with self._lock:
            conn = self._connection()
            with conn.transaction():
                conn.execute(pgsql.SQL("DROP SCHEMA IF EXISTS {} CASCADE").format(pgsql.Identifier(self.schema)))

    def close(self) -> None:
        with self._lock:
            if self._conn is not None:
                self._conn.close()
                self._conn = None
