"""
`POST /api/genie/ask` and `POST /api/genie/vote` (CAU-2218): with the bank's switch off the answer is today's,
byte for byte; with it on, today's answer plus `comparison`; the vote goes to MLflow as the signed-in user's
feedback. The comparison's Genie One is the fake MCP server; no network, no model.
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

import mlflow
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from bookdesk.app import ForwardedIdentityMiddleware, create_app, create_context
from bookdesk.genie.compare import AskComparison
from bookdesk.genie.genie_one import GenieOneClient
from bookdesk.genie.settings import GenieOneSettings
from bookdesk.routes.genie import genie_router

from ..genie.fake_mcp import FakeGenieOne
from ..genie.test_compare import OURS, FakeAsk

pytestmark = pytest.mark.unit

USER = {"x-forwarded-email": "banker@bank.example", "x-forwarded-access-token": "user-token-forwarded-by-the-platform"}


def app_with(compare_on: bool, fake: FakeGenieOne, poll_s: float = 0.01) -> TestClient:
    client = GenieOneClient("https://h/m", poll_intervals=(poll_s,), http_client=fake.http_client)
    settings = {"cauchy": GenieOneSettings(compare=compare_on, preamble="Answer from book_desk_cauchy.")}
    app = FastAPI()
    app.add_middleware(ForwardedIdentityMiddleware)
    app.include_router(
        genie_router(FakeAsk(), AskComparison(FakeAsk(), client, settings, {"cauchy": "book_desk_cauchy"})),
        prefix="/api/genie",
    )
    return TestClient(app)


def test_the_switch_off_returns_exactly_todays_answer_and_never_calls_genie_one() -> None:
    fake = FakeGenieOne()
    res = app_with(False, fake).post(
        "/api/genie/ask", headers={**USER, "x-bank-profile": "cauchy"}, json={"question": "How many?"}
    )
    assert res.status_code == 200
    assert res.json() == OURS.model_dump(by_alias=True)  # no `comparison` key, nothing else changed
    assert fake.calls == [] and fake.authorizations == []


def test_the_switch_off_in_the_wired_app_answers_as_before(tmp_path: Path) -> None:
    ctx = create_context(data_dir=tmp_path / "nodata", state_db=tmp_path / "state.duckdb", reports_dir=tmp_path / "r")
    assert ctx.compare is not None and not ctx.compare.enabled("cauchy")
    client = TestClient(create_app(ctx, scheduler=False))
    res = client.post("/api/genie/ask", headers={"x-bank-profile": "cauchy"}, json={"question": "what is the weather"})
    assert res.json() == ctx.genie.ask("cauchy", "what is the weather").model_dump(by_alias=True)


def test_the_switch_on_adds_the_comparison_and_genie_ones_side_is_polled_until_it_answers() -> None:
    fake = FakeGenieOne(polls_in_progress=40)  # about a second of thinking
    client = app_with(True, fake, poll_s=0.02)
    cauchy = {**USER, "x-bank-profile": "cauchy"}
    res = client.post("/api/genie/ask", headers=cauchy, json={"question": "How many?"})
    assert res.status_code == 200
    body = res.json()
    comparison = body.pop("comparison")
    assert body == OURS.model_dump(by_alias=True)
    assert comparison["bookDesk"]["sql"] == OURS.sql and comparison["genieMode"] == "preamble"
    assert comparison["genie"]["status"] == "running" and comparison["genie"]["numberGuard"] is None
    url = f"/api/genie/answers/{comparison['genieAnswerId']}"
    states = [client.get(url, headers=cauchy).json()]
    deadline = time.monotonic() + 10
    while states[-1]["status"] == "running" and time.monotonic() < deadline:
        time.sleep(0.05)
        states.append(client.get(url, headers=cauchy).json())
    assert states[0]["status"] == "running" and states[0]["genieAnswerId"] == comparison["genieAnswerId"]
    done = states[-1]
    assert done["status"] == "answered" and done["rows"] == [{"active": 9157}]
    assert done["traceId"] == comparison["traceId"]
    assert done["numberGuard"] == {"passed": True, "invented": [], "fromPage": []}
    assert done["catalogCheck"]["status"] == "inside"
    # the forwarded token crossed into the background threads and went to Genie One as the Bearer
    assert set(fake.authorizations) == {"Bearer user-token-forwarded-by-the-platform"}
    # only the user who asked reads it
    assert client.get(url, headers={**cauchy, "x-forwarded-email": "someone.else@bank.example"}).status_code == 404
    assert client.get("/api/genie/answers/unknown", headers=cauchy).json() == {"error": "No such Genie One answer"}


def test_the_question_is_still_checked_first() -> None:
    res = app_with(True, FakeGenieOne()).post("/api/genie/ask", json={"question": "x"})
    assert res.status_code == 400 and res.json() == {"error": "A question between 2 and 500 characters is required"}


def test_the_vote_goes_to_mlflow_as_the_signed_in_users_feedback(monkeypatch: pytest.MonkeyPatch) -> None:
    logged: list[dict[str, Any]] = []
    monkeypatch.setattr(mlflow, "log_feedback", lambda **kwargs: logged.append(kwargs))
    res = app_with(True, FakeGenieOne()).post(
        "/api/genie/vote", headers={**USER, "x-bank-profile": "cauchy"}, json={"traceId": "tr-abc", "choice": "Same"}
    )
    assert res.status_code == 200 and res.json() == {"traceId": "tr-abc", "choice": "Same"}
    (call,) = logged
    assert call["trace_id"] == "tr-abc" and call["name"] == "better_answer" and call["value"] == "Same"
    assert call["source"].source_type == "HUMAN" and call["source"].source_id == "banker@bank.example"


@pytest.mark.parametrize(
    ("body", "error"),
    [
        ({"choice": "Genie"}, "The trace id of a compared answer is required"),
        ({"traceId": "tr 1", "choice": "Genie"}, "The trace id of a compared answer is required"),
        ({"traceId": "tr-1", "choice": "Ours"}, "The choice must be one of Book Desk, Genie, Same"),
    ],
)
def test_a_vote_without_a_trace_or_a_known_choice_is_refused(body: dict[str, str], error: str) -> None:
    res = app_with(True, FakeGenieOne()).post("/api/genie/vote", json=body)
    assert res.status_code == 400 and res.json() == {"error": error}


def test_a_vote_mlflow_refuses_is_a_502(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(**kwargs: Any) -> None:
        raise RuntimeError("no such trace")

    monkeypatch.setattr(mlflow, "log_feedback", refuse)
    res = app_with(True, FakeGenieOne()).post("/api/genie/vote", json={"traceId": "tr-1", "choice": "Genie"})
    assert res.status_code == 502 and "could not be recorded" in res.json()["error"]
