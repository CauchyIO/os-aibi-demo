"""Curated questions: keyword matching over the bank's scripted list (its `ask.py`), honest about being local."""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass

from bookdesk.agents.types import AgentFormat
from bookdesk.api_types import GenieAnswer, PageContext, Row
from bookdesk.data import QueryService
from bookdesk.genie.steps import emit
from bookdesk.profiles import ProfileKey


@dataclass(frozen=True)
class CuratedQuestion:
    """A scripted question. Its summary states figures the SQL aggregates over the whole set the question names
    (a window or a sum over a result without LIMIT), never `len(rows)`, formatted in the bank's locale through
    `bookdesk.agents.types.make_format`; a list cut by a LIMIT says "the top N of M" (CAU-2221)."""

    question: str
    keywords: list[str]
    sql: str
    summarise: Callable[[list[Row]], str]


# Without a model only the prepared questions answer; the reply says so in one line (CAU-2213, Victor 2026-10-20).
NO_MATCH = "No model is configured on this server, so only the prepared questions below can be answered."


def top_of(limit: int, total: float, fmt: AgentFormat) -> str:
    """What a list cut by `LIMIT limit` shows of the `total` rows the SQL counted: "the top 20 of 187", or "all 5"."""
    if total <= limit:
        return f"all {fmt.int(total)}"
    return f"the top {fmt.int(limit)} of {fmt.int(total)}"


def tokens(text: str) -> list[str]:
    return [t for t in re.sub(r"[^a-z0-9\- ]", " ", text.lower()).split() if len(t) > 1]


def match_question(questions: Sequence[CuratedQuestion], question: str) -> tuple[CuratedQuestion, float] | None:
    qt = set(tokens(question))
    best: tuple[CuratedQuestion, float] | None = None
    for entry in questions:
        hits = sum(1 for k in entry.keywords if k in qt)
        score = hits / len(entry.keywords)
        if best is None or score > best[1]:
            best = (entry, score)
    return best if best and best[1] >= 0.3 else None


class CuratedGenie:
    def __init__(self, service: QueryService, questions: Mapping[ProfileKey, Sequence[CuratedQuestion]]) -> None:
        self.service = service
        # each bank's scripted list, from its app folder's ask.py (bookdesk/banks.py)
        self.questions = questions

    def for_bank(self, profile: ProfileKey) -> Sequence[CuratedQuestion]:
        return self.questions.get(profile, ())

    def suggestions(self, profile: ProfileKey) -> list[str]:
        return [q.question for q in self.for_bank(profile)]

    def ask(self, profile: ProfileKey, question: str, context: PageContext | None = None) -> GenieAnswer:
        # the page's context is for a model's prompt; keyword matching has no use for it (CAU-2215)
        match = match_question(self.for_bank(profile), question)
        if match is None:
            return GenieAnswer(
                question=question,
                sql="",
                summary=NO_MATCH,
                rows=[],
                provider="curated-local",
                model=None,
                note=None,
                matched_question=None,
                suggestions=self.suggestions(profile),
            )
        entry = match[0]
        # the panel's steps (CAU-2224): the saved SQL, then its rows; the summary is the rule's, in the answer
        emit("sql", sql=entry.sql, note=None)
        emit("running")
        rows = self.service.run_sql(profile, entry.sql)
        emit("rows", rows=rows, row_count=len(rows))
        return GenieAnswer(
            question=question,
            sql=entry.sql,
            summary=entry.summarise(rows),
            rows=rows,
            provider="curated-local",
            model=None,
            note=None,
            matched_question=entry.question,
            suggestions=[],
        )


def curated_examples(questions: Sequence[CuratedQuestion]) -> list[tuple[str, str]]:
    """The scripted questions with their SQL, as worked examples for the model-backed Ask."""
    return [(q.question, q.sql) for q in questions]
