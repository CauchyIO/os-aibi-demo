"""
An analytical agent: runs on a schedule, reads saved queries, and returns findings that explain
what happened and propose a change. In the app a scheduler in this process runs it; on
Databricks a job runs the same object through its `ResponsesAgent` face.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from bookdesk.api_types import FindingEvidence, Row, Severity
from bookdesk.fmt import format_decimal, format_money, format_money_compact, format_month, format_percent, locale_for
from bookdesk.profiles import Currency, ProfileKey

Int = int  # the class below names a method `int`; the alias keeps the annotations readable


class AgentFormat:
    """Formatters in the bank's own convention, so a finding reads like the pages do."""

    def __init__(self, currency: str) -> None:
        self.currency = currency
        self.locale = locale_for(currency)

    def money(self, value: float) -> str:
        return format_money(value, self.currency)

    def money_compact(self, value: float) -> str:
        """For a finding's title: "$41.4M" and "€ 9,8 mln." from a million up, the amount in full below."""
        return format_money_compact(value, self.currency, self.locale)

    def pct(self, share: float, digits: Int = 1) -> str:
        return format_percent(share, self.locale, digits)

    def int(self, value: float) -> str:
        return format_decimal(value, self.locale, 0, 0)

    def num(self, value: float, digits: Int = 1) -> str:
        """A rate or ratio with fixed decimals, in the bank's digit convention."""
        return format_decimal(value, self.locale, digits, digits)

    def month(self, month: str) -> str:
        return format_month(month)


def make_format(currency: str) -> AgentFormat:
    return AgentFormat(currency)


@dataclass
class AgentContext:
    profile: ProfileKey
    currency: Currency
    fmt: AgentFormat
    # the month the agent evaluates as of (inclusive); defaults to the last month in the data
    as_of: str
    run: Callable[..., list[Row]]


@dataclass
class FindingDraft:
    severity: Severity
    title: str
    explanation: str
    proposal: str
    evidence: list[FindingEvidence]
    rows: list[Row]
    query_keys: list[str]
    as_of_month: str | None
    thread_key: str | None = None


@dataclass
class ResolutionDraft:
    """Why a subject the agent raised earlier no longer fires at `as_of_month`, by the agent's own rule:
    the figure that cleared it, the rule's other figures the sentence quotes, and one sentence that may
    quote no number outside them (the runner's guard, bookdesk/agents/resolve.py)."""

    as_of_month: str
    figure: FindingEvidence
    sentence: str
    evidence: list[FindingEvidence] = field(default_factory=list)


@dataclass
class AgentDefinition:
    key: str
    name: str
    purpose: str
    # cron, documentation locally; the job schedule on Databricks
    schedule: str
    query_keys: list[str]
    evaluate: Callable[[AgentContext], list[FindingDraft]] = field(repr=False)
    # the figures behind a subject `evaluate` no longer raises at `ctx.as_of`, given its thread key and the
    # month of the finding that raised it (the baseline it was judged against); None keeps the thread open:
    # the inbox's "not seen since", or a resolved thread reopened (CAU-2195)
    resolve: Callable[[AgentContext, str, str], ResolutionDraft | None] | None = field(default=None, repr=False)


def n(value: object) -> float | int:
    """`Number(v ?? 0)`, finite or 0; an integer stays an integer so it prints like a JavaScript count."""
    if value is None or value == "":
        return 0
    if isinstance(value, bool):
        return 1 if value else 0
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else 0
    try:
        text = str(value).strip()
        if not text:
            return 0
        as_float = float(text)
    except ValueError:
        return 0
    if not math.isfinite(as_float):
        return 0
    return int(as_float) if as_float.is_integer() and "." not in text and "e" not in text.lower() else as_float


def sentence(s: str) -> str:
    """A finding title starts with a capital, whatever the first word is."""
    return s[:1].upper() + s[1:]


def months_before(month: str, k: int) -> str:
    y, m = (int(p) for p in month.split("-")[:2])
    idx = y * 12 + (m - 1) - k
    return f"{idx // 12}-{idx % 12 + 1:02d}"


def mean(xs: list[float] | list[int] | list[float | int]) -> float:
    return sum(xs) / len(xs) if xs else 0


def trailing(as_of: str, k: int, offset: int = 1) -> list[str]:
    return [months_before(as_of, offset + i) for i in range(k)]


def js_round(x: float) -> int:
    """`Math.round`: halves go up."""
    return math.floor(x + 0.5)


def evidence(label: str, value: Any) -> FindingEvidence:
    return FindingEvidence(label=label, value=str(value))


# product and collateral codes that are acronyms, written in capitals wherever a finding names them ("CD", not "Cd")
ACRONYMS = {"cd", "sba", "heloc", "cre", "atm", "ach"}


def title(s: str) -> str:
    """A code as words for a finding's prose: underscores to spaces, acronyms in capitals (CAU-2189)."""
    return " ".join(w.upper() if w.lower() in ACRONYMS else w for w in s.replace("_", " ").split(" "))


def sum_of(rows: list[Row], key: str) -> float | int:
    total: float | int = 0
    for r in rows:
        total += n(r.get(key))
    return total


def distinct(values: list[str]) -> list[str]:
    return list(dict.fromkeys(values))
