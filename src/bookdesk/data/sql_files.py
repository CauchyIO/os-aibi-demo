"""
Saved queries: one file per key, the filename the key, AppKit's layout. The queries every bank
share sit under config/queries/; a bank's own sit under its app folder's queries/. Parameters are
`:name` placeholders declared with `-- @param name TYPE` comments, also AppKit's convention, so the
files move to Databricks unchanged.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

PARAM_LINE = re.compile(r"^--\s*@param\s+(\w+)\s+(\w+)(?:\s*=\s*(.+))?\s*$", re.MULTILINE)
_TABLE = re.compile(r"\b(?:FROM|JOIN)\s+([a-z_][a-z0-9_]*)", re.IGNORECASE)


@dataclass(frozen=True)
class QueryParam:
    name: str
    type: str
    default: str | None = None


@dataclass(frozen=True)
class SavedQuery:
    key: str
    sql: str
    params: list[QueryParam] = field(default_factory=list)


def parse_query(key: str, sql: str) -> SavedQuery:
    params = [
        QueryParam(name=m.group(1), type=m.group(2).upper(), default=m.group(3).strip() if m.group(3) else None)
        for m in PARAM_LINE.finditer(sql)
    ]
    return SavedQuery(key=key, sql=sql, params=params)


def load_queries(directory: Path) -> dict[str, SavedQuery]:
    out: dict[str, SavedQuery] = {}
    for file in sorted(directory.iterdir()):
        if file.suffix != ".sql":
            continue
        out[file.stem] = parse_query(file.stem, file.read_text(encoding="utf-8"))
    return out


@dataclass(frozen=True)
class QueryCatalog:
    """The saved queries per bank: the shared ones and each bank's own. A bank never sees another's."""

    shared: Mapping[str, SavedQuery]
    by_bank: Mapping[str, Mapping[str, SavedQuery]] = field(default_factory=dict)

    @classmethod
    def load(cls, shared_dir: Path, bank_dirs: Mapping[str, Path]) -> QueryCatalog:
        """The shared folder and each bank's `queries/` folder (absent when a bank has none of its own)."""
        shared = load_queries(shared_dir)
        by_bank: dict[str, dict[str, SavedQuery]] = {}
        for bank, directory in bank_dirs.items():
            own = load_queries(directory) if directory.is_dir() else {}
            clash = sorted(set(own) & set(shared))
            if clash:
                raise ValueError(f"{bank}'s queries/ repeats shared queries: {', '.join(clash)}")
            by_bank[bank] = own
        return cls(shared, by_bank)

    def for_bank(self, bank: str) -> dict[str, SavedQuery]:
        return {**self.shared, **self.by_bank.get(bank, {})}

    def get(self, bank: str, key: str) -> SavedQuery | None:
        return self.by_bank.get(bank, {}).get(key) or self.shared.get(key)

    def keys(self) -> set[str]:
        """Every key any bank can run."""
        out = set(self.shared)
        for own in self.by_bank.values():
            out |= set(own)
        return out

    def __len__(self) -> int:
        return len(self.keys())


def as_catalog(queries: QueryCatalog | Mapping[str, SavedQuery]) -> QueryCatalog:
    """A plain mapping is a catalog of shared queries only (tests, a one-off run)."""
    return queries if isinstance(queries, QueryCatalog) else QueryCatalog(dict(queries))


def referenced_tables(sql: str) -> list[str]:
    """The table names a query reads; used by the migration script and its test."""
    return sorted({m.group(1).lower() for m in _TABLE.finditer(sql)})


def coerce(value: object, type_name: str) -> object:
    """A parameter value as the declared type wants it; what `-- @param` says, the engine gets."""
    if type_name in ("INT", "BIGINT", "SMALLINT", "TINYINT"):
        text = str(value)
        try:
            return int(text)
        except ValueError:
            return int(float(text))
    if type_name in ("DOUBLE", "FLOAT", "DECIMAL", "NUMERIC"):
        return float(str(value))
    if type_name == "BOOLEAN":
        return value is True or value == "true"
    return str(value)
