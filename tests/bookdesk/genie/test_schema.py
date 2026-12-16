"""
The schema the models read (CAU-2185): the statement names each engine's comment columns, the rows become tables
with their comments, and the text stays inside its cap. The recorded rows under `fixtures/schema/` are what the
statement returns from the generated DuckDB files, which carry the data dictionary; a test holds them to the files
when they are there. Ask's prompt carries every comment whole, within `MAX_ASK_SCHEMA_CHARS`.

Re-record after a dictionary change: `uv run python tests/bookdesk/genie/test_schema.py` (needs `bankgen all`).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import pytest

from bookdesk.api_types import Row
from bookdesk.banks import banks, query_catalog
from bookdesk.config import DATA_OUT_DIR
from bookdesk.data.duckdb_query_service import DuckDbQueryService, default_duckdb_paths
from bookdesk.genie import CuratedGenie, ModelGenie
from bookdesk.genie.model_genie import MAX_ASK_SCHEMA_CHARS
from bookdesk.genie.schema import (
    NOTE_LIMITS,
    SchemaColumn,
    SchemaTable,
    brief,
    read_schema,
    schema_statement,
    schema_tables,
    schema_text,
)
from bookdesk.profiles import ProfileKey

pytestmark = pytest.mark.unit

RECORDED = Path(__file__).resolve().parents[1] / "fixtures" / "schema"
BANKS: tuple[ProfileKey, ...] = ("cauchy",)


def recorded_rows(bank: str) -> list[Row]:
    rows: list[Row] = json.loads((RECORDED / f"{bank}.json").read_text(encoding="utf-8"))
    return rows


def live_rows(bank: ProfileKey) -> list[Row]:
    service = DuckDbQueryService(default_duckdb_paths(DATA_OUT_DIR), query_catalog())
    try:
        return service.run_sql(bank, schema_statement("duckdb"))
    finally:
        service.close()


class SchemaService:
    """Answers the schema statement with the recorded rows, the value hints with one value, the month span."""

    source = "duckdb"

    def __init__(self, bank: str) -> None:
        self.rows = recorded_rows(bank)

    def run_query(self, profile: ProfileKey, query_key: str, parameters: dict[str, Any] | None = None) -> list[Row]:
        return []

    def run_sql(self, profile: ProfileKey, sql: str, parameters: dict[str, Any] | None = None) -> list[Row]:
        if sql == schema_statement("duckdb"):
            return self.rows
        if "MIN(month)" in sql:
            return [{"f": "2024-10", "t": "2026-09"}]
        return [{"v": "x"}]

    def close(self) -> None:
        pass


def test_the_statement_reads_each_engines_comment_columns() -> None:
    duck, warehouse = schema_statement("duckdb"), schema_statement("databricks")
    assert "c.column_comment AS column_comment" in duck and "t.table_comment AS table_comment" in duck
    assert "c.comment AS column_comment" in warehouse and "t.comment AS table_comment" in warehouse
    for statement in (duck, warehouse):
        assert "WHERE c.table_schema = current_schema()" in statement


def test_rows_become_tables_and_a_missing_comment_reads_as_none() -> None:
    tables = schema_tables(
        [
            {"table_name": "loans", "column_name": "loan_id", "data_type": "VARCHAR", "table_comment": "One per loan."},
            {"table_name": "loans", "column_name": "ltv", "data_type": "DOUBLE", "column_comment": "Loan to value."},
            {"table_name": "regions", "column_name": "region_id", "data_type": "VARCHAR", "table_comment": None},
        ]
    )
    assert tables["loans"] == SchemaTable(
        "loans", "One per loan.", (SchemaColumn("loan_id", "varchar"), SchemaColumn("ltv", "double", "Loan to value."))
    )
    assert tables["regions"].comment == "" and tables["regions"].columns[0].comment == ""


def test_brief_keeps_whole_sentences_or_whole_words() -> None:
    text = "One row per loan. Amounts in EUR. Joins: customer_id = customers.customer_id."
    assert brief(text, None) == text and brief(text, len(text)) == text
    assert brief(text, 40) == "One row per loan. Amounts in EUR."
    assert brief("Signed amount from the customer's view", 20) == "Signed amount from…"
    assert brief(text, 0) == ""


def test_the_text_shortens_the_comments_to_fit_and_falls_back_to_names_and_types() -> None:
    long_note = "A sentence that explains a column. " * 8
    tables = {
        f"t{i}": SchemaTable(
            f"t{i}", "Table note. " * 30, tuple(SchemaColumn(f"c{j}", "double", long_note) for j in range(10))
        )
        for i in range(5)
    }
    whole = schema_text(tables, 10**6)
    assert whole.count(long_note.strip()) == 50
    for cap in (20_000, 8_000, 3_000):
        text = schema_text(tables, cap)
        assert len(text) <= cap and text.count("- c9 double") == 5
    names_only = schema_text(tables, 10)
    assert names_only.splitlines()[:2] == ["t0:", "- c0 double"]
    assert schema_text(tables, 10**6, keep=["t3"]).startswith("t3: Table note.")
    assert NOTE_LIMITS[0] == (None, None) and NOTE_LIMITS[-1] == (0, 0)


@pytest.mark.parametrize("bank", BANKS)
def test_the_recorded_rows_are_what_the_duckdb_file_returns(bank: ProfileKey, have_data: bool) -> None:
    if not have_data:
        pytest.skip("no generated data (data/out/<bank>.duckdb)")
    assert live_rows(bank) == recorded_rows(bank)


@pytest.mark.parametrize("bank", BANKS)
def test_the_ask_prompt_carries_every_comment_whole_within_its_cap(bank: ProfileKey) -> None:
    rows = recorded_rows(bank)
    assert len(rows) == 188 and all(r["column_comment"] and r["table_comment"] for r in rows)
    service = SchemaService(bank)
    questions = {key: b.questions for key, b in banks().items()}
    genie = ModelGenie(service, None, CuratedGenie(service, questions))  # type: ignore[arg-type]
    notes = genie._schema(bank)
    prompt = genie._system_prompt(bank, notes)
    assert len(notes.tables) <= MAX_ASK_SCHEMA_CHARS
    tables = read_schema(service, bank)  # type: ignore[arg-type]
    for table in tables.values():
        assert f"{table.name}: {table.comment}" in prompt
        for column in table.columns:
            assert f"- {column.name} {column.type}: {column.comment}" in prompt


def record() -> None:
    RECORDED.mkdir(parents=True, exist_ok=True)
    for bank in BANKS:
        path = RECORDED / f"{bank}.json"
        lines = ",\n".join(json.dumps(row, ensure_ascii=False) for row in live_rows(bank))
        path.write_text(f"[\n{lines}\n]\n", encoding="utf-8")
        print(f"wrote {path}")


if __name__ == "__main__":
    record()
    sys.exit(0)
