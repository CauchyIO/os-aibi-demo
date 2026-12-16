"""
The recorded Ask answer of the panel (CAU-2215): "Why did savings drop in November 2025?" asked from the bank's deposits
page, recorded once with `claude-sonnet-5-5` through `python -m bookdesk.genie --context ... --record`, replays turn by
turn and statement by statement (no model, no DuckDB file). The four conditions are the issue's, fixed before the
recording. Then the replay mode (`ASK_REPLAY`): the recorded question on its page replays, anything else is the app's.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest

from bookdesk.agents.dashboard_team.replay import ReplayModel
from bookdesk.api_types import GenieAnswer, PageContext
from bookdesk.banks import banks
from bookdesk.genie import CuratedGenie, ModelGenie
from bookdesk.genie.model_genie import NO_ROWS, UNREADABLE
from bookdesk.genie.replay import ASK_REPLAY_ENV, AskRecording, ReplayGenie, ask_recordings, replay_genie
from bookdesk.model.guards import invented_numbers

from ..agents.dashboard_team.fakes import RecordedService

pytestmark = pytest.mark.unit

FOLDER = Path(__file__).resolve().parents[2] / "fixtures" / "ask_panel"
RECORDING = FOLDER / "cauchy_deposits_page.json"
QUESTION = "Why did savings drop in November 2025?"


def recording() -> AskRecording:
    return AskRecording.load(RECORDING)


def replayed() -> tuple[GenieAnswer, ReplayModel, RecordedService]:
    r = recording()
    service = RecordedService(r.statements)
    model = ReplayModel(r.turns, model=r.model)
    curated = CuratedGenie(service, {key: b.questions for key, b in banks().items()})  # type: ignore[arg-type]
    answer = ModelGenie(service, model, curated).ask("cauchy", r.question, r.context)  # type: ignore[arg-type]
    return answer, model, service


def test_the_recording_is_the_issues_question_on_the_deposits_page_with_sonnet() -> None:
    r = recording()
    assert r.bank == "cauchy" and r.question == QUESTION and r.model == "claude-sonnet-5-5"
    assert r.context is not None and r.context.path == "/deposits" and r.context.title == "Deposits and margin"
    # the page's sourced panels as the client sent them, the net-flow chart among them
    assert "deposit_net_flow_by_product_month" in [p.source for p in r.context.panels]
    assert [t["kind"] for t in r.turns] == ["complete_json", "complete"]


def test_the_replay_answers_with_the_competitor_outflow_and_only_figures_from_its_rows() -> None:
    answer, model, service = replayed()
    assert model.done and service.statements == []  # every recorded turn and statement replayed
    assert answer.provider == "model" and answer.model == "claude-sonnet-5-5"
    # the rows hold savings for 2025-11 with outflow_to_competitor as a category of its own
    november = [r for r in answer.rows if str(r.get("month")) == "2025-11"]
    categories = {str(r.get("category")) for r in november}
    assert "outflow_to_competitor" in categories and len(categories) > 1
    assert "savings" in answer.sql  # the rows are savings' (the query filters the product)
    # the summary is the model's, not a fallback
    fallback = f"{len(answer.rows)} {'row' if len(answer.rows) == 1 else 'rows'}; the figures are in the table below."
    assert answer.summary not in (fallback, NO_ROWS, UNREADABLE) and answer.summary
    assert re.search(r"competitor|other banks?|another bank", answer.summary, re.I)
    # every number in the summary is in the rows
    assert invented_numbers(answer.summary, f"{json.dumps(answer.rows)} {len(answer.rows)}") == []
    # and the replay is the answer that was recorded
    assert answer.model_dump(by_alias=True) == recording().answer


class Inner:
    """The app's own Ask behind the replay: says it answered."""

    def __init__(self) -> None:
        self.asked: list[tuple[str, str, PageContext | None]] = []

    def ask(self, profile: Any, question: str, context: PageContext | None = None) -> GenieAnswer:
        self.asked.append((profile, question, context))
        return GenieAnswer(
            question=question,
            sql="",
            summary="the app's own answer",
            rows=[],
            provider="curated-local",
            model=None,
            matched_question=None,
            note=None,
            suggestions=[],
        )

    def suggestions(self, profile: Any) -> list[str]:
        return ["a prepared question"]


def replay_mode() -> tuple[ReplayGenie, Inner, list[ReplayModel]]:
    r = recording()
    inner = Inner()
    models: list[ReplayModel] = []

    def make(model: ReplayModel) -> Any:
        models.append(model)
        service = RecordedService(r.statements)
        return ModelGenie(service, model, CuratedGenie(service, {}))  # type: ignore[arg-type]

    return ReplayGenie(FOLDER, inner, make, pause=0), inner, models


def test_the_replay_mode_replays_the_recorded_question_on_its_page_and_names_the_replay() -> None:
    genie, inner, models = replay_mode()
    context = recording().context
    answer = genie.ask("cauchy", "why did savings drop in november 2025", context)
    assert answer.model == "claude-sonnet-5-5, replayed" and answer.rows and inner.asked == []
    assert models and models[0].done
    assert genie.suggestions("cauchy") == ["a prepared question"]


def test_the_replay_mode_passes_any_other_question_or_page_to_the_apps_own_ask() -> None:
    genie, inner, _ = replay_mode()
    context = recording().context
    assert context is not None
    other_page = context.model_copy(update={"path": "/overview"})
    for bank, question, ctx in (
        ("other", QUESTION, context),
        ("cauchy", "How many customers do we have?", context),
        ("cauchy", QUESTION, other_page),
        ("cauchy", QUESTION, None),
    ):
        assert genie.ask(bank, question, ctx).summary == "the app's own answer"
    assert len(inner.asked) == 4


def test_the_replay_mode_is_the_laptops_only(tmp_path: Path) -> None:
    inner = Inner()
    assert replay_genie(inner, lambda m: inner, {}) is inner
    assert replay_genie(inner, lambda m: inner, {ASK_REPLAY_ENV: str(FOLDER), "DATABRICKS_APP_PORT": "8000"}) is inner
    assert isinstance(replay_genie(inner, lambda m: inner, {ASK_REPLAY_ENV: str(FOLDER)}), ReplayGenie)
    # the team's recordings in the same tree are not Ask recordings
    (tmp_path / "team.json").write_text(json.dumps({"bank": "cauchy", "question": "q", "turns": []}), encoding="utf-8")
    assert ask_recordings(tmp_path) == [] and len(ask_recordings(FOLDER)) == 1


def test_health_says_when_the_laptop_replays_ask(tmp_path: Path) -> None:
    from fastapi.testclient import TestClient

    from bookdesk.app import create_app, create_context

    for env, replays in (({}, False), ({ASK_REPLAY_ENV: str(FOLDER)}, True)):
        ctx = create_context(
            data_dir=tmp_path / "nodata", state_db=tmp_path / f"s{replays}.duckdb", reports_dir=tmp_path / "r", env=env
        )
        health = TestClient(create_app(ctx, scheduler=False)).get("/api/health").json()
        assert health["askReplay"] is replays
        ctx.close()
