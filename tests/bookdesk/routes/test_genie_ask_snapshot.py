"""
`POST /api/genie/ask` byte for byte (CAU-2224): the JSON route stays what it was before the panel's steps were added,
with a fake model and with the replay (`ASK_REPLAY`'s recordings of tests/fixtures/ask_panel and genie_one). The
snapshot, tests/fixtures/ask_json/snapshot.json, was written on 41cbecc, the base of CAU-2224, before any change, by
`uv run python -m tests.bookdesk.routes.test_genie_ask_snapshot` (the `__main__` below); it is never rewritten to make
this test pass.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from functools import partial
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from bookdesk.agents.dashboard_team.replay import ReplayModel
from bookdesk.api_types import GenieAnswer, PageContext
from bookdesk.banks import banks
from bookdesk.genie import CuratedGenie, GenieService, ModelGenie
from bookdesk.genie.replay import AskRecording, ReplayGenie, ask_recordings
from bookdesk.routes.genie import genie_router

from ..agents.dashboard_team.fakes import RecordedService
from ..genie.test_model_genie import FakeModel, FakeService

pytestmark = pytest.mark.unit

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures"
SNAPSHOT = FIXTURES / "ask_json" / "snapshot.json"
FOLDERS = [FIXTURES / "ask_panel", FIXTURES / "genie_one"]
SQL = "SELECT product, COUNT(*) AS accounts FROM accounts GROUP BY 1"
CONTEXT: dict[str, Any] = {
    "path": "/deposits",
    "title": "Deposits and margin",
    "question": "Did the savings rate cut earn its margin?",
    "asOf": "2026-09",
    "panels": [{"message": "€ 485,8 mln. on deposit at Sep 2026", "source": "deposits_by_product_month"}],
}


def client(genie: GenieService) -> TestClient:
    app = FastAPI()
    app.include_router(genie_router(genie), prefix="/api/genie")
    return TestClient(app)


def fake_genie(replies: list[dict[str, Any]], summary: str) -> GenieService:
    service = FakeService()
    questions = {key: b.questions for key, b in banks().items()}
    return ModelGenie(service, FakeModel(replies, summary), CuratedGenie(service, questions))  # type: ignore[arg-type]


# each case: the Ask behind the route, and the request
FAKE_CASES: dict[str, tuple[Callable[[], GenieService], dict[str, Any]]] = {
    "fake_answered": (
        lambda: fake_genie([{"sql": SQL, "note": "by product"}], "1234 savings accounts."),
        {"question": "How many accounts per product?"},
    ),
    "fake_answered_with_context": (
        lambda: fake_genie([{"sql": SQL, "note": "by product"}], "1234 savings accounts."),
        {"question": "How many accounts per product?", "context": CONTEXT},
    ),
    "fake_guard_fallback": (
        lambda: fake_genie([{"sql": SQL}], "About 9999 accounts."),
        {"question": "How many?"},
    ),
    "fake_query_failed": (
        lambda: fake_genie([{"sql": "DELETE FROM accounts"}, {"sql": "SELECT 1 AS broken"}], "x"),
        {"question": "Delete everything"},
    ),
    "fake_no_sql": (
        lambda: fake_genie([{"sql": None, "note": "The desk holds no weather."}], "x"),
        {"question": "What is the weather?"},
    ),
    "fake_unreadable": (lambda: fake_genie([], "x"), {"question": "Which savings customers moved money out?"}),
}


class Nobody:
    """The app's own Ask behind the replay: never reached by a recorded question."""

    def ask(self, profile: Any, question: str, context: PageContext | None = None) -> GenieAnswer:
        raise AssertionError(f"not a recorded question: {question}")

    def suggestions(self, profile: Any) -> list[str]:
        return []


def replay_genie_for(recording: AskRecording) -> GenieService:
    def make(model: ReplayModel) -> GenieService:
        service = RecordedService(recording.statements)
        # a pair was recorded on acc, whose schema statement names the comment columns as Databricks SQL does
        service.source = "databricks" if "c.comment AS" in str(recording.statements[0].get("sql")) else "duckdb"
        return ModelGenie(service, model, CuratedGenie(service, {}))  # type: ignore[arg-type]

    return ReplayGenie(FOLDERS, Nobody(), make, pause=0)


def replay_cases() -> dict[str, tuple[Callable[[], GenieService], dict[str, Any]]]:
    cases: dict[str, tuple[Callable[[], GenieService], dict[str, Any]]] = {}
    for r in ask_recordings(FOLDERS):
        assert r.path is not None
        body: dict[str, Any] = {"question": r.question}
        if r.context is not None:
            body["context"] = r.context.model_dump(by_alias=True, exclude_none=True)
        cases[f"replay_{r.path.stem}"] = (partial(replay_genie_for, r), {**body, "profile": r.bank})
    return cases


def responses() -> dict[str, str]:
    """Each case's response body, exactly as the route sent it."""
    out: dict[str, str] = {}
    for name, (make, body) in {**FAKE_CASES, **replay_cases()}.items():
        sent = dict(body)
        profile = sent.pop("profile", "cauchy")
        res = client(make()).post("/api/genie/ask", headers={"x-bank-profile": profile}, json=sent)
        out[name] = f"{res.status_code} {res.content.decode('utf-8')}"
    return out


def test_the_json_route_answers_byte_for_byte_as_before_the_steps() -> None:
    snapshot = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
    now = responses()
    assert sorted(now) == sorted(snapshot)
    for name, body in snapshot.items():
        assert now[name] == body, name


if __name__ == "__main__":  # writes the snapshot; run once, on the base, before the change
    SNAPSHOT.parent.mkdir(parents=True, exist_ok=True)
    SNAPSHOT.write_text(json.dumps(responses(), ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"wrote {SNAPSHOT}")
