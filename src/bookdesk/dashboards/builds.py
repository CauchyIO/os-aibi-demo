"""
Builds in the background (CAU-2184). A team build can take longer than the Databricks Apps proxy lets a
request live (120 s, not configurable: `docs/research/databricks-apps-node.md`), so a build is started
by one request and read by the next ones: `BuildRunner.start` writes the build's row, runs the builder in
a thread of its own with the request's context (the signed-in user and the on-behalf-of token, so the
tiles still run as that user) and returns at once; every status line the builder emits is written to the
build's events. The outcome lands in the conversation as before (a proposal, a clarification or a
refusal, or since CAU-2210 a chat answer, which ends the build as succeeded), so the page and the trace tell
the same story. Only the builder's own refusals (`NoBuildError`,
`BuildError`) reach the browser in words; any other exception is logged and the user reads a plain line.

The cap on builds at once counts this app's live build threads beside the running rows, so a cancelled build
whose thread is still finishing its tool call is counted until it stops (CAU-2203, OA-154); a build is claimed
(`claim`) before the conversation takes the user's message, and only then launched (`launch`).
"""

from __future__ import annotations

import contextvars
import logging
import threading
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

from bookdesk.agents.senior.loop import BuildError
from bookdesk.dashboards.builder import (
    Answer,
    AnyDashboardBuilder,
    BuildCancelledError,
    BuildEvent,
    BuildResult,
    ChatAnswer,
    Clarification,
    call_build,
)
from bookdesk.dashboards.fixture_builder import NoBuildError
from bookdesk.dashboards.spec import DashboardSpec
from bookdesk.state.build_store import BuildAlreadyRunningError, BuildRow, BuildStore
from bookdesk.state.dashboard_store import DashboardStore

log = logging.getLogger(__name__)

FAILED_TEXT = "The builder failed before it could propose a dashboard; the app's log has the error. Try again."
MAX_RUNNING = 4  # builds running at once in this app, so a burst of clicks cannot spend the model budget


class TooManyBuildsError(Exception):
    pass


__all__ = ["BuildAlreadyRunningError", "BuildRunner", "Outcome", "TooManyBuildsError", "outcome_of"]


@dataclass(frozen=True)
class Outcome:
    """What a build ended with, as the conversation keeps it."""

    content: dict[str, Any]  # the assistant message
    status: str  # the build row's end: succeeded, clarifying or failed
    error: str | None = None


def outcome_of(
    bank: str,
    run: Callable[[], BuildResult | Clarification | ChatAnswer],
    build_id: str | None = None,
) -> Outcome:
    """Runs the builder and turns whatever it ends with into the conversation's message; never raises but cancel."""
    try:
        result = run()
    except BuildCancelledError:
        raise
    except NoBuildError as refused:
        # a refusal is an answer: the conversation holds it and names what can be built
        return Outcome(
            {"kind": "refusal", "text": str(refused), "suggestions": refused.suggestions}, "failed", str(refused)
        )
    except Exception as err:
        # a BuildError is the builder's own refusal, worded for the user; anything else stays in the log
        text = whole_sentences(str(err), 900) if isinstance(err, BuildError) else FAILED_TEXT
        if not isinstance(err, BuildError):
            log.exception("dashboard build failed")
        return Outcome({"kind": "refusal", "text": text}, "failed", text)
    if isinstance(result, Clarification):
        return Outcome(
            {
                "kind": "clarification",
                "note": result.note,
                "questions": [q.model_dump(mode="json") for q in result.questions],
                "cost": result.cost.model_dump(mode="json"),
                "agents": [a.model_dump(mode="json") for a in result.agents],
                "build_id": build_id,
            },
            "clarifying",
        )
    if isinstance(result, ChatAnswer):
        # a small question answered in the chat by Ask (CAU-2210): the build succeeded, its result is the answer
        return Outcome(
            {
                "kind": "answer",
                "answer": result.answer.model_dump(mode="json", by_alias=True),
                "reason": result.reason,
                "note": result.note,
                "cost": result.cost.model_dump(mode="json"),
                "agents": [a.model_dump(mode="json") for a in result.agents],
                "build_id": build_id,
            },
            "succeeded",
        )
    if result.spec.profile != bank:
        text = "The builder wrote a dashboard for another bank's app; nothing is proposed."
        return Outcome({"kind": "refusal", "text": text}, "failed", text)
    return Outcome(
        {
            "kind": "proposal",
            "note": result.note,
            "cost": result.cost.model_dump(mode="json"),
            "spec": result.spec.model_dump(mode="json"),
            "review": result.review.model_dump(mode="json") if result.review else None,
            "rounds": result.rounds,
            "agents": [a.model_dump(mode="json") for a in result.agents],
            "build_id": build_id,
        },
        "succeeded",
    )


def whole_sentences(text: str, limit: int) -> str:
    """The text up to `limit` characters, cut after its last whole sentence, never mid-sentence (CAU-2203)."""
    if len(text) <= limit:
        return text
    cut = text[:limit]
    end = cut.rfind(". ")
    if end <= 0:
        end = cut.rfind(": ")
    return (cut[: end + 1] if end > 0 else cut.rsplit(" ", 1)[0]).rstrip(":") + " …"


class BuildRunner:
    """Starts builds in threads and keeps their rows and lines in `BuildStore`."""

    def __init__(
        self,
        builds: BuildStore,
        dashboards: DashboardStore,
        builder: Callable[[], AnyDashboardBuilder],
        max_running: int = MAX_RUNNING,
        spawn: Callable[[Callable[[], None], str], None] | None = None,
    ) -> None:
        self.builds = builds
        self.dashboards = dashboards
        self.builder = builder
        self.max_running = max_running
        self._spawn = spawn or _thread
        self._lock = threading.Lock()  # the capacity check and the claim, one start at a time in this app
        self._live: set[str] = set()  # builds whose thread runs in this process, cancelled or not

    def live(self) -> int:
        with self._lock:
            return len(self._live)

    def _running(self) -> int:
        return max(self.builds.running_count(), len(self._live))

    def ensure_capacity(self) -> None:
        """Refuses before anything is written when the app already runs as many builds as it allows."""
        if self._running() >= self.max_running:
            raise TooManyBuildsError(f"{self.max_running} builds are running in this app; try again in a minute")

    def claim(self, bank: str, owner: str, conversation_id: str, dashboard_id: str | None) -> BuildRow:
        """The build's row, written once capacity allows; `BuildAlreadyRunningError` when the conversation runs one."""
        with self._lock:
            self.ensure_capacity()
            row = self.builds.start(bank, owner, conversation_id, dashboard_id)
            self._live.add(row.build_id)
            return row

    def release(self, row: BuildRow, error: str) -> None:
        """A claimed build that will not launch (the conversation could not take the message): ended as failed."""
        self.builds.finish(row.build_id, "failed", error)
        with self._lock:
            self._live.discard(row.build_id)

    def launch(
        self,
        row: BuildRow,
        *,
        owner: str,
        question: str,
        previous: DashboardSpec | None,
        answers: Sequence[Answer],
        may_ask: bool,
        allow_answer: bool = True,
    ) -> None:
        builder = self.builder()
        context = contextvars.copy_context()  # the identity and the on-behalf-of token of the request

        def work() -> None:
            try:
                context.run(self._work, row, builder, owner, question, previous, list(answers), may_ask, allow_answer)
            finally:
                with self._lock:
                    self._live.discard(row.build_id)

        self._spawn(work, f"dashboard-build-{row.build_id[:8]}")

    def start(
        self,
        *,
        bank: str,
        owner: str,
        conversation_id: str,
        dashboard_id: str | None,
        question: str,
        previous: DashboardSpec | None,
        answers: Sequence[Answer],
        may_ask: bool,
        allow_answer: bool = True,
    ) -> BuildRow:
        """Claims and launches at once (a caller with nothing to write between the two)."""
        row = self.claim(bank, owner, conversation_id, dashboard_id)
        self.launch(
            row,
            owner=owner,
            question=question,
            previous=previous,
            answers=answers,
            may_ask=may_ask,
            allow_answer=allow_answer,
        )
        return row

    def _work(
        self,
        row: BuildRow,
        builder: AnyDashboardBuilder,
        owner: str,
        question: str,
        previous: DashboardSpec | None,
        answers: list[Answer],
        may_ask: bool,
        allow_answer: bool = True,
    ) -> None:
        build_id = row.build_id

        def progress(event: BuildEvent) -> None:
            cost = event.spent.model_dump(mode="json") if event.spent else {}
            self.builds.add_event(build_id, event.agent, event.round, event.kind, event.text, cost)

        def cancelled() -> bool:
            return self.builds.is_cancelled(build_id)

        try:
            outcome = outcome_of(
                row.profile,
                lambda: call_build(
                    builder,
                    bank=row.profile,
                    owner=owner,
                    question=question,
                    previous=previous,
                    answers=answers,
                    may_ask=may_ask,
                    progress=progress,
                    cancelled=cancelled,
                    allow_answer=allow_answer,
                ),
                build_id,
            )
        except BuildCancelledError:
            self.builds.finish(build_id, "cancelled", None)
            return
        except Exception:  # the progress sink itself failed (the state is unreachable): keep what can be kept
            log.exception("dashboard build %s could not record its progress", build_id)
            if self.builds.finish(build_id, "failed", FAILED_TEXT):
                self._refuse(row, owner, FAILED_TEXT)
            return
        cost = outcome.content.get("cost")
        if self.builds.finish(build_id, outcome.status, outcome.error, cost):  # type: ignore[arg-type]
            self.dashboards.add_message(
                row.profile, row.conversation_id, "assistant", outcome.content, row.dashboard_id, owner
            )

    def _refuse(self, row: BuildRow, owner: str, text: str) -> None:
        try:
            self.dashboards.add_message(
                row.profile,
                row.conversation_id,
                "assistant",
                {"kind": "refusal", "text": text},
                row.dashboard_id,
                owner,
            )
        except Exception:  # the state is unreachable: the build's row says failed, the log has the rest
            log.exception("dashboard build %s could not record its failure", row.build_id)


def _thread(work: Callable[[], None], name: str) -> None:
    threading.Thread(target=work, name=name, daemon=True).start()
