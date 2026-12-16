"""
Versioned SQL migrations for the state seam. Databricks documents no migrations tool for Lakebase
(docs/research/lakebase.md § 5), so the files under `migrations/` (`NNNN_name.sql`, statements
ending in `;` at the end of a line, `--` comment lines) are applied in order at startup, each in one
transaction with its row in `schema_migrations`. Only the app migrates: it owns the schema. A job
reading the same database calls `require_migrated` and refuses to run on an older schema.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from bookdesk.state.db import StateDb, fetch_all

MIGRATIONS_DIR = Path(__file__).parent / "migrations"
_NAME = re.compile(r"^(\d{4})_([a-z0-9_]+)\.sql$")

LEDGER = """CREATE TABLE IF NOT EXISTS schema_migrations (
  version INTEGER PRIMARY KEY,
  name TEXT NOT NULL,
  applied_at TEXT NOT NULL
)"""


@dataclass(frozen=True)
class Migration:
    version: int
    name: str
    statements: list[str]


def split_statements(text: str) -> list[str]:
    """Statements end with `;` at the end of a line; `--` lines are comments. No `;` inside a literal."""
    statements: list[str] = []
    current: list[str] = []
    for raw in text.splitlines():
        line = raw.rstrip()
        if not line.strip() or line.lstrip().startswith("--"):
            continue
        if line.endswith(";"):
            current.append(line[:-1])
            statements.append("\n".join(current).strip())
            current = []
        else:
            current.append(line)
    if "\n".join(current).strip():
        raise ValueError("The last statement does not end with ';'")
    return statements


def load_migrations(directory: Path = MIGRATIONS_DIR) -> list[Migration]:
    out: list[Migration] = []
    for path in sorted(directory.glob("*.sql")):
        m = _NAME.match(path.name)
        if not m:
            raise ValueError(f"Migration file name must look like 0001_name.sql: {path.name}")
        out.append(Migration(int(m.group(1)), m.group(2), split_statements(path.read_text(encoding="utf-8"))))
    versions = [m.version for m in out]
    if versions != list(range(1, len(out) + 1)):
        raise ValueError(f"Migrations must be numbered 1..n without gaps: {versions}")
    return out


def applied_versions(db: StateDb) -> set[int]:
    return {int(r["version"]) for r in fetch_all(db, "SELECT version FROM schema_migrations")}


def apply_migrations(db: StateDb, directory: Path = MIGRATIONS_DIR) -> list[int]:
    """Applies every pending migration in order; returns the versions applied now."""
    db.ensure_schema()
    with db.session() as s:
        s.execute(LEDGER)
    done = applied_versions(db)
    applied: list[int] = []
    for m in load_migrations(directory):
        if m.version in done:
            continue
        with db.session() as s:
            for statement in m.statements:
                s.execute(statement)
            s.execute(
                "INSERT INTO schema_migrations (version, name, applied_at) VALUES (?, ?, ?)",
                [m.version, m.name, datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")],
            )
        applied.append(m.version)
    return applied


def require_migrated(db: StateDb, directory: Path = MIGRATIONS_DIR) -> None:
    """For a reader that does not own the schema (a job): the app must have applied every migration first."""
    expected = {m.version for m in load_migrations(directory)}
    try:
        done = applied_versions(db)
    except Exception as err:  # no ledger at all: the app never started on this database
        raise RuntimeError("The state database has no schema_migrations; start the app once first") from err
    missing = sorted(expected - done)
    if missing:
        raise RuntimeError(f"The state database lacks migrations {missing}; start the app once to apply them")
