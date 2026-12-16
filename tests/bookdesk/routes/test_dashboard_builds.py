"""
Background builds (CAU-2184): `POST /api/dashboards/builds` starts a build and returns at once, the page
polls `GET /builds/{id}` for its status lines, a reload finds it again through the conversation, cancel stops
it and drops its result, the builder's questions are answered or assumed, and no exception's own text reaches
the browser (OA-114). The builder is a fake that waits on a gate, so a test sees a build while it runs.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable, Iterator, Sequence
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from bookdesk.agents.senior.loop import BuildError
from bookdesk.api_types import GenieAnswer
from bookdesk.app import AppContext, create_app, create_context
from bookdesk.dashboards.builder import (
    AgentCost,
    Answer,
    BuildCancelledError,
    BuildCost,
    BuildEvent,
    BuildResult,
    ChatAnswer,
    Clarification,
    ClarifyingQuestion,
    Review,
    ReviewFinding,
)
from bookdesk.dashboards.builds import FAILED_TEXT, BuildRunner, TooManyBuildsError
from bookdesk.dashboards.spec import BUILD_BUDGET, DashboardSpec

from ..state.state_dbs import load_fixture

pytestmark = pytest.mark.unit

ANN = {"x-forwarded-email": "ann@bank.example"}
BOB = {"x-forwarded-email": "bob@bank.example"}
Cauchy = {"x-bank-profile": "cauchy"}
COST = BuildCost(tool_calls=3, input_tokens=1_000, output_tokens=100, seconds=2.0)


def proposal(bank: str) -> BuildResult:
    spec = load_fixture("cauchy_customer_kpis.json")
    return BuildResult(
        spec=spec,
        note="Read as the customers of the book.",
        cost=COST,
        rounds=2,
        review=Review(
            verdict="passed_with_advice",
            stopped_by="pass",
            summary="Answers the question.",
            open_findings=[
                ReviewFinding(key="model:designer:a:t", owner="designer", severity="advisory", text="Sharpen it.")
            ],
            send_backs=1,
        ),
        agents=[AgentCost(agent="designer", runs=2, tool_calls=2, input_tokens=500, output_tokens=50, seconds=1.0)],
    )


class Gated:
    """A builder that says one line, waits for the test to open the gate, then ends as `finish` says."""

    kind = "agent"

    def __init__(self, finish: Callable[[str], BuildResult | Clarification]) -> None:
        self.finish = finish
        self.gate = threading.Event()
        self.calls: list[dict[str, Any]] = []

    def build(
        self,
        *,
        bank: str,
        owner: str,
        question: str,
        previous: DashboardSpec | None = None,
        answers: Sequence[Answer] = (),
        may_ask: bool = True,
        progress: Any = None,
        cancelled: Callable[[], bool] | None = None,
    ) -> BuildResult | Clarification:
        self.calls.append({"question": question, "answers": list(answers), "may_ask": may_ask, "owner": owner})
        say = progress or (lambda event: None)
        say(BuildEvent(agent="interpreter", round=1, text="Reading your question", kind="start", spent=COST))
        assert self.gate.wait(5)
        if cancelled is not None and cancelled():
            raise BuildCancelledError("cancelled")
        say(BuildEvent(agent="reviewer", round=2, text="Round 2: review passed", kind="review", spent=COST))
        return self.finish(bank)


@pytest.fixture
def ctx(tmp_path: Path) -> Iterator[AppContext]:
    context = create_context(
        data_dir=tmp_path / "nodata", state_db=tmp_path / "state.duckdb", reports_dir=tmp_path / "r"
    )
    yield context


def start(client: TestClient, body: dict[str, Any], who: dict[str, str] = ANN) -> dict[str, Any]:
    res = client.post("/api/dashboards/builds", headers={**who, **Cauchy}, json=body)
    assert res.status_code == 202, res.text
    return dict(res.json())


def wait_until_done(client: TestClient, build_id: str) -> dict[str, Any]:
    for _ in range(200):
        view = client.get(f"/api/dashboards/builds/{build_id}", headers={**ANN, **Cauchy}).json()
        if view["status"] != "running":
            return dict(view)
        time.sleep(0.02)
    raise AssertionError("the build did not finish")


def wait_for_lines(client: TestClient, build_id: str, n: int) -> dict[str, Any]:
    for _ in range(200):
        view = client.get(f"/api/dashboards/builds/{build_id}", headers={**ANN, **Cauchy}).json()
        if len(view["events"]) >= n:
            return dict(view)
        time.sleep(0.02)
    raise AssertionError("no status line came")


def test_a_build_runs_in_the_background_and_a_reload_picks_it_up(ctx: AppContext) -> None:
    builder = Gated(proposal)
    ctx.dashboard_builder = builder
    client = TestClient(create_app(ctx, scheduler=False))
    started = start(client, {"question": "Who are our customers?"})
    assert started["status"] == "running"
    running = wait_for_lines(client, started["buildId"], 1)
    assert (running["status"], running["agentTitle"], running["round"]) == ("running", "Interpreter", 1)
    assert running["events"][0]["text"] == "Reading your question" and running["cost"]["inputTokens"] == 1_000
    assert running["cost"]["budgetToolCalls"] == BUILD_BUDGET.max_tool_calls and running["budgetSeconds"] == 360

    # a reload: a new client finds the build through the conversation and reads the same lines
    again = TestClient(create_app(ctx, scheduler=False))
    convo = again.get(f"/api/dashboards/conversations/{started['conversationId']}", headers={**ANN, **Cauchy}).json()
    assert convo["activeBuildId"] == started["buildId"] and convo["proposal"] is None
    assert (
        again.get(f"/api/dashboards/builds/{started['buildId']}", headers={**ANN, **Cauchy}).json()["events"]
        == running["events"]
    )
    # nobody else reads it
    assert client.get(f"/api/dashboards/builds/{started['buildId']}", headers={**BOB, **Cauchy}).status_code == 404
    # one build at a time in a conversation
    second = client.post(
        "/api/dashboards/builds",
        headers={**ANN, **Cauchy},
        json={"question": "again", "conversationId": started["conversationId"]},
    )
    assert second.status_code == 409

    builder.gate.set()
    done = wait_until_done(client, started["buildId"])
    assert done["status"] == "succeeded" and [e["text"] for e in done["events"]][-1] == "Round 2: review passed"
    convo = client.get(f"/api/dashboards/conversations/{started['conversationId']}", headers={**ANN, **Cauchy}).json()
    p = convo["proposal"]
    assert convo["activeBuildId"] is None and p["buildId"] == started["buildId"] and p["rounds"] == 2
    assert p["review"]["verdict"] == "passed_with_advice" and p["review"]["openFindings"][0]["ownerTitle"] == "Designer"
    assert p["agents"][0]["title"] == "Designer" and p["agents"][0]["runs"] == 2
    assert builder.calls[0]["owner"] == "ann@bank.example" and builder.calls[0]["may_ask"] is True


def test_cancel_stops_the_build_and_drops_its_result(ctx: AppContext) -> None:
    builder = Gated(proposal)
    ctx.dashboard_builder = builder
    client = TestClient(create_app(ctx, scheduler=False))
    started = start(client, {"question": "Who are our customers?"})
    wait_for_lines(client, started["buildId"], 1)
    cancelled = client.post(f"/api/dashboards/builds/{started['buildId']}/cancel", headers={**ANN, **Cauchy}).json()
    assert cancelled["status"] == "cancelled"  # at once, without waiting for the builder
    builder.gate.set()
    time.sleep(0.2)
    assert wait_until_done(client, started["buildId"])["status"] == "cancelled"
    convo = client.get(f"/api/dashboards/conversations/{started['conversationId']}", headers={**ANN, **Cauchy}).json()
    assert convo["proposal"] is None and convo["messages"][-1]["text"].startswith("You cancelled the build")


def test_the_builders_questions_are_answered_or_assumed(ctx: AppContext) -> None:
    asked = Clarification(
        questions=[
            ClarifyingQuestion(question="Which area?", default="Deposits"),
            ClarifyingQuestion(question="Which months?", default="The last twelve"),
        ],
        note="The request names no subject.",
        cost=COST,
    )
    builder = Gated(lambda bank: asked)
    ctx.dashboard_builder = builder
    client = TestClient(create_app(ctx, scheduler=False))
    builder.gate.set()
    first = start(client, {"question": "show me how we're doing"})
    assert wait_until_done(client, first["buildId"])["status"] == "clarifying"
    convo = client.get(f"/api/dashboards/conversations/{first['conversationId']}", headers={**ANN, **Cauchy}).json()
    assert [q["default"] for q in convo["clarification"]["questions"]] == ["Deposits", "The last twelve"]

    builder.finish = proposal
    assumed = start(client, {"conversationId": first["conversationId"], "assume": True})
    assert wait_until_done(client, assumed["buildId"])["status"] == "succeeded"
    call = builder.calls[-1]
    assert call["question"] == "show me how we're doing" and call["may_ask"] is False
    assert [(a.question, a.answer) for a in call["answers"]] == [
        ("Which area?", "Deposits"),
        ("Which months?", "The last twelve"),
    ]
    convo = client.get(f"/api/dashboards/conversations/{first['conversationId']}", headers={**ANN, **Cauchy}).json()
    assert convo["clarification"] is None and convo["proposal"] is not None
    assert "Build with these assumptions." in [m["text"] for m in convo["messages"]]

    # answering needs questions: a conversation with none refuses
    refused = client.post(
        "/api/dashboards/builds",
        headers={**ANN, **Cauchy},
        json={"conversationId": first["conversationId"], "answers": ["x"]},
    )
    assert refused.status_code == 409


def test_answers_fill_the_questions_in_order_and_an_empty_one_takes_its_default(ctx: AppContext) -> None:
    asked = Clarification(
        questions=[
            ClarifyingQuestion(question="Which area?", default="Deposits"),
            ClarifyingQuestion(question="Who?", default="Board"),
        ],
        note="n",
        cost=COST,
    )
    builder = Gated(lambda bank: asked)
    builder.gate.set()
    ctx.dashboard_builder = builder
    client = TestClient(create_app(ctx, scheduler=False))
    first = start(client, {"question": "how are we doing"})
    wait_until_done(client, first["buildId"])
    builder.finish = proposal
    answered = start(client, {"conversationId": first["conversationId"], "answers": ["Mortgages", ""]})
    wait_until_done(client, answered["buildId"])
    assert [a.answer for a in builder.calls[-1]["answers"]] == ["Mortgages", "Board"]


def test_an_exception_never_reaches_the_browser_in_its_own_words(ctx: AppContext) -> None:
    def boom(bank: str) -> BuildResult:
        raise RuntimeError("token=abc123 at /internal/path")

    builder = Gated(boom)
    builder.gate.set()
    ctx.dashboard_builder = builder
    client = TestClient(create_app(ctx, scheduler=False))
    started = start(client, {"question": "Who are our customers?"})
    done = wait_until_done(client, started["buildId"])
    assert done["status"] == "failed" and done["error"] == FAILED_TEXT
    convo = client.get(f"/api/dashboards/conversations/{started['conversationId']}", headers={**ANN, **Cauchy}).json()
    assert convo["refusal"]["error"] == FAILED_TEXT and "abc123" not in str(convo)

    # the builder's own refusal is worded for the user and is shown
    def refuse(bank: str) -> BuildResult:
        raise BuildError("The team stopped after 3 rounds with 1 blocking finding open: the title.")

    builder.finish = refuse
    started = start(client, {"question": "Who are our customers?"})
    assert wait_until_done(client, started["buildId"])["error"].startswith("The team stopped after 3 rounds")

    # the request-scoped build route (CAU-2163) keeps the same rule, off the event loop
    sync = client.post("/api/dashboards/build", headers={**ANN, **Cauchy}, json={"question": "Who are our customers?"})
    assert sync.status_code == 500 and "The team stopped" in sync.json()["error"]
    builder.finish = boom
    sync = client.post("/api/dashboards/build", headers={**ANN, **Cauchy}, json={"question": "Who are our customers?"})
    assert sync.status_code == 500 and sync.json()["error"] == FAILED_TEXT


def test_the_runner_caps_the_builds_running_at_once(ctx: AppContext) -> None:
    started: list[str] = []
    runner = BuildRunner(
        ctx.builds, ctx.dashboards, lambda: Gated(proposal), max_running=1, spawn=lambda w, n: started.append(n)
    )
    kwargs: dict[str, Any] = {
        "bank": "cauchy",
        "owner": "ann@bank.example",
        "dashboard_id": None,
        "question": "q",
        "previous": None,
        "answers": [],
        "may_ask": True,
    }
    runner.start(conversation_id="a" * 32, **kwargs)
    with pytest.raises(TooManyBuildsError):
        runner.start(conversation_id="b" * 32, **kwargs)
    assert len(started) == 1


def test_a_cancelled_build_holds_its_place_until_its_thread_stops(ctx: AppContext) -> None:
    """OA-154 (CAU-2203): the row says cancelled at once, but the thread finishing its tool call still counts."""
    works: list[Callable[[], None]] = []
    runner = BuildRunner(
        ctx.builds, ctx.dashboards, lambda: Gated(proposal), max_running=1, spawn=lambda w, n: works.append(w)
    )
    kwargs: dict[str, Any] = {
        "bank": "cauchy",
        "owner": "ann@bank.example",
        "dashboard_id": None,
        "question": "q",
        "previous": None,
        "answers": [],
        "may_ask": True,
    }
    row = runner.start(conversation_id="a" * 32, **kwargs)
    ctx.builds.cancel("cauchy", row.build_id, "ann@bank.example")
    assert ctx.builds.running_count() == 0 and runner.live() == 1
    with pytest.raises(TooManyBuildsError):
        runner.start(conversation_id="b" * 32, **kwargs)
    builder = Gated(proposal)
    builder.gate.set()
    runner.builder = lambda: builder
    works[0]()  # the thread runs to its next check, sees the cancel and ends
    assert runner.live() == 0
    runner.start(conversation_id="b" * 32, **kwargs)


def test_two_starts_in_one_conversation_run_one_build_and_write_one_message(ctx: AppContext) -> None:
    """OA-154 (CAU-2203): the build is claimed before the conversation takes the message."""
    builder = Gated(proposal)
    ctx.dashboard_builder = builder
    client = TestClient(create_app(ctx, scheduler=False))
    first = start(client, {"question": "how are we doing"})
    cid = first["conversationId"]
    # a second start that passed the running check a moment before the first claimed the conversation
    ctx.builds.running_in = lambda *a, **k: None  # type: ignore[method-assign]
    again = client.post(
        "/api/dashboards/builds",
        headers={**ANN, **Cauchy},
        json={"conversationId": cid, "question": "how are we doing"},
    )
    assert again.status_code == 409
    builder.gate.set()
    wait_until_done(client, first["buildId"])
    convo = client.get(f"/api/dashboards/conversations/{cid}", headers={**ANN, **Cauchy}).json()
    assert [m["role"] for m in convo["messages"]] == ["user", "assistant"]


def test_setup_names_the_builder_kind(ctx: AppContext) -> None:
    client = TestClient(create_app(ctx, scheduler=False))
    assert client.get("/api/dashboards/setup", headers={**ANN, **Cauchy}).json()["builder"] == "prepared"
    ctx.dashboard_builder = Gated(proposal)
    assert client.get("/api/dashboards/setup", headers={**ANN, **Cauchy}).json()["builder"] == "agent"


def test_a_build_refused_for_capacity_leaves_the_questions_answerable(ctx: AppContext) -> None:
    asked = Clarification(
        questions=[ClarifyingQuestion(question="Which area?", default="Deposits")], note="n", cost=COST
    )
    builder = Gated(lambda bank: asked)
    builder.gate.set()
    ctx.dashboard_builder = builder
    client = TestClient(create_app(ctx, scheduler=False))
    first = start(client, {"question": "how are we doing"})
    wait_until_done(client, first["buildId"])
    # four builds of other conversations hold every place
    for i in range(4):
        ctx.builds.start("cauchy", "ann@bank.example", f"{i}" * 32, None)
    busy = client.post(
        "/api/dashboards/builds",
        headers={**ANN, **Cauchy},
        json={"conversationId": first["conversationId"], "assume": True},
    )
    assert busy.status_code == 429
    convo = client.get(f"/api/dashboards/conversations/{first['conversationId']}", headers={**ANN, **Cauchy}).json()
    assert convo["clarification"] is not None and convo["messages"][-1]["role"] == "assistant"


def test_a_build_that_stopped_without_a_word_says_so_in_the_conversation(ctx: AppContext) -> None:
    from datetime import UTC, datetime, timedelta

    from bookdesk.state.build_store import STALE_AFTER_S, STALE_TEXT, BuildStore

    ctx.dashboards.add_message("cauchy", "c" * 32, "user", {"kind": "question", "text": "q"}, None, "ann@bank.example")
    row = ctx.builds.start("cauchy", "ann@bank.example", "c" * 32, None)
    ctx.builds = BuildStore(ctx.state, clock=lambda: datetime.now(UTC) + timedelta(seconds=STALE_AFTER_S + 5))
    client = TestClient(create_app(ctx, scheduler=False))  # the app reads its builds past the stale threshold
    view = client.get(f"/api/dashboards/builds/{row.build_id}", headers={**ANN, **Cauchy}).json()
    assert (view["status"], view["error"]) == ("failed", STALE_TEXT)
    convo = client.get(f"/api/dashboards/conversations/{'c' * 32}", headers={**ANN, **Cauchy}).json()
    assert convo["refusal"]["error"] == STALE_TEXT


def test_a_stale_build_found_through_the_conversation_says_so_once(ctx: AppContext) -> None:
    from datetime import UTC, datetime, timedelta

    from bookdesk.state.build_store import STALE_AFTER_S, STALE_TEXT, BuildStore

    ctx.dashboards.add_message("cauchy", "d" * 32, "user", {"kind": "question", "text": "q"}, None, "ann@bank.example")
    row = ctx.builds.start("cauchy", "ann@bank.example", "d" * 32, None)
    ctx.builds = BuildStore(ctx.state, clock=lambda: datetime.now(UTC) + timedelta(seconds=STALE_AFTER_S + 5))
    client = TestClient(create_app(ctx, scheduler=False))
    # a reload reads the conversation first: the build is ended there and the conversation says so
    convo = client.get(f"/api/dashboards/conversations/{'d' * 32}", headers={**ANN, **Cauchy}).json()
    assert convo["activeBuildId"] is None and convo["refusal"]["error"] == STALE_TEXT
    assert convo["lastBuildId"] == row.build_id
    # a second reader of the build adds nothing more
    client.get(f"/api/dashboards/builds/{row.build_id}", headers={**ANN, **Cauchy})
    again = client.get(f"/api/dashboards/conversations/{'d' * 32}", headers={**ANN, **Cauchy}).json()
    assert [m["text"] for m in again["messages"]].count(STALE_TEXT) == 1


# ---- a small question answered in the chat (CAU-2210) ----------------------------------------------------------

ANSWERED = GenieAnswer(
    question="How many customers do we have?",
    sql="SELECT COUNT(*) AS customers FROM customers",
    summary="We have 10.000 customers.",
    rows=[{"customers": 10000}],
    provider="model",
    model="claude-sonnet-5-5",
    matched_question=None,
    note="Read as every customer on the book.",
    suggestions=[],
)


class Answering(Gated):
    """A builder that answers in the chat while the build allows it, and proposes a dashboard when it does not."""

    def build(self, **arguments: Any) -> Any:
        allow = arguments.pop("allow_answer", True)
        result = super().build(**arguments)
        self.calls[-1]["allow_answer"] = allow
        if allow:
            return ChatAnswer(answer=ANSWERED, reason="One figure answers it.", note="n", cost=COST)
        return result


def test_a_chat_answer_ends_the_build_as_succeeded_and_stays_on_the_page(ctx: AppContext) -> None:
    builder = Answering(proposal)
    builder.gate.set()
    ctx.dashboard_builder = builder
    client = TestClient(create_app(ctx, scheduler=False))
    first = start(client, {"question": "How many customers do we have?"})
    assert wait_until_done(client, first["buildId"])["status"] == "succeeded"
    convo = client.get(f"/api/dashboards/conversations/{first['conversationId']}", headers={**ANN, **Cauchy}).json()
    a = convo["answer"]
    assert a["answer"]["sql"] == ANSWERED.sql and a["answer"]["rows"] == [{"customers": 10000}]
    assert a["answer"]["summary"] == "We have 10.000 customers." and a["answer"]["provider"] == "model"
    assert a["reason"] == "One figure answers it." and a["buildId"] == first["buildId"] and a["seconds"] == 2.0
    assert a["failed"] is False
    assert convo["proposal"] is None and convo["refusal"] is None and convo["clarification"] is None
    assert convo["messages"][-1]["text"] == "We have 10.000 customers."
    assert builder.calls[0]["allow_answer"] is True


def test_make_this_a_dashboard_starts_a_team_build_on_the_same_question(ctx: AppContext) -> None:
    builder = Answering(proposal)
    builder.gate.set()
    ctx.dashboard_builder = builder
    client = TestClient(create_app(ctx, scheduler=False))
    first = start(client, {"question": "How many customers do we have?"})
    wait_until_done(client, first["buildId"])
    made = start(client, {"conversationId": first["conversationId"], "makeDashboard": True})
    assert made["conversationId"] == first["conversationId"]
    assert wait_until_done(client, made["buildId"])["status"] == "succeeded"
    call = builder.calls[-1]
    assert call["question"] == "How many customers do we have?" and call["allow_answer"] is False
    assert call["may_ask"] is True and call["answers"] == []
    convo = client.get(f"/api/dashboards/conversations/{first['conversationId']}", headers={**ANN, **Cauchy}).json()
    assert convo["answer"] is None and convo["proposal"]["buildId"] == made["buildId"]
    assert "Make this a dashboard." in [m["text"] for m in convo["messages"]]


def test_make_this_a_dashboard_needs_a_chat_answer_to_follow(ctx: AppContext) -> None:
    builder = Gated(proposal)
    builder.gate.set()
    ctx.dashboard_builder = builder
    client = TestClient(create_app(ctx, scheduler=False))
    first = start(client, {"question": "Show deposits by month"})
    wait_until_done(client, first["buildId"])
    body = {"conversationId": first["conversationId"], "makeDashboard": True}
    assert client.post("/api/dashboards/builds", headers={**ANN, **Cauchy}, json=body).status_code == 409
    no_conversation = client.post("/api/dashboards/builds", headers={**ANN, **Cauchy}, json={"makeDashboard": True})
    assert no_conversation.status_code == 400
    with_answers = client.post("/api/dashboards/builds", headers={**ANN, **Cauchy}, json={**body, "assume": True})
    assert with_answers.status_code == 400


def test_a_failed_chat_answer_says_so_once_in_the_conversation(ctx: AppContext) -> None:
    failed = ANSWERED.model_copy(update={"rows": [], "summary": "The query failed: Binder Error: no branch_id"})

    class Failing(Answering):
        def build(self, **arguments: Any) -> Any:
            super().build(**arguments)
            return ChatAnswer(answer=failed, reason="One figure answers it.", note="n", cost=COST)

    builder = Failing(proposal)
    builder.gate.set()
    ctx.dashboard_builder = builder
    client = TestClient(create_app(ctx, scheduler=False))
    first = start(client, {"question": "How many customers does each branch have?"})
    wait_until_done(client, first["buildId"])
    convo = client.get(f"/api/dashboards/conversations/{first['conversationId']}", headers={**ANN, **Cauchy}).json()
    assert convo["messages"][-1]["text"] == "The query failed, so there is no answer."
    assert convo["answer"]["answer"]["summary"].startswith("The query failed: Binder Error")
    assert convo["answer"]["failed"] is True


@pytest.mark.parametrize(
    ("answer", "failed"),
    [
        ({"sql": "SELECT 1", "rows": [], "summary": "The model's answer could not be read."}, True),
        ({"sql": "SELECT 1", "rows": [], "summary": "The query returned no rows."}, False),
        ({"sql": "", "rows": [], "summary": "This question cannot be answered from the tables."}, False),
        ({"sql": "SELECT 1", "rows": [{"n": 1}], "summary": "One."}, False),
    ],
)
def test_an_answer_fails_when_a_query_ran_and_left_nothing_but_its_error(answer: dict[str, Any], failed: bool) -> None:
    from bookdesk.routes.dashboards import _answer_failed

    assert _answer_failed(answer) is failed
