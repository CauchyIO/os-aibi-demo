"""
The agents' notes on the book carry the data dictionary's comments (CAU-2185) within the build's budget.

The recorded live build (`fixtures/senior/cauchy_deposit_outflow.json`) read a schema without comments. It is replayed
twice: as recorded, and with the comments the generated DuckDB file holds (the recorded rows of
`tests/bookdesk/fixtures/schema/cauchy.json`) added to its schema rows. The second build's system prompts carry the
comments, cut to the cap where the whole dictionary does not fit; what they add, at a conservative three characters
a token on every turn, keeps the recorded build below the point where the loop tells the senior the budget is
nearly spent (75% of `SENIOR_BUDGET.max_input_tokens`).
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest

from bookdesk.agents.senior.analyst import SENIOR_BUDGET
from bookdesk.agents.senior.book import MAX_BOOK_CHARS, BookNotes, read_book
from bookdesk.dashboards.spec import canonical_json
from bookdesk.genie.schema import schema_statement

from .fakes import ReplayModel, ReplayService, RuleService, analyst, recorded, recorded_turns

pytestmark = pytest.mark.unit

SCHEMA = Path(__file__).resolve().parents[2] / "fixtures" / "schema" / "cauchy.json"
CHARS_PER_TOKEN = 3  # conservative: English prose runs nearer four characters a token


def with_comments(data: dict[str, Any]) -> dict[str, Any]:
    """The recorded build with the dictionary's comments on the schema rows it read."""
    comments = {(r["table_name"], r["column_name"]): r for r in json.loads(SCHEMA.read_text(encoding="utf-8"))}
    copy: dict[str, Any] = json.loads(json.dumps(data))
    first = copy["queries"][0]
    assert first["sql"] == schema_statement("duckdb")
    for row in first["rows"]:
        source = comments[(row["table_name"], row["column_name"])]
        row["table_comment"], row["column_comment"] = source["table_comment"], source["column_comment"]
    return copy


def build(data: dict[str, Any]) -> tuple[Any, ReplayModel]:
    service = ReplayService(data["queries"])
    model = ReplayModel(recorded_turns(data), model=data["model"])
    result = analyst(service, model, datetime.fromisoformat(data["clock"])).build(
        bank="cauchy", owner="ann@bank.example", question=data["question"]
    )
    assert not model.turns and not service.queries
    return result, model


def test_the_recorded_build_carries_the_comments_within_the_budget() -> None:
    data = recorded()
    plain, plain_model = build(data)
    described, described_model = build(with_comments(data))
    # the same build: the comments change what the model reads, not what the replay answers
    assert canonical_json(described.spec) == canonical_json(plain.spec)
    senior = described_model.requests[0].system
    domain = described_model.requests[2].system
    assert "account_balances_monthly: One row per deposit account per month" in senior
    assert "- net_flow double: Money in minus money out in the month, before interest." in senior
    assert "accounts: One row per deposit product a customer holds or held" in domain
    assert "Key: account_id." in domain
    added = sum(
        len(new.system) - len(old.system)
        for new, old in zip(described_model.requests, plain_model.requests, strict=True)
    )
    recorded_input = sum(t["input_tokens"] for t in data["turns"])
    estimate = recorded_input + added // CHARS_PER_TOKEN
    print(
        f"recorded {recorded_input} input tokens; the comments add {added} characters over "
        f"{len(described_model.requests)} turns, about {added // CHARS_PER_TOKEN} tokens: {estimate} of "
        f"{SENIOR_BUDGET.max_input_tokens}"
    )
    assert estimate <= 0.75 * SENIOR_BUDGET.max_input_tokens


def test_the_book_text_is_capped_and_keeps_every_column() -> None:
    rows: list[dict[str, Any]] = json.loads(SCHEMA.read_text(encoding="utf-8"))

    def rule(kind: str, what: str, parameters: dict[str, Any]) -> list[dict[str, Any]] | None:
        if what == schema_statement("duckdb"):
            return rows
        return [] if "AS hints" in what else None

    notes: BookNotes = read_book(RuleService(rule), "cauchy")
    text = notes.tables_text()
    assert len(text) <= MAX_BOOK_CHARS
    assert all(f"- {r['column_name']} " in text for r in rows)
    assert len(notes.columns) == 16 and sum(len(c) for c in notes.columns.values()) == 188
    # a domain analyst's tables fit whole
    subset = notes.tables_text(["accounts", "account_balances_monthly"])
    assert all(
        r["column_comment"] in subset for r in rows if r["table_name"] in ("accounts", "account_balances_monthly")
    )
