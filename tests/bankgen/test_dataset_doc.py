"""
`docs/TECHNICAL-DESIGN.md` § Data states the dataset's parameters (CAU-2180): the window, the seed and
the customer count are held to the generator's constants, and the row counts to the DuckDB files the
generator wrote (skipped when `data/out` holds none, as on a fresh clone before `bankgen all`).
"""

from __future__ import annotations

import re
from pathlib import Path

import duckdb
import pytest

from bankgen.calendar import N_MONTHS, WINDOW_END, WINDOW_START
from bankgen.generate import DEFAULT_CUSTOMERS, DEFAULT_SEED

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[2]
DOC = ROOT / "docs" / "TECHNICAL-DESIGN.md"
OUT = ROOT / "data" / "out"


def table() -> dict[str, str]:
    """The § Data parameter table: first column to Cauchy Bank."""
    text = DOC.read_text(encoding="utf-8")
    section = text[text.index("\n## Data\n") : text.index("\n## The bundle")]
    rows: dict[str, str] = {}
    for line in section.splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) == 2 and cells[0] not in ("Parameter", "---"):
            rows[cells[0]] = cells[1]
    return rows


def number(cell: str) -> int:
    return int(cell.replace(",", ""))


def test_the_window_seed_and_customers_are_the_generators() -> None:
    rows = table()
    window = f"{WINDOW_START.isoformat()} to {WINDOW_END.isoformat()}, {N_MONTHS} months"
    assert rows["Window"] == window
    assert rows["As-of month the pages show"] == WINDOW_END.strftime("%Y-%m")
    assert rows["Seed (`DEFAULT_SEED`)"] == str(DEFAULT_SEED)
    assert number(rows["Customers"]) == DEFAULT_CUSTOMERS


@pytest.mark.skipif(not (OUT / "cauchy.duckdb").is_file(), reason="no generated data")
def test_the_row_counts_are_the_duckdb_files() -> None:
    rows = table()
    counted = {k: v for k, v in rows.items() if re.fullmatch(r"`\w+` rows", k)}
    assert len(counted) == 12
    with duckdb.connect(str(OUT / "cauchy.duckdb"), read_only=True) as con:
        assert number(rows["Customers"]) == con.execute("SELECT COUNT(*) FROM customers").fetchone()[0]
        for label, cell in counted.items():
            t = label.split("`")[1]
            (n,) = con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()  # type: ignore[misc]
            assert number(cell) == n, t
