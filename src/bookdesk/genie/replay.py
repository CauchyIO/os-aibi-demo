"""
Recorded Ask answers, for the laptop only (CAU-2215): `ASK_REPLAY=<dir>` wraps the app's Ask so that a question
matching a recording of the bank, with the same question and the same page (the context's path, or none), replays
the recorded model turns over the real query service; the answer then names its model as "<model>, replayed". Any
other question goes to the app's own Ask. The screenshot run uses it to show a recorded answer without a model or a
cost; a demo can be rehearsed with it. Refused inside Databricks Apps (`DATABRICKS_APP_PORT` set), where only a real
model answers, as the dashboard team's `DASHBOARD_TEAM_REPLAY` is.

A recording is the JSON `python -m bookdesk.genie --record` writes (`kind` `ask`): the bank, the question, the page
context, the model, each model turn (the dashboard team's turn format, `complete_json` for the SQL and `complete`
for the summary), every statement with its rows, and the answer as it came back.

The comparison's replay (CAU-2219): a recording made with `--compare` also holds both sides as the engine compared
them live on acc, Genie One's every query and its rows, and the exact text Genie One was asked. `ReplayGenieOne` stands
in for the Genie One client: the recorded question, sent with the recorded preamble, returns Genie One's recorded side
after a short pause, with its recorded seconds and a reason that says it is a replay; anything else goes to the real
client. Our side then reports its recorded seconds too (`ReplayGenie.recorded_seconds`), so both times on screen are
the live ones. `ASK_REPLAY` takes several folders separated by `os.pathsep`.
"""

from __future__ import annotations

import json
import logging
import os
import threading
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from bookdesk.agents.dashboard_team.replay import ReplayModel, normalise
from bookdesk.api_types import GenieAnswer, PageContext
from bookdesk.genie.genie_one import WITHDRAWN, GenieOneAsker, GenieOneReply
from bookdesk.genie.genie_service import GenieService
from bookdesk.profiles import ProfileKey

log = logging.getLogger(__name__)

ASK_REPLAY_ENV = "ASK_REPLAY"
RECORDING_KIND = "ask"
# the longest a replayed Genie One side waits before it answers: long enough to show it thinking, short for a rehearsal
GENIE_REPLAY_PAUSE_S = 6.0


@dataclass
class AskRecording:
    bank: str
    question: str
    context: PageContext | None
    model: str
    turns: list[dict[str, Any]]
    statements: list[dict[str, Any]] = field(default_factory=list)
    answer: dict[str, Any] = field(default_factory=dict)
    # `--compare` (CAU-2219): both sides as compared live, Genie One's queries and rows, the text it was asked
    comparison: dict[str, Any] | None = None
    recorded_at: str | None = None
    path: Path | None = None

    @classmethod
    def load(cls, path: Path) -> AskRecording:
        data = json.loads(path.read_text(encoding="utf-8"))
        context = data.get("context")
        return cls(
            bank=str(data["bank"]),
            question=str(data["question"]),
            context=PageContext.model_validate(context) if context else None,
            model=str(data.get("model", "model")),
            turns=list(data["turns"]),
            statements=list(data.get("statements", [])),
            answer=dict(data.get("answer", {})),
            comparison=dict(data["comparison"]) if isinstance(data.get("comparison"), dict) else None,
            recorded_at=str(data["recorded_at"]) if data.get("recorded_at") else None,
            path=path,
        )

    def matches(self, bank: str, question: str, context: PageContext | None) -> bool:
        """The same bank, question and page: a replay is true only to the page it was recorded on."""
        page = context.path if context else None
        recorded = self.context.path if self.context else None
        return self.bank == bank and normalise(self.question) == normalise(question) and page == recorded


def _folders(directory: Path | Sequence[Path]) -> list[Path]:
    return [directory] if isinstance(directory, Path) else list(directory)


def ask_recordings(directory: Path | Sequence[Path]) -> list[AskRecording]:
    """Every Ask recording in the folders and their subfolders; other JSON files (the team's) are skipped."""
    found: list[AskRecording] = []
    for path in sorted(p for folder in _folders(directory) for p in folder.rglob("*.json")):
        try:
            kind = json.loads(path.read_text(encoding="utf-8")).get("kind")
        except (OSError, ValueError, AttributeError):
            continue
        if kind == RECORDING_KIND:
            found.append(AskRecording.load(path))
    return found


def recording_json(
    *,
    bank: str,
    question: str,
    context: PageContext | None,
    model: str,
    recorded_at: str,
    turns: list[dict[str, Any]],
    statements: list[dict[str, Any]],
    answer: GenieAnswer,
    comparison: dict[str, Any] | None = None,
) -> str:
    """The file `python -m bookdesk.genie --record` writes, in the shape `AskRecording.load` reads."""
    compared = {"comparison": comparison} if comparison is not None else {}
    return json.dumps(
        {
            "kind": RECORDING_KIND,
            "bank": bank,
            "question": question,
            "context": context.model_dump(by_alias=True, exclude_none=True) if context else None,
            "model": model,
            "recorded_at": recorded_at,
            "outcome": "answer",
            "turns": turns,
            "statements": statements,
            "answer": answer.model_dump(by_alias=True),
            **compared,
        },
        ensure_ascii=False,
        indent=1,
        default=str,
    )


class ReplayGenie:
    """The app's Ask in replay mode: a recorded question replays its model turns through `make_genie`, which builds
    the app's `ModelGenie` over the replaying model and the real data; every other question goes to `inner`."""

    def __init__(
        self,
        directory: Path | Sequence[Path],
        inner: GenieService,
        make_genie: Callable[[ReplayModel], GenieService],
        pause: float = 1.0,
    ) -> None:
        self.directory = directory
        self.inner = inner
        self.make_genie = make_genie
        self.pause = pause

    def suggestions(self, profile: ProfileKey) -> list[str]:
        return self.inner.suggestions(profile)

    def find(self, profile: str, question: str, context: PageContext | None) -> AskRecording | None:
        return next((r for r in ask_recordings(self.directory) if r.matches(profile, question, context)), None)

    def recorded_seconds(self, profile: ProfileKey, question: str, context: PageContext | None) -> float | None:
        """Our side's seconds when the comparison was recorded live (CAU-2219); None for any other question."""
        found = self.find(profile, question, context)
        book_desk = (found.comparison or {}).get("bookDesk") if found else None
        seconds = book_desk.get("seconds") if isinstance(book_desk, dict) else None
        return float(seconds) if isinstance(seconds, int | float) else None

    def ask(self, profile: ProfileKey, question: str, context: PageContext | None = None) -> GenieAnswer:
        found = self.find(profile, question, context)
        if found is None:
            return self.inner.ask(profile, question, context)
        model = ReplayModel(found.turns, model=f"{found.model}, replayed", pause=self.pause)
        return self.make_genie(model).ask(profile, question, context)


def replay_genie(
    genie: GenieService, make_genie: Callable[[ReplayModel], GenieService], env: Mapping[str, str]
) -> GenieService:
    """The app's Ask, wrapped in the replay when `ASK_REPLAY` names a folder on the laptop; as it is otherwise."""
    folder = env.get(ASK_REPLAY_ENV)
    if not folder:
        return genie
    if env.get("DATABRICKS_APP_PORT"):
        log.warning("%s is ignored inside Databricks Apps: only a real model answers there", ASK_REPLAY_ENV)
        return genie
    log.warning("Ask replays the recordings in %s for their questions: no model is called for them", folder)
    return ReplayGenie(replay_folders(folder), genie, make_genie)


def replay_folders(value: str) -> list[Path]:
    """`ASK_REPLAY`'s folders: one, or several separated by `os.pathsep`."""
    return [Path(part) for part in value.split(os.pathsep) if part.strip()]


class ReplayGenieOne:
    """Genie One in the comparison's replay (CAU-2219): a recorded question, sent with its recording's preamble, returns
    the side recorded live on acc; any other question goes to `inner`, the real client."""

    def __init__(
        self, directory: Path | Sequence[Path], inner: GenieOneAsker, pause: float = GENIE_REPLAY_PAUSE_S
    ) -> None:
        self.directory = directory
        self.inner = inner
        self.pause = pause

    def find(self, asked: str) -> AskRecording | None:
        """The recording whose question is the last line of what Genie One is asked, sent with the recording's preamble
        (which names the bank) from the recording's page (its title in the context's line), as `AskRecording.matches`
        does for our side."""
        lines = asked.strip().splitlines()
        last = normalise(lines[-1]) if lines else ""
        for r in ask_recordings(self.directory):
            if not r.comparison or normalise(r.question) != last:
                continue
            preamble = r.comparison.get("preamble")
            # the page it was recorded on: its title is in the context's line (bookdesk/genie/context.py)
            page = f'"{r.context.title}"' if r.context else None
            if (not preamble or asked.startswith(str(preamble))) and (page is None or page in asked):
                return r
        return None

    def ask(self, question: str, token: str | None, withdrawn: threading.Event | None = None) -> GenieOneReply:
        found = self.find(question)
        side = (found.comparison or {}).get("genie") if found else None
        if found is None or not isinstance(side, dict):
            return self.inner.ask(question, token, withdrawn)
        recorded = found.comparison or {}
        seconds = float(side.get("seconds") or 0.0)
        if (withdrawn or threading.Event()).wait(min(self.pause, seconds)):
            return GenieOneReply(status="failed", reason=WITHDRAWN)
        when = (found.recorded_at or "")[:10] or "an earlier day"
        note = f"Replayed from Genie's answer recorded live on Databricks on {when}, as the user who recorded it."
        reason = side.get("reason")
        return GenieOneReply(
            status=side["status"],
            reason=f"{note} {reason}" if reason else note,
            summary=str(side.get("summary") or ""),
            sqls=[str(q) for q in recorded.get("sqls") or []],
            row_sets=[list(rows) for rows in recorded.get("rowSets") or []],
            answer_tables=[list(rows) for rows in recorded.get("answerTables") or []],
            not_returned=[str(r) for r in recorded.get("notReturned") or []],
            seconds=seconds,
            deep_link=side.get("deepLink") if isinstance(side.get("deepLink"), str) else None,
            conversation_id=recorded.get("conversationId"),
            recorded=True,
        )


def replay_genie_one(client: GenieOneAsker, env: Mapping[str, str]) -> GenieOneAsker:
    """The Genie One client, wrapped in the comparison's replay when `ASK_REPLAY` names folders on the laptop."""
    folder = env.get(ASK_REPLAY_ENV)
    if not folder:
        return client
    if env.get("DATABRICKS_APP_PORT"):
        log.warning("%s is ignored inside Databricks Apps: Genie One answers live there", ASK_REPLAY_ENV)
        return client
    return ReplayGenieOne(replay_folders(folder), client)
