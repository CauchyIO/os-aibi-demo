"""
The comparison's recorded pairs (CAU-2219): one question per bank asked on its deposits page, recorded once live on acc
through `python -m bookdesk.genie --compare` (our Ask with `claude-sonnet-5-5` and Genie One, both on acc's warehouse as
the profile's user), and their replay through the engine's own comparison, as the screenshots run it with `ASK_REPLAY`:
our side replays its model turns, Genie One's side its recorded answer, both with their recorded times; no model, no
network, no warehouse.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import pytest

from bookdesk.agents.dashboard_team.replay import ReplayModel
from bookdesk.api_types import PageContext
from bookdesk.banks import banks
from bookdesk.genie import CuratedGenie, ModelGenie
from bookdesk.genie.checks import number_guard
from bookdesk.genie.compare import AskComparison
from bookdesk.genie.context import context_line
from bookdesk.genie.genie_one import GenieOneReply
from bookdesk.genie.replay import (
    ASK_REPLAY_ENV,
    AskRecording,
    ReplayGenie,
    ReplayGenieOne,
    ask_recordings,
    replay_folders,
    replay_genie_one,
)

from ..agents.dashboard_team.fakes import RecordedService
from .test_ask_replay import Inner

pytestmark = pytest.mark.unit

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures"
FOLDER = FIXTURES / "genie_one"
QUESTIONS = {
    "cauchy": "How much savings moved to competitors in January 2026?",
}


def pair(bank: str) -> AskRecording:
    return AskRecording.load(FOLDER / f"{bank}_pair.json")


class LiveGenieOne:
    """Stands for the real client behind the replay: says it was asked."""

    def __init__(self) -> None:
        self.asked: list[str] = []

    def ask(self, question: str, token: str | None, withdrawn: Any = None) -> GenieOneReply:
        self.asked.append(question)
        return GenieOneReply(status="unavailable", reason="not on the laptop")


@pytest.mark.parametrize("bank", ["cauchy"])
def test_each_pair_was_recorded_live_on_its_deposits_page_with_both_sides_answered(bank: str) -> None:
    r = pair(bank)
    assert r.bank == bank and r.question == QUESTIONS[bank] and r.model == "claude-sonnet-5-5"
    assert r.context is not None and r.context.path == "/deposits" and r.recorded_at
    c = r.comparison
    assert c is not None and c["genieMode"] == "preamble"
    # Genie One was asked the bank's preamble, the page's line and the question, as the engine sends it
    preamble = banks()[bank].genie_one.preamble
    assert preamble and c["asked"].startswith(preamble) and c["asked"].endswith(f"\n{r.question}")
    ours, genie = c["bookDesk"], c["genie"]
    assert ours["status"] == genie["status"] == "answered"
    assert ours["seconds"] > 1 and genie["seconds"] > 1  # measured live, on acc's warehouse
    assert ours["numberGuard"]["passed"] and ours["catalogCheck"]["status"] == "inside"
    assert ours["summary"] == r.answer["summary"]
    # Genie One's shown rows and its guard follow from what it returned (its queries and its answer's tables)
    assert genie["rows"] == (c["answerTables"][-1] if c["notReturned"] and c["answerTables"] else c["rowSets"][-1])
    evidence = [*c["rowSets"], *c["answerTables"]]
    page = context_line(r.context)
    assert number_guard(genie["summary"], evidence, page).model_dump(by_alias=True) == genie["numberGuard"]
    assert genie["answerSqlMissing"] is bool(c["notReturned"]) and genie["recorded"] is False


def comparison(bank: str, live: LiveGenieOne, inner: Inner) -> AskComparison:
    r = pair(bank)

    def make(model: ReplayModel) -> Any:
        service = RecordedService(r.statements)
        service.source = "databricks"  # recorded on acc's warehouse: its schema statement is the warehouse's
        return ModelGenie(service, model, CuratedGenie(service, {}))  # type: ignore[arg-type]

    ours = ReplayGenie(FOLDER, inner, make, pause=0)
    settings = {key: b.genie_one for key, b in banks().items()}
    return AskComparison(ours, ReplayGenieOne(FOLDER, live, pause=0), settings, {bank: f"book_desk_{bank}"})


@pytest.mark.parametrize("bank", ["cauchy"])
def test_the_pair_replays_through_the_comparison_with_its_recorded_times(bank: str) -> None:
    r = pair(bank)
    live, inner = LiveGenieOne(), Inner()
    compare = comparison(bank, live, inner)
    compared = compare.ask(bank, r.question, r.context)
    c = r.comparison or {}
    assert compared.model == "claude-sonnet-5-5, replayed" and inner.asked == []
    assert compared.summary == r.answer["summary"]
    assert compared.comparison.book_desk.seconds == c["bookDesk"]["seconds"]  # the live time, not the replay's
    genie = compare.answers.wait(compared.comparison.genie_answer_id, 10)
    assert genie is not None and live.asked == []
    recorded = c["genie"]
    assert (genie.status, genie.summary, genie.seconds, genie.rows) == (
        recorded["status"],
        recorded["summary"],
        recorded["seconds"],
        recorded["rows"],
    )
    assert genie.number_guard is not None
    assert genie.number_guard.model_dump(by_alias=True) == recorded["numberGuard"]
    day = (r.recorded_at or "")[:10]
    assert genie.reason is not None
    assert genie.reason.startswith(f"Replayed from Genie's answer recorded live on Databricks on {day}")
    assert genie.recorded and compared.comparison.book_desk.recorded and genie.answer_sql_missing


def test_any_other_question_or_another_banks_preamble_goes_to_the_real_client() -> None:
    live = LiveGenieOne()
    replay = ReplayGenieOne(FOLDER, live, pause=0)
    cauchy = banks()["cauchy"].genie_one
    assert replay.ask(cauchy.question_for_genie("How many customers do we have?"), None).status == "unavailable"
    # the recorded question without the bank's preamble is not the bank's recording
    assert replay.ask(QUESTIONS["cauchy"], None).status == "unavailable"
    assert len(live.asked) == 2
    # the recorded question with the bank's preamble replays from its own page only, as our side does
    deposits = cauchy.question_for_genie(
        QUESTIONS["cauchy"], 'Context: the user is looking at the page "Deposits and margin".'
    )
    overview = cauchy.question_for_genie(QUESTIONS["cauchy"], 'Context: the user is looking at the page "Overview".')
    assert replay.ask(deposits, None).status == "answered"
    assert replay.ask(overview, None).status == "unavailable" and len(live.asked) == 3


def test_the_comparison_replay_is_the_laptops_only_and_reads_several_folders() -> None:
    live = LiveGenieOne()
    both = f"{FIXTURES / 'ask_panel'}{os.pathsep}{FOLDER}"
    assert replay_genie_one(live, {}) is live
    assert replay_genie_one(live, {ASK_REPLAY_ENV: both, "DATABRICKS_APP_PORT": "8000"}) is live
    assert isinstance(replay_genie_one(live, {ASK_REPLAY_ENV: both}), ReplayGenieOne)
    assert replay_folders(both) == [FIXTURES / "ask_panel", FOLDER]
    assert {r.bank for r in ask_recordings(replay_folders(both))} == {"cauchy"}
    assert len(ask_recordings(replay_folders(both))) == 2


def test_a_context_from_another_page_is_not_the_recordings() -> None:
    r = pair("cauchy")
    assert r.context is not None
    other = PageContext.model_validate({**r.context.model_dump(by_alias=True), "path": "/overview"})
    genie = ReplayGenie(FOLDER, Inner(), lambda m: Inner(), pause=0)
    assert genie.recorded_seconds("cauchy", r.question, r.context) == (r.comparison or {})["bookDesk"]["seconds"]
    assert genie.recorded_seconds("cauchy", r.question, other) is None
