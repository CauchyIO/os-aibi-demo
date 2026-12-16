"""
The Ask panel's steps (CAU-2224) with a fake model and a fake query service, `MODEL_PROVIDER=none`: the steps in order,
the SQL before the query runs, no summary before the answer, the number guard's fallback as the answer, an error that
ends the run, and the routes that start a question and read its steps (`POST /api/genie/asks`,
`GET /api/genie/asks/{id}`), with the comparison's Genie One id in the answer. The JSON route's bytes are
tests/bookdesk/routes/test_genie_ask_snapshot.py.
"""

from __future__ import annotations

import inspect
import json
import threading
import time
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from bookdesk.api_types import AskStepEvent, GenieAnswer, PageContext, Row
from bookdesk.app import ForwardedIdentityMiddleware
from bookdesk.banks import banks
from bookdesk.genie import CuratedGenie, GenieService, ModelGenie
from bookdesk.genie.asks import ASK_FAILED, AskRun, AskRuns
from bookdesk.genie.compare import AskComparison
from bookdesk.genie.genie_one import GenieOneClient
from bookdesk.genie.replay import ReplayGenie
from bookdesk.genie.settings import GenieOneSettings
from bookdesk.genie.steps import emit, reporting_to
from bookdesk.profiles import ProfileKey
from bookdesk.routes.genie import genie_router

from .fake_mcp import FakeGenieOne
from .test_model_genie import FakeModel, FakeService

pytestmark = pytest.mark.unit

SQL = "SELECT product, COUNT(*) AS accounts FROM accounts GROUP BY 1"
SUMMARY = "1234 savings accounts."
USER = {"x-forwarded-email": "banker@bank.example", "x-bank-profile": "cauchy"}


class WatchedService(FakeService):
    """The fake query service, noting the steps already recorded each time the answer's query runs."""

    def __init__(self, run: AskRun) -> None:
        super().__init__()
        self.run = run
        self.seen_at_query: list[list[str]] = []

    def run_sql(self, profile: ProfileKey, sql: str, parameters: dict[str, Any] | None = None) -> list[Row]:
        if "LIMIT 200" in sql:  # the answer's query, not the schema reads
            self.seen_at_query.append([s.step for s in self.run.steps])
        return super().run_sql(profile, sql, parameters)


def run_with(replies: list[dict[str, Any]], summary: str = SUMMARY) -> tuple[AskRun, GenieAnswer, WatchedService]:
    """One Ask over the fake model, its steps recorded as the routes' run records them."""
    run = AskRun(ask_id="a1", profile="cauchy", owner=None)
    service = WatchedService(run)
    questions = {key: b.questions for key, b in banks().items()}
    genie = ModelGenie(service, FakeModel(replies, summary), CuratedGenie(service, questions))  # type: ignore[arg-type]
    run.add("reading")
    with reporting_to(run.add):
        answer = genie.ask("cauchy", "How many accounts per product?")
    run.add("answer", answer=answer)
    return run, answer, service


def steps(run: AskRun) -> list[str]:
    return [s.step for s in run.steps]


def test_the_steps_come_in_order() -> None:
    run, answer, _ = run_with([{"sql": SQL, "note": "by product"}])
    assert steps(run) == ["reading", "sql", "running", "rows", "summarising", "answer"]
    sql, rows = run.steps[1], run.steps[3]
    assert sql.sql == answer.sql and sql.note == "by product"  # the guarded SQL and the model's reading
    assert rows.rows == answer.rows and rows.row_count == 1
    assert [s.seconds for s in run.steps] == sorted(s.seconds for s in run.steps)
    assert run.state().status == "answered" and run.state().steps[-1].answer == answer


def test_the_sql_comes_before_the_query_runs() -> None:
    _, _, service = run_with([{"sql": SQL}])
    assert service.seen_at_query == [["reading", "sql", "running"]]


def test_no_summary_text_before_the_answer() -> None:
    run, answer, _ = run_with([{"sql": SQL, "note": "by product"}])
    assert answer.summary == SUMMARY
    *before, last = run.state().model_dump(by_alias=True)["steps"]
    assert last["step"] == "answer" and last["answer"]["summary"] == SUMMARY
    assert all(s["answer"] is None for s in before)
    assert SUMMARY not in json.dumps(before) and "1234 savings" not in json.dumps(before)


def test_a_guard_fallback_arrives_as_the_answer() -> None:
    run, _, _ = run_with([{"sql": SQL}], summary="About 9999 accounts.")
    assert steps(run)[-2:] == ["summarising", "answer"]
    assert run.steps[-1].answer is not None
    assert run.steps[-1].answer.summary == "1 row; the figures are in the table below."
    assert "9999" not in run.state().model_dump_json()  # the refused summary is shown nowhere


def test_a_failed_query_is_written_again_before_it_runs_again() -> None:
    run, answer, _ = run_with([{"sql": "SELECT 1 AS broken"}, {"sql": SQL, "note": "retried"}])
    # the failed query is reported as written again (`reading` with the reason), never as still running
    assert steps(run) == ["reading", "sql", "running", "reading", "sql", "running", "rows", "summarising", "answer"]
    assert run.steps[3].error == "DuckDB: no such column"
    assert run.steps[4].sql == answer.sql and run.steps[4].note == "retried"


def test_a_query_the_guard_refused_is_written_again_without_a_sql_step() -> None:
    run, answer, _ = run_with([{"sql": "DELETE FROM accounts"}, {"sql": SQL}])
    # refused before it ran: no `sql` step for it, only `reading` again with the guard's reason
    assert steps(run) == ["reading", "reading", "sql", "running", "rows", "summarising", "answer"]
    assert run.steps[1].error and run.steps[1].sql is None
    assert run.steps[2].sql == answer.sql and "DELETE" not in json.dumps([s.sql for s in run.steps])


def test_no_rows_and_no_sql_go_straight_to_the_answer() -> None:
    run, _, _ = run_with([{"sql": None, "note": "The desk holds no weather."}])
    assert steps(run) == ["reading", "answer"]


def test_the_curated_matcher_reports_its_sql_and_rows() -> None:
    service = FakeService()
    curated = CuratedGenie(service, {key: b.questions for key, b in banks().items()})  # type: ignore[arg-type]
    question = curated.suggestions("cauchy")[0]
    seen: list[AskStepEvent] = []
    with reporting_to(lambda step, **p: seen.append(AskStepEvent(step=step, seconds=0, **p))):
        answer = curated.ask("cauchy", question)
    assert [s.step for s in seen] == ["sql", "running", "rows"] and seen[0].sql == answer.sql


def test_without_a_run_nothing_is_reported_and_a_failing_sink_changes_nothing() -> None:
    emit("reading")  # no sink: nothing happens

    def broken(step: str, **payload: Any) -> None:
        raise RuntimeError("cannot record")

    service = FakeService()
    questions = {key: b.questions for key, b in banks().items()}
    genie = ModelGenie(service, FakeModel([{"sql": SQL}], SUMMARY), CuratedGenie(service, questions))  # type: ignore[arg-type]
    with reporting_to(broken):
        assert genie.ask("cauchy", "How many?").summary == SUMMARY


def test_the_replay_pauses_one_second_per_model_turn() -> None:
    assert inspect.signature(ReplayGenie).parameters["pause"].default == 1.0


# ---- the routes ------------------------------------------------------------------------------------------------


class SlowAsk:
    """An Ask that reports its steps and waits for the test between them; raises when told to."""

    def __init__(self, fail: bool = False) -> None:
        self.begin = threading.Event()  # the SQL step waits for it, so the test sees the run's first state
        self.begin.set()
        self.go = threading.Event()
        self.fail = fail
        self.contexts: list[PageContext | None] = []

    def ask(self, profile: ProfileKey, question: str, context: PageContext | None = None) -> GenieAnswer:
        self.contexts.append(context)
        assert self.begin.wait(5)
        emit("sql", sql="SELECT 1 AS n", note="one")
        emit("running")
        emit("rows", rows=[{"n": 1}], row_count=1)
        emit("summarising")
        assert self.go.wait(5)
        if self.fail:
            raise RuntimeError("the warehouse went away")
        return GenieAnswer(
            question=question,
            sql="SELECT 1 AS n",
            summary="One.",
            rows=[{"n": 1}],
            provider="model",
            model="fake-model",
            matched_question=None,
            note="one",
            suggestions=[],
        )

    def suggestions(self, profile: ProfileKey) -> list[str]:
        return []


def app_with(genie: GenieService, compare: AskComparison | None = None, runs: AskRuns | None = None) -> TestClient:
    app = FastAPI()
    app.add_middleware(ForwardedIdentityMiddleware)
    app.include_router(genie_router(genie, compare, runs), prefix="/api/genie")
    return TestClient(app)


def poll(client: TestClient, ask_id: str, until: str = "running") -> dict[str, Any]:
    deadline = time.monotonic() + 5
    while True:
        state: dict[str, Any] = client.get(f"/api/genie/asks/{ask_id}", headers=USER).json()
        if state["status"] != until or time.monotonic() > deadline:
            return state
        time.sleep(0.01)


def wait_for_step(client: TestClient, ask_id: str, step: str) -> dict[str, Any]:
    deadline = time.monotonic() + 5
    while True:
        state: dict[str, Any] = client.get(f"/api/genie/asks/{ask_id}", headers=USER).json()
        if state["steps"][-1]["step"] == step or time.monotonic() > deadline:
            return state
        time.sleep(0.01)


def test_the_route_starts_the_question_and_its_steps_are_read_until_the_answer() -> None:
    ask = SlowAsk()
    ask.begin.clear()
    client = app_with(ask)
    context = {"path": "/deposits", "title": "Deposits and margin"}
    started = client.post("/api/genie/asks", headers=USER, json={"question": "How many?", "context": context})
    assert started.status_code == 202
    first = started.json()
    assert first["status"] == "running" and [s["step"] for s in first["steps"]] == ["reading"]
    ask.begin.set()
    mid = wait_for_step(client, first["askId"], "summarising")
    assert [s["step"] for s in mid["steps"]] == ["reading", "sql", "running", "rows", "summarising"]
    assert mid["steps"][1]["sql"] == "SELECT 1 AS n" and mid["steps"][3]["rows"] == [{"n": 1}]
    assert "One." not in json.dumps(mid)
    ask.go.set()
    done = poll(client, first["askId"])
    assert done["status"] == "answered" and done["steps"][-1]["answer"]["summary"] == "One."
    assert ask.contexts[0] is not None and ask.contexts[0].title == "Deposits and margin"
    # only the user who asked, on the bank they asked
    url = f"/api/genie/asks/{first['askId']}"
    assert client.get(url, headers={**USER, "x-forwarded-email": "someone.else@bank.example"}).status_code == 404
    assert client.get("/api/genie/asks/unknown", headers=USER).json() == {"error": "No such question"}


def test_an_error_ends_the_steps_with_error() -> None:
    ask = SlowAsk(fail=True)
    client = app_with(ask)
    ask_id = client.post("/api/genie/asks", headers=USER, json={"question": "How many?"}).json()["askId"]
    ask.go.set()
    done = poll(client, ask_id)
    assert done["status"] == "failed"
    assert done["steps"][-1] == {**done["steps"][-1], "step": "error", "error": ASK_FAILED, "answer": None}
    assert [s["step"] for s in done["steps"]].count("error") == 1


def test_the_question_is_checked_as_the_json_route_checks_it() -> None:
    client = app_with(SlowAsk())
    assert client.post("/api/genie/asks", json={"question": "x"}).json() == {
        "error": "A question between 2 and 500 characters is required"
    }
    res = client.post("/api/genie/asks", json={"question": "How many?", "context": {"path": "no slash", "title": ""}})
    assert res.status_code == 400 and res.json()["error"].startswith("The page context is too long or not in its shape")


def test_more_questions_at_once_than_the_cap_are_refused() -> None:
    ask = SlowAsk()
    client = app_with(ask, runs=AskRuns(max_running=1))
    assert client.post("/api/genie/asks", headers=USER, json={"question": "How many?"}).status_code == 202
    refused = client.post("/api/genie/asks", headers=USER, json={"question": "How many more?"})
    assert refused.status_code == 429 and "Too many questions" in refused.json()["error"]
    ask.go.set()


def test_the_comparison_answers_with_genie_ones_id_and_its_side_is_polled_as_before() -> None:
    fake = FakeGenieOne(polls_in_progress=5)
    genie_one = GenieOneClient("https://h/m", poll_intervals=(0.01,), http_client=fake.http_client)
    ask = SlowAsk()
    settings = {"cauchy": GenieOneSettings(compare=True, preamble="Answer from book_desk_cauchy.")}
    client = app_with(ask, AskComparison(ask, genie_one, settings, {"cauchy": "book_desk_cauchy"}))
    headers = {**USER, "x-forwarded-access-token": "user-token"}
    ask_id = client.post("/api/genie/asks", headers=headers, json={"question": "How many?"}).json()["askId"]
    # our side's steps come through the comparison's own threads
    mid = wait_for_step(client, ask_id, "summarising")
    assert [s["step"] for s in mid["steps"]] == ["reading", "sql", "running", "rows", "summarising"]
    ask.go.set()
    done = poll(client, ask_id)
    comparison = done["steps"][-1]["answer"]["comparison"]
    assert comparison["bookDesk"]["summary"] == "One." and comparison["genieAnswerId"]
    url = f"/api/genie/answers/{comparison['genieAnswerId']}"
    deadline = time.monotonic() + 10
    while client.get(url, headers=headers).json()["status"] == "running" and time.monotonic() < deadline:
        time.sleep(0.02)
    assert client.get(url, headers=headers).json()["status"] == "answered"


class WatchedModel(FakeModel):
    """The fake model, noting the steps already recorded each time a summary is asked for."""

    def __init__(self, run: AskRun, replies: list[dict[str, Any]], summaries: list[str]) -> None:
        super().__init__(replies, summaries)
        self.run = run
        self.seen_at_summary: list[list[str]] = []

    def complete(self, req: Any) -> Any:
        self.seen_at_summary.append([s.step for s in self.run.steps])
        return super().complete(req)


@pytest.mark.parametrize("second", [SUMMARY, "Roughly 8888 accounts."])
def test_the_summarys_retry_stays_in_the_summarising_step(second: str) -> None:
    # CAU-2226: the retry is asked while `summarising` is the last step, and adds no step of its own
    run = AskRun(ask_id="a1", profile="cauchy", owner=None)
    service = FakeService()
    model = WatchedModel(run, [{"sql": SQL}], ["About 9999 accounts.", second])
    genie = ModelGenie(service, model, CuratedGenie(service, {}))  # type: ignore[arg-type]
    run.add("reading")
    with reporting_to(run.add):
        answer = genie.ask("cauchy", "How many accounts per product?")
    run.add("answer", answer=answer)
    assert len(model.seen_at_summary) == 2
    assert all(seen[-1] == "summarising" for seen in model.seen_at_summary)
    assert steps(run) == ["reading", "sql", "running", "rows", "summarising", "answer"]
    assert "9999" not in run.state().model_dump_json()  # the refused summary is shown nowhere
