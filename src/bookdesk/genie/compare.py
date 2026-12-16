"""
The Ask comparison (CAU-2218): one question to the app's own Ask and to Genie One at once, ours returned at
once and Genie One's read when it ends, and the user's vote on which was better.

With the bank's switch on (bookdesk/genie/settings.py) `POST /api/genie/ask` comes here and returns as soon as
our answer is ready; Genie One's turn (minutes, past the Apps proxy's 120 s) goes on in the background and
`GET /api/genie/answers/{id}` reads it (bookdesk/genie/answers.py; Victor, 2026-10-21). One trace: a background
thread opens the parent span, `ask_compare`, runs ours as `book_desk_answer` (whose child is Ask's own `ask`)
and Genie One as `genie_one_answer` in a thread of its own, each from a copy of the request's context (the
signed-in user and their token), and ends the parent after both; its id returns with our answer.

Each side gets the number guard and the catalog check (bookdesk/genie/checks.py); a Genie One timeout, error
or sign-in request is its side's stated reason and never touches ours. The response is today's answer with a
`comparison` beside it, so a client that reads only today's fields keeps working.

The vote is MLflow feedback on the parent trace, the user as its HUMAN source; on Databricks it lands in
the bank's `book_desk_<bank>.traces.agents_otel_annotations`.
"""

from __future__ import annotations

import contextvars
import logging
import threading
import time
from collections.abc import Callable, Mapping
from concurrent.futures import Future
from typing import Any, Protocol, TypeVar, runtime_checkable

import mlflow
from mlflow.entities import AssessmentSource, AssessmentSourceType, SpanType
from mlflow.entities.span import NO_OP_SPAN_TRACE_ID

from bookdesk.api_types import ComparedAnswer, ComparedSide, Comparison, GenieAnswer, PageContext, VoteChoice
from bookdesk.data import user_token
from bookdesk.genie.answers import GenieAnswers, GenieRun
from bookdesk.genie.checks import catalog_check, number_guard
from bookdesk.genie.context import context_line
from bookdesk.genie.genie_one import GenieOneAsker, GenieOneReply
from bookdesk.genie.genie_service import GenieService
from bookdesk.genie.settings import GenieOneSettings
from bookdesk.profiles import ProfileKey
from bookdesk.tracing import tag_trace, trace_user

log = logging.getLogger(__name__)

# the `agent` tag of a comparison's trace (bookdesk/tracing.py)
COMPARE_AGENT = "ask_compare"
VOTE_NAME = "better_answer"
VOTE_CHOICES: tuple[VoteChoice, ...] = ("Book Desk", "Genie", "Same")

T = TypeVar("T")


@runtime_checkable
class RecordedTimes(Protocol):
    """An Ask that replays recordings (bookdesk/genie/replay.py) knows how long the recorded answer took live."""

    def recorded_seconds(self, profile: ProfileKey, question: str, context: PageContext | None) -> float | None: ...


def _in_copied_context(fn: Callable[[], T]) -> Callable[[], T]:
    """`fn` to run in a worker thread from a copy of this thread's context: the open span, the identity, the token."""
    context = contextvars.copy_context()
    return lambda: context.run(fn)


def _attributes(side: ComparedSide) -> dict[str, Any]:
    return {
        "answerer": side.answerer,
        "status": side.status,
        "seconds": side.seconds,
        "number_guard_passed": side.number_guard.passed if side.number_guard else None,
        "catalog_check": side.catalog_check.status if side.catalog_check else None,
    }


class AskComparison:
    def __init__(
        self,
        ask: GenieService,
        genie_one: GenieOneAsker,
        settings: Mapping[ProfileKey, GenieOneSettings],
        catalogs: Mapping[ProfileKey, str],
        answers: GenieAnswers | None = None,
    ) -> None:
        self.answers = answers or GenieAnswers()
        self.ask_service = ask
        self.genie_one = genie_one
        self.settings = settings
        self.catalogs = catalogs

    def enabled(self, profile: ProfileKey) -> bool:
        settings = self.settings.get(profile)
        return bool(settings and settings.compare)

    def _settings(self, profile: ProfileKey) -> GenieOneSettings:
        return self.settings.get(profile) or GenieOneSettings()

    def ask(self, profile: ProfileKey, question: str, context: PageContext | None = None) -> ComparedAnswer:
        """Our answer now, Genie One's in the background (`self.answers`, by `comparison.genieAnswerId`); raises only
        when our own Ask does, as today's route. One trace: the parent span lives in the background thread, so it
        ends after Genie One's child span, and its id comes back with our answer for the vote. The page context
        (CAU-2215) goes to both sides, ours in its prompts and Genie One's as one line before the question, so the
        vote compares like with like; the parent span records it."""
        settings = self._settings(profile)
        run = self.answers.create(profile, trace_user())
        ours: Future[tuple[GenieAnswer, ComparedSide]] = Future()
        trace: Future[str | None] = Future()
        worker = threading.Thread(
            target=_in_copied_context(lambda: self._compare(profile, question, settings, run, ours, trace, context)),
            name=f"ask-compare-{run.answer_id[:8]}",
            daemon=True,
        )
        worker.start()
        run.trace_id = trace.result()
        answer, book_desk = ours.result()  # our Ask failing fails the request at once, as today
        comparison = Comparison(
            trace_id=run.trace_id,
            genie_mode=settings.mode,
            book_desk=book_desk,
            genie=run.state(),
            genie_answer_id=run.answer_id,
        )
        return ComparedAnswer(**answer.model_dump(by_alias=False), comparison=comparison)

    def _compare(
        self,
        profile: ProfileKey,
        question: str,
        settings: GenieOneSettings,
        run: GenieRun,
        ours: Future[tuple[GenieAnswer, ComparedSide]],
        trace: Future[str | None],
        context: PageContext | None = None,
    ) -> None:
        """The background thread: the parent span, Genie One's child in a thread of its own, ours here."""
        genie: list[ComparedSide] = []
        try:
            with mlflow.start_span(name=COMPARE_AGENT, span_type=SpanType.CHAIN) as parent:
                inputs: dict[str, Any] = {"question": question, "genie_mode": settings.mode}
                if context is not None:
                    inputs["context"] = context.model_dump(by_alias=True, exclude_none=True)
                parent.set_inputs(inputs)
                trace.set_result(parent.trace_id if parent.trace_id != NO_OP_SPAN_TRACE_ID else None)
                genie_thread = threading.Thread(
                    target=_in_copied_context(
                        lambda: genie.append(self._genie(profile, question, settings, run, context))
                    ),
                    name=f"genie-one-{run.answer_id[:8]}",
                    daemon=True,
                )
                genie_thread.start()
                try:
                    result = self._book_desk(profile, question, context)
                except Exception as err:
                    run.withdrawn.set()  # nobody will read Genie One's answer: cancel its turn at the next poll
                    ours.set_exception(err)
                else:
                    ours.set_result(result)
                genie_thread.join()
                # the children tag the trace as Ask's; the parent's tag is the comparison's
                tag_trace(profile, COMPARE_AGENT, trace_user())
                parent.set_outputs({"genie": _attributes(genie[0])} if genie else {})
        except Exception:
            log.exception("Ask comparison: the background thread failed")
            if not trace.done():
                trace.set_result(None)
            if not ours.done():
                ours.set_exception(RuntimeError("the comparison could not start"))
        finally:
            # published after the parent span has ended and its trace has been written (the export is asynchronous;
            # a vote sent right after Genie One's side appears found no trace, CAU-2219), so a vote on it finds it
            _flush_traces()
            self.answers.finish(
                run,
                genie[0]
                if genie
                else self._genie_side(profile, GenieOneReply(status="failed", reason="Genie One's side did not run.")),
            )

    def _book_desk(
        self, profile: ProfileKey, question: str, context: PageContext | None = None
    ) -> tuple[GenieAnswer, ComparedSide]:
        with mlflow.start_span(name="book_desk_answer", span_type=SpanType.CHAIN) as span:
            started = time.monotonic()
            answer = self.ask_service.ask(profile, question, context)
            seconds = round(time.monotonic() - started, 2)
            # a replayed answer (the laptop's ASK_REPLAY, CAU-2219) shows the time it took when it was recorded live
            recorded = (
                self.ask_service.recorded_seconds(profile, question, context)
                if isinstance(self.ask_service, RecordedTimes)
                else None
            )
            catalog = self.catalogs[profile]
            side = ComparedSide(
                answerer="book_desk",
                status="answered",
                reason=None,
                summary=answer.summary,
                sql=answer.sql,
                rows=answer.rows,
                seconds=recorded if recorded is not None else seconds,
                number_guard=number_guard(answer.summary, [answer.rows], context_line(context) if context else None),
                # our SQL is unqualified and runs in the bank's catalog (bookdesk/data/warehouse_query_service.py)
                catalog_check=catalog_check([answer.sql] if answer.sql else [], catalog, default_catalog=catalog),
                recorded=recorded is not None,
            )
            span.set_attributes(_attributes(side))
            return answer, side

    def _genie(
        self,
        profile: ProfileKey,
        question: str,
        settings: GenieOneSettings,
        run: GenieRun,
        context: PageContext | None = None,
    ) -> ComparedSide:
        with mlflow.start_span(name="genie_one_answer", span_type=SpanType.TOOL) as span:
            asked = settings.question_for_genie(question, context_line(context) if context else None)
            span.set_inputs({"question": question, "genie_mode": settings.mode, "asked": asked})
            reply = self.genie_one.ask(asked, user_token.get(), run.withdrawn)
            side = self._genie_side(profile, reply, context_line(context) if context else None)
            span.set_attributes(_attributes(side))
            if reply.conversation_id:
                span.set_attribute("genie_conversation_id", reply.conversation_id)
            return side

    def _genie_side(self, profile: ProfileKey, reply: GenieOneReply, page: str | None = None) -> ComparedSide:
        return ComparedSide(
            answerer="genie_one",
            status=reply.status,
            reason=reply.reason,
            summary=reply.summary,
            sql=reply.sql,
            rows=reply.rows,
            seconds=reply.seconds,
            # against every query's rows the turn ran and every table its answer prints: Genie One's own rows
            number_guard=number_guard(reply.summary, reply.evidence, page),
            catalog_check=catalog_check(reply.sqls, self.catalogs[profile]),
            deep_link=reply.deep_link,
            recorded=reply.recorded,
            answer_sql_missing=bool(reply.not_returned),
        )


def _flush_traces() -> None:
    """Waits for the traces still being exported; a failure to flush costs a late vote, never the answer."""
    try:
        mlflow.flush_trace_async_logging()
    except Exception as err:  # fallback by design: the answer is shown whether or not its trace is written yet
        log.warning("Ask comparison: the trace could not be flushed: %s", err)


def record_vote(trace_id: str, choice: VoteChoice, user: str | None, bank: ProfileKey) -> None:
    """The user's vote as MLflow feedback on the comparison's trace, the user as its HUMAN source."""
    mlflow.log_feedback(
        trace_id=trace_id,
        name=VOTE_NAME,
        value=choice,
        source=AssessmentSource(source_type=AssessmentSourceType.HUMAN, source_id=user or "unknown user"),
        metadata={"bank": bank},
    )
