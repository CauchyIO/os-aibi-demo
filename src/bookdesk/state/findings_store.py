"""
Where findings live, behind the state seam (`bookdesk/state/db.py`): the DuckDB file
`data/out/app-state.duckdb` in dev (the file the TypeScript store wrote, so old rows read back), and
Lakebase on Databricks. The table is migration 0001, its resolution column 0003; the SQL below is
plain and positional so both engines accept it.
"""

from __future__ import annotations

import builtins
import json
from pathlib import Path
from typing import Any, Protocol

from bookdesk.api_types import Finding, FindingResolution, FindingStatus
from bookdesk.state.db import DuckDbStateDb, StateDb, execute, fetch_all

COLUMNS = [
    "finding_id",
    "profile",
    "agent_key",
    "agent_name",
    "severity",
    "title",
    "explanation",
    "proposal",
    "evidence_json",
    "rows_json",
    "query_keys_json",
    "detected_at",
    "as_of_month",
    "status",
    "report_path",
    "authored_by",
    "thread_key",
    "resolution_json",
]


class FindingsStore(Protocol):
    def insert(self, finding: Finding) -> None: ...

    def exists(self, profile: str, agent_key: str, title: str, as_of_month: str | None) -> bool:
        """The same agent, profile and title as of the same month is the same finding; keep one."""
        ...

    def list(self, profile: str, limit: int = 100) -> list[Finding]: ...

    def get(self, finding_id: str) -> Finding | None: ...

    def for_agent(self, profile: str, agent_key: str, status: FindingStatus = "new") -> builtins.list[Finding]:
        """Every finding of one agent for one bank at a status, the threads its next run checks."""
        ...

    def set_resolution(self, finding_id: str, resolution: FindingResolution | None) -> None:
        """Record on a thread's latest finding that its condition no longer holds; None reopens the thread."""
        ...

    def set_status(self, finding_id: str, status: FindingStatus) -> bool: ...

    def set_report_path(self, finding_id: str, report_path: str) -> None: ...

    def clear(self, profile: str | None = None) -> None: ...

    def close(self) -> None: ...


def to_finding(row: dict[str, Any]) -> Finding:
    def s(k: str) -> str | None:
        return None if row.get(k) is None else str(row[k])

    return Finding(
        finding_id=str(row["finding_id"]),
        profile=str(row["profile"]),
        agent_key=str(row["agent_key"]),
        agent_name=str(row["agent_name"]),
        severity=str(row["severity"]),  # type: ignore[arg-type]
        title=str(row["title"]),
        explanation=str(row["explanation"]),
        proposal=str(row["proposal"]),
        evidence=json.loads(str(row["evidence_json"])),
        rows=json.loads(str(row["rows_json"])),
        query_keys=json.loads(str(row["query_keys_json"])),
        detected_at=str(row["detected_at"]),
        as_of_month=s("as_of_month"),
        status=str(row["status"]),  # type: ignore[arg-type]
        report_path=s("report_path"),
        authored_by=s("authored_by") or "rules",
        thread_key=s("thread_key") or str(row["agent_key"]),
        resolution=FindingResolution.model_validate_json(str(row["resolution_json"]))
        if row.get("resolution_json")
        else None,
    )


def _resolution_json(resolution: FindingResolution | None) -> str | None:
    if resolution is None:
        return None
    return json.dumps(resolution.model_dump(by_alias=True), ensure_ascii=False, separators=(",", ":"))


class SqlFindingsStore:
    """The findings store over either driver; the database belongs to whoever opened it."""

    def __init__(self, db: StateDb, owns_db: bool = False) -> None:
        self.db = db
        self._owns_db = owns_db

    @classmethod
    def open_duckdb(cls, path: Path | str) -> SqlFindingsStore:
        """A store on its own DuckDB file (tests, the CLI's --state-db), migrated."""
        from bookdesk.state.migrate import apply_migrations

        db = DuckDbStateDb.open(path)
        apply_migrations(db)
        return cls(db, owns_db=True)

    def insert(self, f: Finding) -> None:
        values: dict[str, Any] = {
            "finding_id": f.finding_id,
            "profile": f.profile,
            "agent_key": f.agent_key,
            "agent_name": f.agent_name,
            "severity": f.severity,
            "title": f.title,
            "explanation": f.explanation,
            "proposal": f.proposal,
            "evidence_json": json.dumps(
                [e.model_dump() for e in f.evidence], ensure_ascii=False, separators=(",", ":")
            ),
            "rows_json": json.dumps(f.rows, ensure_ascii=False, separators=(",", ":")),
            "query_keys_json": json.dumps(f.query_keys, ensure_ascii=False, separators=(",", ":")),
            "detected_at": f.detected_at,
            "as_of_month": f.as_of_month,
            "status": f.status,
            "report_path": f.report_path,
            "authored_by": f.authored_by,
            "thread_key": f.thread_key,
            "resolution_json": _resolution_json(f.resolution),
        }
        placeholders = ", ".join("?" for _ in COLUMNS)
        execute(
            self.db,
            f"INSERT INTO findings ({', '.join(COLUMNS)}) VALUES ({placeholders})",
            [values[c] for c in COLUMNS],
        )

    def exists(self, profile: str, agent_key: str, title: str, as_of_month: str | None) -> bool:
        rows = fetch_all(
            self.db,
            "SELECT COUNT(*) AS c FROM findings WHERE profile = ? AND agent_key = ? AND title = ? "
            "AND COALESCE(as_of_month, '') = ?",
            [profile, agent_key, title, as_of_month or ""],
        )
        return int(rows[0]["c"]) > 0

    def list(self, profile: str, limit: int = 100) -> list[Finding]:
        capped = max(1, min(limit, 500))
        rows = fetch_all(
            self.db,
            f"SELECT {', '.join(COLUMNS)} FROM findings WHERE profile = ? ORDER BY detected_at DESC LIMIT {capped}",
            [profile],
        )
        return [to_finding(r) for r in rows]

    def get(self, finding_id: str) -> Finding | None:
        rows = fetch_all(self.db, f"SELECT {', '.join(COLUMNS)} FROM findings WHERE finding_id = ?", [finding_id])
        return to_finding(rows[0]) if rows else None

    def for_agent(self, profile: str, agent_key: str, status: FindingStatus = "new") -> builtins.list[Finding]:
        rows = fetch_all(
            self.db,
            f"SELECT {', '.join(COLUMNS)} FROM findings WHERE profile = ? AND agent_key = ? AND status = ? "
            "ORDER BY detected_at DESC",
            [profile, agent_key, status],
        )
        return [to_finding(r) for r in rows]

    def set_resolution(self, finding_id: str, resolution: FindingResolution | None) -> None:
        execute(
            self.db,
            "UPDATE findings SET resolution_json = ? WHERE finding_id = ?",
            [_resolution_json(resolution), finding_id],
        )

    def set_status(self, finding_id: str, status: FindingStatus) -> bool:
        execute(self.db, "UPDATE findings SET status = ? WHERE finding_id = ?", [status, finding_id])
        return self.get(finding_id) is not None

    def set_report_path(self, finding_id: str, report_path: str) -> None:
        execute(self.db, "UPDATE findings SET report_path = ? WHERE finding_id = ?", [report_path, finding_id])

    def clear(self, profile: str | None = None) -> None:
        if profile:
            execute(self.db, "DELETE FROM findings WHERE profile = ?", [profile])
        else:
            execute(self.db, "DELETE FROM findings")

    def close(self) -> None:
        if self._owns_db:
            self.db.close()
