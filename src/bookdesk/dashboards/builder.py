"""
The seam between the dashboard pages (CAU-2163) and the agents that build a dashboard (CAU-2162's
senior analyst, CAU-2184's team of four).

The pages call `DashboardBuilder.build`. With a model the team of four implements it; without one the
fixture-backed builder of the pages does. CAU-2184 extended the seam backward-compatibly: every new
argument has a default and every new field of `BuildResult` too, so a caller or builder of the first
version still works. `build` may now return a `Clarification` (questions instead of a dashboard) when
`may_ask` is true; `progress` receives the status lines the page shows while a build runs, and
`cancelled` is asked between steps, so a background build can be stopped. CAU-2210 added a third outcome,
`ChatAnswer`: a small question answered in the conversation by Ask instead of a dashboard, which a builder
gives only when `allow_answer` is true (the default; false when editing or when the user asks for a dashboard).
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field

from bookdesk.api_types import GenieAnswer
from bookdesk.dashboards.spec import DashboardSpec

AgentName = Literal["interpreter", "sql_engineer", "designer", "reviewer", "builder", "ask"]
# how the page and the status lines name each agent
AGENT_TITLES: dict[str, str] = {
    "interpreter": "Interpreter",
    "sql_engineer": "SQL engineer",
    "designer": "Designer",
    "reviewer": "Reviewer",
    "builder": "Builder",
    "ask": "Ask",
}


class BuildCost(BaseModel):
    """What one build spent, shown to the user against `spec.BUILD_BUDGET`."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    tool_calls: int
    input_tokens: int
    output_tokens: int
    seconds: float


class AgentCost(BaseModel):
    """What one agent of a team spent over every round it ran in."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    agent: AgentName
    runs: int
    tool_calls: int
    input_tokens: int
    output_tokens: int
    seconds: float


class ReviewFinding(BaseModel):
    """One thing the reviewer found, owned by the agent that must fix it."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    key: str  # stable across rounds, so the loop sees the same finding come back
    owner: Literal["interpreter", "sql_engineer", "designer"]
    severity: Literal["blocking", "advisory"]
    text: str  # in plain words, for the owning agent and for the user
    topic: str | None = None  # a few plain words for a status line ("the outflow chart's title"), no ids
    tile_id: str | None = None
    metric: str | None = None
    source: Literal["code", "model"] = "code"


class Review(BaseModel):
    """The reviewer's last verdict on the dashboard that shipped, and why the loop stopped."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    verdict: Literal["passed", "passed_with_advice"]  # no finding left, or only advice
    stopped_by: Literal["pass", "budget", "no_progress"]
    summary: str
    open_findings: list[ReviewFinding] = Field(default_factory=list)
    send_backs: int = 0  # findings routed back to an agent over the whole build


class BuildResult(BaseModel):
    """A proposed dashboard: the specification, a short note on how the question was read, and the cost."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    spec: DashboardSpec
    note: str
    cost: BuildCost
    review: Review | None = None
    rounds: int = 0
    agents: list[AgentCost] = Field(default_factory=list)


class ClarifyingQuestion(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    question: str = Field(min_length=1, max_length=160)
    default: str = Field(min_length=1, max_length=160)  # what the build assumes when the user does not answer


class Clarification(BaseModel):
    """At most three short questions instead of a dashboard, each with the default it would otherwise assume."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    questions: list[ClarifyingQuestion] = Field(min_length=1, max_length=3)
    note: str
    cost: BuildCost
    agents: list[AgentCost] = Field(default_factory=list)


class ChatAnswer(BaseModel):
    """
    A small question answered in the conversation instead of a dashboard (CAU-2210): Ask's answer as Ask gives it
    (its SQL, rows, summary under the number guard, the model's reading), the interpreter's one-line reason for
    answering in the chat, and what the reading cost.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    answer: GenieAnswer
    reason: str
    note: str  # the interpreter's reading of the question
    cost: BuildCost
    agents: list[AgentCost] = Field(default_factory=list)


BuildOutcome = BuildResult | Clarification | ChatAnswer  # what a build ends with


class Answer(BaseModel):
    """A clarifying question and the user's one-line answer (or its default, when the user chose the assumptions)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    question: str = Field(min_length=1, max_length=160)
    answer: str = Field(min_length=1, max_length=300)


class BuildEvent(BaseModel):
    """One status line of a running build, in plain words: what is happening now, never an internal id."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    agent: AgentName
    round: int
    text: str
    kind: Literal["start", "step", "done", "send_back", "review", "warning"] = "step"
    spent: BuildCost | None = None  # the build's total at this line, when the builder counts it


Progress = Callable[[BuildEvent], None]


class BuildCancelledError(Exception):
    """The user cancelled the build; nothing is proposed."""


class DashboardBuilder(Protocol):
    def build(
        self,
        *,
        bank: str,
        owner: str,
        question: str,
        previous: DashboardSpec | None = None,
        answers: Sequence[Answer] = (),
        may_ask: bool = True,
        progress: Progress | None = None,
        cancelled: Callable[[], bool] | None = None,
        allow_answer: bool = True,
    ) -> BuildResult | Clarification | ChatAnswer:
        """Plan and assemble a dashboard for `question`; `previous` is the current specification when editing."""
        ...


class SecondDashboardBuilder(Protocol):
    """A builder written against CAU-2184's version of the seam, before chat answers, which `call_build` still calls."""

    def build(
        self,
        *,
        bank: str,
        owner: str,
        question: str,
        previous: DashboardSpec | None = None,
        answers: Sequence[Answer] = (),
        may_ask: bool = True,
        progress: Progress | None = None,
        cancelled: Callable[[], bool] | None = None,
    ) -> BuildResult | Clarification: ...


class FirstDashboardBuilder(Protocol):
    """A builder written against the first version of the seam (CAU-2162, CAU-2163), which `call_build` still calls."""

    def build(self, *, bank: str, owner: str, question: str, previous: DashboardSpec | None = None) -> BuildResult: ...


AnyDashboardBuilder = DashboardBuilder | SecondDashboardBuilder | FirstDashboardBuilder


def call_build(builder: AnyDashboardBuilder, **arguments: object) -> BuildResult | Clarification | ChatAnswer:
    """
    Calls `builder.build` with the arguments it takes: a builder written against the first version of the
    seam (bank, owner, question, previous) keeps working, and the later arguments reach those that take them.
    """
    import inspect

    try:
        parameters = inspect.signature(builder.build).parameters
    except (TypeError, ValueError):  # no signature to read: pass everything
        return builder.build(**arguments)  # type: ignore[arg-type]
    if any(p.kind is inspect.Parameter.VAR_KEYWORD for p in parameters.values()):
        return builder.build(**arguments)  # type: ignore[arg-type]
    taken = {k: v for k, v in arguments.items() if k in parameters}
    return builder.build(**taken)  # type: ignore[arg-type]
