"""
CAU-2189 (OA-120): the client shows a value from the data as written unless the label dictionary knows it as a
code (`valueLabel` in `src/ui/lib/format.ts`), so "ING", "bunq" and "Zuid-Holland" keep their casing. A lowercase
`snake_case` code is humanised by rule; a single lowercase word is a code only if the dictionary says so. This
test holds the dictionary to the books: every single-word lowercase code in a code column of either bank's
generated data (skipped when the DuckDB files are absent), and every single word a saved query writes as a value,
has an entry, so no code reads in lowercase.
"""

from __future__ import annotations

import re
from pathlib import Path

import duckdb
import pytest

from bookdesk.config import DATA_OUT_DIR

pytestmark = pytest.mark.unit

FORMAT_TS = Path(__file__).resolve().parents[2] / "src" / "ui" / "lib" / "format.ts"
# columns that hold names, free text or identifiers, not codes: shown as written, or (region_id) never shown, since
# every query names a region by region_name
NAME_COLUMNS = {
    "region_id",
    "first_name",
    "last_name",
    "city",
    "email",
    "counterparty",
    "partner_name",
    "merchant_name",
    "region_name",
    "subdivision",
    "acquired_bank",
    "underwritten_by",
    "event_name",
    "description",
    "index_name",
}
SINGLE_WORD = re.compile(r"^[a-z]+$")
SNAKE = re.compile(r"^[a-z0-9]+(?:_[a-z0-9]+)+$")  # humanised by rule; the dictionary may still name it
MAX_CODES = 60  # a column with more distinct values than this holds names or identifiers, not codes


def dictionary_keys() -> set[str]:
    text = FORMAT_TS.read_text(encoding="utf-8")
    block = text[
        text.index("const LABELS: Record<string, string> = {") : text.index("\n};", text.index("const LABELS"))
    ]
    return set(re.findall(r'^\s+"?([a-z0-9_][^":]*)"?:', block, flags=re.M))


def test_the_dictionary_is_read() -> None:
    keys = dictionary_keys()
    assert {"savings", "ideal_invoice_scam", "current", "legacy", "by 2032"} <= keys and "bunq" not in keys


@pytest.mark.parametrize("bank", ["cauchy"])
def test_every_single_word_code_in_the_book_has_a_label(bank: str) -> None:
    if not (DATA_OUT_DIR / f"{bank}.duckdb").is_file():
        pytest.skip("no generated data under data/out")
    keys = dictionary_keys()
    con = duckdb.connect(str(DATA_OUT_DIR / f"{bank}.duckdb"), read_only=True)
    try:
        columns = con.execute(
            "SELECT table_name, column_name FROM information_schema.columns "
            "WHERE data_type = 'VARCHAR' AND table_schema = 'main'"
        ).fetchall()
        missing: set[tuple[str, str]] = set()
        for table, column in columns:
            if column in NAME_COLUMNS:
                continue
            values = con.execute(f'SELECT DISTINCT "{column}" FROM "{table}" LIMIT {MAX_CODES + 1}').fetchall()
            if len(values) > MAX_CODES:
                continue
            missing |= {(f"{table}.{column}", str(v)) for (v,) in values if v and SINGLE_WORD.match(str(v))}
    finally:
        con.close()
    unlabelled = sorted(m for m in missing if m[1] not in keys)
    assert unlabelled == [], unlabelled


@pytest.mark.parametrize("bank", ["cauchy"])
def test_every_all_lowercase_counterparty_has_a_label(bank: str) -> None:
    """A counterparty with no capital at all, other than a competitor bank, is a placeholder ("own account"), not a
    name ("van Daal NV")."""
    if not (DATA_OUT_DIR / f"{bank}.duckdb").is_file():
        pytest.skip("no generated data under data/out")
    con = duckdb.connect(str(DATA_OUT_DIR / f"{bank}.duckdb"), read_only=True)
    try:
        lower = {
            str(v)
            for (v,) in con.execute(
                # a competitor's name ("bunq") is a name however it is written
                "SELECT DISTINCT counterparty FROM transactions WHERE counterparty = lower(counterparty) "
                "AND regexp_matches(counterparty, '^[a-z]') AND category <> 'outflow_to_competitor'"
            ).fetchall()
        }
    finally:
        con.close()
    assert sorted(lower - dictionary_keys()) == []


def test_every_word_and_phrase_a_query_writes_has_a_label() -> None:
    repo = FORMAT_TS.parents[3]
    files = sorted((repo / "config" / "queries").glob("*.sql")) + sorted(
        (repo / "src" / "apps").glob("*/queries/*.sql")
    )
    # a word or phrase starting in lowercase; one starting with a digit ("2033 to 2038") reads as written
    pattern = r"(?:THEN|ELSE|COALESCE\([^,]+,) '([a-z][^']*)'"
    written = {w for f in files for w in re.findall(pattern, f.read_text(encoding="utf-8")) if not SNAKE.match(w)}
    assert written and sorted(written - dictionary_keys()) == []
