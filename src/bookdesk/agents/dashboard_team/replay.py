"""
Recorded team builds, for the laptop only: `DASHBOARD_TEAM_REPLAY=<dir>` makes the app's builder the
team over a model that replays the turns of the recorded conversation whose question matches, with a
pause per turn, while every query still runs on the real data. The screenshot run uses it to show the
clarification, the running timeline, a send-back and the final state without a model or a cost; a demo
can be rehearsed with it. Refused inside Databricks Apps (`DATABRICKS_APP_PORT` set), where only a real
model builds.

A recording is the JSON `record_build` writes (and the tests replay): the question, the answers when the
build replied to questions, and each model turn's tool calls and token counts, labelled with the agent. Since
CAU-2210 a turn may also be a plain completion (`kind` `complete` or `complete_json`, Ask's SQL and summary), so a
chat answer replays too. A recording's `outcome` says what it holds: a whole build (`succeeded`, `failed: ...`),
a chat answer (`answer`), or only the interpreter's brief (`read`, the routing recordings); recordings are read
from subfolders too, and only whole builds are offered as suggestions or replayed as builds.
"""

from __future__ import annotations

import json
import re
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel

from bookdesk.model.model_service import ModelRequest, ModelResponse, StructuredResponse
from bookdesk.model.tool_use import ToolCall, ToolModel, ToolRequest, ToolTurn

REPLAY_ENV = "DASHBOARD_TEAM_REPLAY"
TOOL_AGENTS = {
    "write_brief": "interpreter",
    "ask_questions": "interpreter",
    "run_query": "sql_engineer",
    "run_sql": "sql_engineer",
    "submit_queries": "sql_engineer",
    "submit_design": "designer",
    "submit_review": "reviewer",
}


class ReplayError(Exception):
    pass


def turn_from(recorded: Mapping[str, Any], index: int) -> ToolTurn:
    calls = [
        ToolCall(id=f"toolu_r{index}_{i}", name=c["name"], input=dict(c["input"]))
        for i, c in enumerate(recorded["calls"])
    ]
    return ToolTurn(
        content=[{"type": "tool_use", "id": c.id, "name": c.name, "input": c.input} for c in calls],
        text="",
        calls=calls,
        stop_reason="tool_use" if calls else "end_turn",
        input_tokens=int(recorded.get("input_tokens", 0)),
        output_tokens=int(recorded.get("output_tokens", 0)),
    )


def normalise(question: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", question.lower()).strip()


@dataclass
class Recording:
    bank: str
    question: str
    turns: list[dict[str, Any]]
    answers: list[dict[str, str]] = field(default_factory=list)
    model: str = "model"
    outcome: str = "succeeded"

    @property
    def builds(self) -> bool:
        """A whole team build (or its questions), as against a chat answer or a brief alone."""
        return self.outcome not in ("answer", "read")

    @classmethod
    def load(cls, path: Path) -> Recording:
        data = json.loads(path.read_text(encoding="utf-8"))
        return cls(
            bank=data["bank"],
            question=data["question"],
            turns=list(data["turns"]),
            answers=list(data.get("answers", [])),
            model=str(data.get("model", "model")),
            outcome=str(data.get("outcome", "succeeded")),
        )


class ReplayModel:
    """A `ToolModel` that hands back recorded turns in order; `pause` seconds before each, as a model takes."""

    provider: Literal["anthropic"] = "anthropic"

    def __init__(
        self,
        turns: list[dict[str, Any]],
        model: str = "replay",
        pause: float = 0.0,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.model = model
        self._turns = list(turns)
        self._index = 0
        self.pause = pause
        self._sleep = sleep
        self.requests: list[ToolRequest] = []

    def _next(self, kind: str) -> dict[str, Any]:
        if self._index >= len(self._turns):
            raise ReplayError("The recorded conversation has no more turns")
        recorded = self._turns[self._index]
        if recorded.get("kind", "converse") != kind:
            raise ReplayError(f"The recording has a {recorded.get('kind', 'converse')} turn here, not {kind}")
        if self.pause:
            self._sleep(self.pause)
        self._index += 1
        return recorded

    @property
    def done(self) -> bool:
        return self._index >= len(self._turns)

    def converse(self, req: ToolRequest) -> ToolTurn:
        self.requests.append(req)
        recorded = self._next("converse")
        return turn_from(recorded, self._index)

    # the ModelService half: Ask's SQL and summary of a chat answer (CAU-2210)
    def complete(self, req: ModelRequest) -> ModelResponse:
        recorded = self._next("complete")
        return ModelResponse(
            text=str(recorded["text"]),
            input_tokens=int(recorded.get("input_tokens", 0)),
            output_tokens=int(recorded.get("output_tokens", 0)),
        )

    def complete_json(self, req: ModelRequest, schema: type[Any]) -> StructuredResponse[Any]:
        recorded = self._next("complete_json")
        value: BaseModel = schema.model_validate(recorded["value"])
        return StructuredResponse(
            value=value,
            input_tokens=int(recorded.get("input_tokens", 0)),
            output_tokens=int(recorded.get("output_tokens", 0)),
        )


class RecordingModel:
    """Wraps a real `ToolModel` and keeps every turn's tool calls and tokens, for `record_build`."""

    def __init__(self, inner: ToolModel) -> None:
        self.inner = inner
        self.turns: list[dict[str, Any]] = []

    @property
    def provider(self) -> Any:
        return self.inner.provider

    @property
    def model(self) -> str:
        return self.inner.model

    def converse(self, req: ToolRequest) -> ToolTurn:
        turn = self.inner.converse(req)
        self.turns.append(
            {
                "agent": next((TOOL_AGENTS[c.name] for c in turn.calls if c.name in TOOL_AGENTS), None),
                "calls": [{"name": c.name, "input": c.input} for c in turn.calls],
                "input_tokens": turn.input_tokens,
                "output_tokens": turn.output_tokens,
            }
        )
        return turn

    def complete(self, req: Any) -> Any:
        out = self.inner.complete(req)  # type: ignore[attr-defined]
        self.turns.append(
            {
                "agent": "ask",
                "kind": "complete",
                "calls": [],
                "text": out.text,
                "input_tokens": out.input_tokens,
                "output_tokens": out.output_tokens,
            }
        )
        return out

    def complete_json(self, req: Any, schema: Any) -> Any:
        out = self.inner.complete_json(req, schema)  # type: ignore[attr-defined]
        self.turns.append(
            {
                "agent": "ask",
                "kind": "complete_json",
                "calls": [],
                "value": out.value.model_dump(mode="json"),
                "input_tokens": out.input_tokens,
                "output_tokens": out.output_tokens,
            }
        )
        return out


class RecordingService:
    """Wraps the query service and keeps every statement with its rows, in order (the team's `--record`, and Ask's
    recorder, bookdesk/genie/__main__.py)."""

    def __init__(self, inner: Any) -> None:
        self.inner = inner
        self.statements: list[dict[str, Any]] = []

    @property
    def source(self) -> Any:
        return self.inner.source

    def _keep(self, entry: dict[str, Any], run: Any) -> list[Any]:
        try:
            rows = run()
        except Exception as err:  # a failed statement is part of the conversation: the agent read its error
            self.statements.append({**entry, "error": f"{type(err).__name__}: {err}"[:500]})
            raise
        self.statements.append({**entry, "rows": rows})
        return list(rows)

    def run_query(self, profile: Any, query_key: str, parameters: dict[str, Any] | None = None) -> list[Any]:
        entry = {"kind": "query", "key": query_key, "parameters": dict(parameters or {})}
        return self._keep(entry, lambda: self.inner.run_query(profile, query_key, parameters))

    def run_sql(self, profile: Any, sql: str, parameters: dict[str, Any] | None = None) -> list[Any]:
        entry = {"kind": "sql", "sql": sql, "parameters": dict(parameters or {})}
        return self._keep(entry, lambda: self.inner.run_sql(profile, sql, parameters))

    def close(self) -> None:
        self.inner.close()


def recordings(directory: Path) -> list[Recording]:
    """Every recording in the folder and its subfolders (the routing recordings of CAU-2210 sit in one)."""
    return [Recording.load(p) for p in sorted(directory.rglob("*.json"))]


class ReplayTeam:
    """
    The app's builder in replay mode: the team (built by `make_team` over a model) with the recording whose
    question and answers match the build, or a refusal for any other question.
    """

    kind = "replay"

    def __init__(self, directory: Path, make_team: Callable[[ReplayModel], Any], pause: float = 2.0) -> None:
        self.directory = directory
        self.make_team = make_team
        self.pause = pause

    def suggestions(self, bank: str) -> list[str]:
        """The recorded questions of the bank, each once, as the page's suggested questions."""
        return list(
            dict.fromkeys(
                r.question[:1].upper() + r.question[1:]
                for r in recordings(self.directory)
                if r.bank == bank and r.builds
            )
        )

    def _find(self, bank: str, question: str, answers: Sequence[Any], allow_answer: bool = True) -> Recording | None:
        """
        The recording of this bank, question and answers: a replay is only true to the answers it recorded. A chat
        answer replays only where the build allows one; a brief alone never replays.
        """
        wanted = normalise(question)
        given = [normalise(str(getattr(a, "answer", ""))) for a in answers]
        for r in recordings(self.directory):
            if (
                r.bank == bank
                and (r.builds or (r.outcome == "answer" and allow_answer))
                and normalise(r.question) == wanted
                and [normalise(a["answer"]) for a in r.answers] == given
            ):
                return r
        return None

    def build(self, **arguments: Any) -> Any:
        from bookdesk.agents.senior.loop import BuildError

        found = self._find(
            str(arguments.get("bank", "")),
            str(arguments.get("question", "")),
            arguments.get("answers") or [],
            bool(arguments.get("allow_answer", True)),
        )
        if found is None:
            raise BuildError(
                "This demo replays recorded builds only: ask one of the recorded questions, and answer the team's "
                "questions with their defaults"
            )
        model = ReplayModel(found.turns, model=f"{found.model}, replayed", pause=self.pause)
        return self.make_team(model).build(**arguments)
