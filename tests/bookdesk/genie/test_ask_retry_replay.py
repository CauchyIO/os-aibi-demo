"""
The recorded answer of CAU-2226: Victor's question "why there is a growth in consumer loan in Mar 2025?" on the local
book, recorded once with `claude-sonnet-5-5` through `python -m bookdesk.genie --sql ... --record`, the SQL pinned to a
query that returns the parts (February and March 2025 by origin: the month-end book, its loans, the new loans and their
amount) without the difference, the summary the model's. It replays turn by turn and statement by statement (no model,
no DuckDB file).

What the recording shows, as it came back: the model's first summary quoted the parts and computed no difference, so
the number guard passed it and no retry was asked. The issue's second criterion (the retry producing a summary that
passes the guard) is therefore not shown by this recording; `docs/stories/CAU-2226.md` § Open questions says so.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from bookdesk.agents.dashboard_team.replay import ReplayModel
from bookdesk.api_types import GenieAnswer
from bookdesk.banks import banks
from bookdesk.genie import CuratedGenie, ModelGenie
from bookdesk.genie.__main__ import PinnedSql
from bookdesk.genie.model_genie import SqlReply
from bookdesk.genie.replay import AskRecording
from bookdesk.model import ModelRequest, ModelResponse
from bookdesk.model.guards import invented_numbers

from ..agents.dashboard_team.fakes import RecordedService

pytestmark = pytest.mark.unit

RECORDING = Path(__file__).resolve().parents[2] / "fixtures" / "ask_retry" / "cauchy_consumer_loans.json"
QUESTION = "why there is a growth in consumer loan in Mar 2025?"


def recording() -> AskRecording:
    return AskRecording.load(RECORDING)


def replayed() -> tuple[GenieAnswer, ReplayModel, RecordedService]:
    r = recording()
    service = RecordedService(r.statements)
    model = ReplayModel(r.turns, model=r.model)
    curated = CuratedGenie(service, {key: b.questions for key, b in banks().items()})  # type: ignore[arg-type]
    answer = ModelGenie(service, model, curated).ask("cauchy", r.question, r.context)  # type: ignore[arg-type]
    return answer, model, service


def test_the_recording_is_victors_question_on_nns_book_with_sonnet_and_a_pinned_sql() -> None:
    r = recording()
    assert r.bank == "cauchy" and r.question == QUESTION and r.model == "claude-sonnet-5-5" and r.context is None
    sql_turn, *summaries = r.turns
    assert sql_turn["kind"] == "complete_json" and sql_turn["pinned"] is True and sql_turn["input_tokens"] == 0
    assert [t["kind"] for t in summaries] == ["complete"] and summaries[0]["output_tokens"] > 0  # the model's


def test_the_rows_hold_the_parts_and_not_the_difference() -> None:
    answer, _, _ = replayed()
    assert {(str(r["month"]), str(r["origin"])) for r in answer.rows} == {
        ("2025-02", "legacy"),
        ("2025-03", "legacy"),
        ("2025-02", "new"),
        ("2025-03", "new"),
    }
    book = {(str(r["month"]), str(r["origin"])): float(str(r["outstanding_balance"])) for r in answer.rows}
    total = {m: book[(m, "legacy")] + book[(m, "new")] for m in ("2025-02", "2025-03")}
    differences = {
        round(total["2025-03"] - total["2025-02"]),
        round(book[("2025-03", "legacy")] - book[("2025-02", "legacy")]),
        round(book[("2025-03", "new")] - book[("2025-02", "new")]),
    }
    rows = json.dumps(answer.rows)
    assert all(str(abs(d)) not in rows for d in differences)  # no change is a row value


def test_the_first_summary_passed_the_guard_so_no_retry_was_asked() -> None:
    answer, model, service = replayed()
    assert model.done and service.statements == []  # every recorded turn and statement replayed, none left
    assert answer.provider == "model" and answer.model == "claude-sonnet-5-5"
    assert invented_numbers(answer.summary, f"{json.dumps(answer.rows)} {len(answer.rows)}") == []
    assert answer.summary == recording().turns[1]["text"]  # the first summary is the answer: no retry
    assert answer.model_dump(by_alias=True) == recording().answer


class Summariser:
    provider = "anthropic"
    model = "claude-sonnet-5-5"

    def __init__(self) -> None:
        self.asked: list[str] = []

    def complete(self, req: ModelRequest) -> ModelResponse:
        self.asked.append("complete")
        return ModelResponse(text="the summary", input_tokens=1, output_tokens=1)

    def complete_json(self, req: ModelRequest, schema: type[Any]) -> Any:
        self.asked.append("complete_json")
        raise AssertionError("the pinned SQL is never asked of the model")


def test_the_recorders_pinned_sql_asks_the_model_only_for_the_summary() -> None:
    inner = Summariser()
    pinned = PinnedSql(inner, "SELECT 1 AS n")  # type: ignore[arg-type]
    reply = pinned.complete_json(ModelRequest(system="s", user="u", json=True), SqlReply)
    assert reply.value.sql == "SELECT 1 AS n" and reply.input_tokens == 0 and reply.output_tokens == 0
    assert pinned.complete(ModelRequest(system="s", user="u")).text == "the summary"
    assert inner.asked == ["complete"] and pinned.model == "claude-sonnet-5-5"
