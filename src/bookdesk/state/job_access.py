"""
What the dashboard job's run-as principal may do in the app's state database (CAU-2164), granted by
the app, which owns schema `bookdesk` (`docs/research/lakebase.md` § 3): USAGE on the schema, SELECT
on the dashboards, their versions and the migration ledger (`require_migrated`), SELECT and UPDATE on
the schedules (the job marks them), and SELECT, INSERT, UPDATE and DELETE on the runs (the job starts,
finishes, records and prunes them). Nothing else: no share, no conversation, no finding.

The role itself is the bundle's (`resources/lakebase.yml`, `postgres_roles.mail_sender`): an app
principal's role has no CREATEROLE on Lakebase (`databricks postgres list-roles`, 2026-10-20), and
`databricks_create_role` needs it. While the role is absent the app grants nothing and says so; Postgres
GRANT is idempotent, so every start grants again and a new table of this list is covered.
"""

from __future__ import annotations

import re

from bookdesk.state.db import StateConfigError
from bookdesk.state.postgres import PostgresStateDb

# The variable the app's config carries: the job principal's application id (resources/apps.yml)
JOB_PRINCIPAL_ENV = "STATE_JOB_PRINCIPAL"
APPLICATION_ID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")

JOB_GRANTS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("SELECT", ("dashboards", "dashboard_versions", "schema_migrations")),
    ("SELECT, UPDATE", ("dashboard_schedules",)),
    ("SELECT, INSERT, UPDATE, DELETE", ("dashboard_runs",)),
)


def _ident(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def grant_statements(schema: str, principal: str) -> list[str]:
    """The GRANTs, in order, for a checked schema name and application id."""
    role = _ident(principal)
    out = [f"GRANT USAGE ON SCHEMA {_ident(schema)} TO {role}"]
    for privileges, tables in JOB_GRANTS:
        names = ", ".join(f"{_ident(schema)}.{_ident(t)}" for t in tables)
        out.append(f"GRANT {privileges} ON TABLE {names} TO {role}")
    return out


def grant_job_access(db: PostgresStateDb, principal: str) -> str:
    """Grants the job principal's role its access, in one transaction; returns what it did, for the log."""
    if not APPLICATION_ID.match(principal):
        raise StateConfigError(f"{JOB_PRINCIPAL_ENV} is not a service principal's application id: {principal!r}")
    with db.session() as s:
        if not s.fetch_all("SELECT 1 AS found FROM pg_roles WHERE rolname = ?", [principal]):
            return (
                f"no Postgres role {principal} yet, nothing granted; the bundle's postgres_roles.mail_sender "
                "creates it at deploy, and the next start grants"
            )
        for statement in grant_statements(db.schema, principal):
            s.execute(statement)
    return f"granted {principal} the dashboard job's access in schema {db.schema}"
