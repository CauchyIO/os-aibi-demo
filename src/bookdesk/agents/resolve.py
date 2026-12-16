"""
Closing a thread when its condition no longer fires (CAU-2195). The agent's own `evaluate` decides:
a subject it does not raise at the run month has cleared. Which threads a run checks, the facts a
resolution's sentence may quote, and the guard that holds it to them live here; the figures come
from each agent's `resolve`, beside its rule.
"""

from __future__ import annotations

from dataclasses import dataclass

from bookdesk.agents.types import ResolutionDraft
from bookdesk.api_types import Finding, FindingResolution
from bookdesk.fmt import format_month
from bookdesk.model.guards import invented_numbers


@dataclass(frozen=True)
class OpenThread:
    thread_key: str
    # the thread's latest finding: the one the resolution is written on
    latest: Finding
    # the thread's resolution after its latest finding, when an earlier run already closed it
    resolution: FindingResolution | None = None
    # the finding that carries that resolution (the latest, unless runs came out of order)
    holder: Finding | None = None


def latest_resolution_month(findings: list[Finding]) -> str:
    """The latest month any finding of a thread was resolved at; "" when none was."""
    return max((f.resolution.as_of_month for f in findings if f.resolution), default="")


def threads_to_check(findings: list[Finding], run_month: str, live: set[str]) -> list[OpenThread]:
    """
    The threads among one agent's open findings that a run at `run_month` checks: the latest finding is
    older than the run and the run did not raise the subject again (`live`, the subjects of the run's
    drafts). An open thread may be resolved; a resolved one is checked again by any later run, so its
    figure stays current and a condition that came back reopens it. A run for an earlier month never
    touches a thread.
    """
    by_subject: dict[str, list[Finding]] = {}
    for f in findings:
        by_subject.setdefault(f.thread_key, []).append(f)
    out: list[OpenThread] = []
    for key, items in by_subject.items():
        items.sort(key=lambda f: ((f.as_of_month or ""), f.detected_at), reverse=True)
        latest = items[0]
        month = latest.as_of_month or ""
        if not month or month >= run_month or key in live:
            continue
        holder = max(
            (f for f in items if f.resolution and f.resolution.as_of_month > month),
            key=lambda f: f.resolution.as_of_month if f.resolution else "",
            default=None,
        )
        if holder is not None and holder.resolution is not None and holder.resolution.as_of_month >= run_month:
            continue  # resolved by this run's month or a later one
        out.append(
            OpenThread(
                thread_key=key,
                latest=latest,
                resolution=holder.resolution if holder else None,
                holder=holder,
            )
        )
    return out


def resolution_facts(draft: ResolutionDraft) -> str:
    """What the sentence may quote: the figure, the rule's figures beside it and the month."""
    lines = [f"{e.label}: {e.value}" for e in [draft.figure, *draft.evidence]]
    lines.append(f"As of: {format_month(draft.as_of_month)}")
    return "\n".join(lines)


def invented_in(draft: ResolutionDraft) -> list[str]:
    """The numbers in the sentence that its facts do not hold; empty when the sentence passes the guard."""
    return invented_numbers(draft.sentence, resolution_facts(draft))
