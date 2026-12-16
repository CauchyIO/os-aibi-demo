"""
The Ask comparison (CAU-2218) over a fake Ask and the fake Genie One MCP server: both answers in parallel,
Genie One's failures stated without touching ours, the guard and the catalog check on each side, one
parent trace with two child spans, and the vote as feedback from the user. No network, no model.
"""

from __future__ import annotations

import threading
from collections.abc import Iterator
from pathlib import Path

import mlflow
import pytest
from mlflow.entities import AssessmentSourceType

import bookdesk.genie.compare as compare_module
from bookdesk.api_types import ComparedAnswer, ComparedSide, GenieAnswer, PageContext
from bookdesk.banks import banks
from bookdesk.data import user_token
from bookdesk.genie.compare import AskComparison, record_vote
from bookdesk.genie.genie_one import LOGIN, WITHDRAWN, GenieOneClient
from bookdesk.genie.settings import GenieOneSettings, effective_settings
from bookdesk.profiles import ProfileKey

from .fake_mcp import FakeGenieOne, QueryItem

pytestmark = pytest.mark.unit

TOKEN = "user-token-forwarded-by-the-platform"
PREAMBLE = "Answer only from the bank's data in catalog book_desk_cauchy."
OURS = GenieAnswer(
    question="How many active customers?",
    sql="SELECT COUNT(*) AS active FROM customers WHERE churned_date IS NULL",
    summary="We have 9.157 active customers.",
    rows=[{"active": 9157}],
    provider="model",
    model="fake-model",
    matched_question=None,
    note="Active means not churned.",
    suggestions=[],
)


class FakeAsk:
    """The app's own Ask: a fixed answer; optionally waits for Genie One to be asked (the parallelism test)."""

    def __init__(self, barrier: threading.Barrier | None = None) -> None:
        self.barrier = barrier
        self.tokens: list[str | None] = []
        self.contexts: list[PageContext | None] = []

    def ask(self, profile: ProfileKey, question: str, context: PageContext | None = None) -> GenieAnswer:
        self.tokens.append(user_token.get())  # the request's token reached this worker thread
        self.contexts.append(context)  # the page context the comparison passed on (CAU-2215)
        if self.barrier:
            self.barrier.wait()
        return OURS

    def suggestions(self, profile: ProfileKey) -> list[str]:
        return []


def comparison(
    fake: FakeGenieOne,
    ask: FakeAsk | None = None,
    settings: GenieOneSettings | None = None,
    deadline_s: float = 5.0,
    cancel_s: float = 0.1,
) -> AskComparison:
    client = GenieOneClient(
        "https://h/m", poll_intervals=(0.01,), deadline_s=deadline_s, cancel_s=cancel_s, http_client=fake.http_client
    )
    chosen = settings or GenieOneSettings(compare=True, preamble=PREAMBLE)
    return AskComparison(ask or FakeAsk(), client, {"cauchy": chosen}, {"cauchy": "book_desk_cauchy"})


def settle(compared: AskComparison, answer: ComparedAnswer) -> ComparedSide:
    """Genie One's side once its background turn and the trace have ended."""
    side = compared.answers.wait(answer.comparison.genie_answer_id, timeout=10)
    assert side is not None, "Genie One's side did not end within 10 s"
    return side


@pytest.fixture
def as_user() -> Iterator[None]:
    reset = user_token.set(TOKEN)
    yield
    user_token.reset(reset)


def test_both_answers_run_in_parallel_with_the_users_token(as_user: None) -> None:
    # each side waits at the barrier for the other: one after the other would break it after 5 s
    barrier = threading.Barrier(2, timeout=5)
    fake = FakeGenieOne(on_ask=barrier.wait)
    ask = FakeAsk(barrier)
    compared = comparison(fake, ask)
    answer = compared.ask("cauchy", "How many active customers?")
    genie = settle(compared, answer)
    assert ask.tokens == [TOKEN] and set(fake.authorizations) == {f"Bearer {TOKEN}"}
    assert answer.comparison.book_desk.status == "answered" and genie.status == "answered"
    assert genie.rows == [{"active": 9157}]


def test_our_answer_returns_at_once_while_genie_one_thinks_on_in_the_background(as_user: None) -> None:
    import time

    fake = FakeGenieOne(polls_in_progress=40)  # 40 polls of 0.02 s: about a second of thinking
    compared = AskComparison(
        FakeAsk(),
        GenieOneClient("https://h/m", poll_intervals=(0.02,), http_client=fake.http_client),
        {"cauchy": GenieOneSettings(compare=True, preamble=PREAMBLE)},
        {"cauchy": "book_desk_cauchy"},
    )
    started = time.monotonic()
    answer = compared.ask("cauchy", "How many active customers?")
    assert time.monotonic() - started < 0.5 and answer.summary == OURS.summary
    running = answer.comparison.genie
    assert running.status == "running" and running.number_guard is None and running.catalog_check is None
    genie = settle(compared, answer)
    assert genie.status == "answered" and genie.rows == [{"active": 9157}] and genie.seconds >= 0.5


def test_todays_answer_stays_whole_beside_the_comparison(as_user: None) -> None:
    compared = comparison(FakeGenieOne())
    answer = compared.ask("cauchy", "How many active customers?")
    wire = answer.model_dump(by_alias=True)
    comparison_wire = wire.pop("comparison")
    assert wire == OURS.model_dump(by_alias=True)
    assert set(comparison_wire) == {"traceId", "genieMode", "bookDesk", "genie", "genieAnswerId"}
    assert set(comparison_wire["genie"]) == {
        "answerer", "status", "reason", "summary", "sql", "rows", "seconds", "numberGuard", "catalogCheck", "deepLink",
        "recorded", "answerSqlMissing",
    }  # fmt: skip
    ours = answer.comparison.book_desk
    assert (ours.summary, ours.sql, ours.rows) == (OURS.summary, OURS.sql, OURS.rows)
    assert ours.number_guard and ours.number_guard.passed
    assert ours.catalog_check and ours.catalog_check.status == "inside"  # unqualified: the bank's catalog
    settle(compared, answer)


def test_the_preamble_reaches_genie_ask_and_the_catalog_check_still_applies(as_user: None) -> None:
    fake = FakeGenieOne(
        items=[
            QueryItem("pub_1_output", "SELECT COUNT(*) AS n FROM samples.bakehouse.sales", [{"name": "n"}], [["9157"]])
        ]
    )
    compared = comparison(fake)
    answer = compared.ask("cauchy", "How many active customers?")
    genie = settle(compared, answer)
    assert fake.calls[0] == ("genie_ask", {"question": f"{PREAMBLE}\n\nHow many active customers?"})
    assert answer.comparison.genie_mode == "preamble"
    assert (
        genie.catalog_check and genie.catalog_check.status == "outside" and genie.catalog_check.outside == ["samples"]
    )


def test_plain_mode_sends_the_question_alone(as_user: None) -> None:
    fake = FakeGenieOne()
    settings = effective_settings(GenieOneSettings(compare=True, preamble=PREAMBLE), {"GENIE_ONE_PREAMBLE": "off"})
    compared = comparison(fake, settings=settings)
    answer = compared.ask("cauchy", "How many?")
    settle(compared, answer)
    assert fake.calls[0] == ("genie_ask", {"question": "How many?"}) and answer.comparison.genie_mode == "plain"


@pytest.mark.parametrize(
    ("fake", "status", "reason"),
    [
        (
            FakeGenieOne(never_finishes=True),
            "timeout",
            "Genie One gave no answer within 0.4 s; the question was cancelled.",
        ),
        (
            FakeGenieOne(tool_error="warehouse stopped"),
            "failed",
            "Genie One's genie_poll_response failed: warehouse stopped",
        ),
        (
            FakeGenieOne(
                rpc_error={"code": -32042, "message": "URL elicitation required", "data": {"elicitations": []}}
            ),
            "login_required",
            LOGIN,
        ),
    ],
    ids=["timeout", "error", "minus-32042"],
)
def test_genie_ones_failure_leaves_our_answer_intact_and_says_why(
    as_user: None, fake: FakeGenieOne, status: str, reason: str
) -> None:
    compared = comparison(fake, deadline_s=0.4, cancel_s=0.1)
    answer = compared.ask("cauchy", "How many active customers?")
    assert answer.summary == OURS.summary and answer.rows == OURS.rows and answer.sql == OURS.sql
    assert answer.comparison.book_desk.status == "answered"
    genie = settle(compared, answer)
    assert (genie.status, genie.reason) == (status, reason)
    if status == "timeout":  # the background turn is cancelled, not left running on the user's warehouse
        assert fake.names()[-1] == "genie_cancel_response"
    assert genie.rows == [] and genie.summary == ""


def test_the_number_guard_runs_on_genies_summary_against_genies_rows(as_user: None) -> None:
    def genie_of(fake: FakeGenieOne) -> ComparedSide:
        compared = comparison(fake)
        return settle(compared, compared.ask("cauchy", "How many active customers?"))

    invented = genie_of(
        FakeGenieOne(final_answer="There are **9,157** active customers, **12.4%** more than last year.")
    )
    assert invented.number_guard and not invented.number_guard.passed and invented.number_guard.invented == ["12.4"]
    passing = genie_of(FakeGenieOne())
    assert passing.number_guard and passing.number_guard.passed and passing.number_guard.invented == []
    # our rows are not Genie One's: the same figure fails when only our rows hold it
    elsewhere = genie_of(FakeGenieOne(items=[QueryItem("pub_1_output", "SELECT 1", [{"name": "n"}], [["1"]])]))
    assert elsewhere.number_guard and not elsewhere.number_guard.passed


def test_without_a_user_token_genie_one_is_unavailable_and_ours_answers() -> None:
    fake = FakeGenieOne()
    compared = comparison(fake)
    answer = compared.ask("cauchy", "How many active customers?")
    assert settle(compared, answer).status == "unavailable" and fake.calls == []
    assert answer.summary == OURS.summary


@pytest.fixture
def traces(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Tracing on, into a file store under tmp_path; off again afterwards (tests/conftest.py keeps it off)."""
    monkeypatch.setenv("MLFLOW_ALLOW_FILE_STORE", "true")
    previous = mlflow.get_tracking_uri()
    mlflow.set_tracking_uri((tmp_path / "mlruns").as_uri())
    mlflow.set_experiment("verify-ask-compare")
    mlflow.tracing.enable()
    try:
        yield
    finally:
        mlflow.tracing.disable()
        mlflow.set_tracking_uri(previous)


def test_one_parent_trace_with_two_child_spans(as_user: None, traces: None) -> None:
    compared = comparison(FakeGenieOne())
    answer = compared.ask("cauchy", "How many active customers?")
    trace_id = answer.comparison.trace_id
    assert trace_id
    settle(compared, answer)  # the parent span ends after Genie One's child, in the background
    mlflow.flush_trace_async_logging()
    trace = mlflow.get_trace(trace_id)
    assert trace is not None
    spans = trace.data.spans
    (root,) = [s for s in spans if s.parent_id is None]
    assert root.name == "ask_compare"
    children = sorted(s.name for s in spans if s.parent_id == root.span_id)
    assert children == ["book_desk_answer", "genie_one_answer"]
    genie = next(s for s in spans if s.name == "genie_one_answer")
    assert genie.attributes["status"] == "answered" and genie.attributes["catalog_check"] == "inside"
    assert trace.info.tags["agent"] == "ask_compare"
    assert TOKEN not in str([s.to_dict() for s in spans])  # the token is in no span


def test_the_vote_is_logged_as_feedback_with_the_user_as_its_source(as_user: None, traces: None) -> None:
    compared = comparison(FakeGenieOne())
    answer = compared.ask("cauchy", "How many active customers?")
    trace_id = answer.comparison.trace_id
    assert trace_id
    settle(compared, answer)
    mlflow.flush_trace_async_logging()
    record_vote(trace_id, "Genie", "banker@bank.example", "cauchy")
    trace = mlflow.get_trace(trace_id)
    assert trace is not None
    (vote,) = [a for a in trace.info.assessments if a.name == compare_module.VOTE_NAME]
    assert vote.value == "Genie"
    assert vote.source.source_type == AssessmentSourceType.HUMAN and vote.source.source_id == "banker@bank.example"
    assert vote.metadata == {"bank": "cauchy"}


def test_a_vote_sent_as_soon_as_genie_ones_side_appears_finds_its_trace(
    as_user: None, traces: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    # the export is asynchronous, as in the app: the side is published only once the trace is written (CAU-2219)
    monkeypatch.setenv("MLFLOW_ENABLE_ASYNC_TRACE_LOGGING", "true")
    compared = comparison(FakeGenieOne())
    answer = compared.ask("cauchy", "How many active customers?")
    trace_id = answer.comparison.trace_id
    assert trace_id
    settle(compared, answer)
    record_vote(trace_id, "Same", "banker@bank.example", "cauchy")  # no flush of the test's own
    trace = mlflow.get_trace(trace_id)
    assert trace is not None and [a.value for a in trace.info.assessments] == ["Same"]


def test_each_bank_folder_declares_the_comparison_off_and_a_preamble_naming_its_catalog() -> None:
    for key, bank in banks().items():
        assert bank.genie_one.compare is False  # off by default (the session's rule)
        assert bank.genie_one.mode == "preamble"
        assert f"book_desk_{key}" in (bank.genie_one.preamble or "")
        assert bank.profile.bank_name in (bank.genie_one.preamble or "")


def test_the_deadline_is_300_s_unless_the_environment_names_a_positive_number() -> None:
    from bookdesk.app import genie_one_deadline

    assert genie_one_deadline({}) == 300.0 and genie_one_deadline({"GENIE_ONE_DEADLINE_S": "90"}) == 90.0
    assert genie_one_deadline({"GENIE_ONE_DEADLINE_S": "soon"}) == 300.0  # a typo never stops the app
    assert genie_one_deadline({"GENIE_ONE_DEADLINE_S": "-1"}) == 300.0


def test_the_environment_switches_a_bank_on_and_refuses_a_typo() -> None:
    declared = GenieOneSettings(preamble=PREAMBLE)
    assert effective_settings(declared, {}).compare is False
    assert effective_settings(declared, {"GENIE_ONE_COMPARE": "on"}).compare is True
    with pytest.raises(ValueError, match="expected on or off"):
        effective_settings(declared, {"GENIE_ONE_COMPARE": "maybe"})


class BrokenAsk(FakeAsk):
    def ask(self, profile: ProfileKey, question: str, context: PageContext | None = None) -> GenieAnswer:
        raise RuntimeError("the warehouse is gone")


def test_our_ask_failing_fails_at_once_without_waiting_for_genie_one(as_user: None) -> None:
    import time

    fake = FakeGenieOne(never_finishes=True)
    compared = comparison(fake, BrokenAsk(), deadline_s=30, cancel_s=0.1)
    started = time.monotonic()
    with pytest.raises(RuntimeError, match="the warehouse is gone"):
        compared.ask("cauchy", "How many?")
    assert time.monotonic() - started < 2  # the route answers 500 as today, not after Genie One's deadline
    # and nobody will read Genie One's answer, so its turn is withdrawn at the next poll, well before the deadline
    (run,) = compared.answers._runs.values()
    assert run.ended.wait(5) and run.side is not None
    assert run.side.status == "failed" and run.side.reason == WITHDRAWN
    assert fake.names()[-1] == "genie_cancel_response"
