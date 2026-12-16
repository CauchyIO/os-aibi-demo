"""
CAU-2195: an agent closes a thread its own rule no longer fires on. The story months of each bank, run
in order on one store, resolve the threads in `fixtures/parity/resolutions.json` (written by
`tests/bookdesk/refresh_fixtures.py resolutions`) and leave the live ones open; each `resolve` speaks
exactly where its rule stays silent; the sentence passes the number guard, and a planted figure is
rejected. The end-to-end cases skip when the generated data is absent.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

import pytest

from bookdesk.agents import AgentRunner, BookDeskAgent
from bookdesk.agents.resolve import invented_in, latest_resolution_month, resolution_facts, threads_to_check
from bookdesk.agents.types import AgentDefinition, FindingDraft, ResolutionDraft, evidence
from bookdesk.api_types import Finding, FindingResolution
from bookdesk.app import create_context
from bookdesk.model.guards import invented_numbers
from bookdesk.state import SqlFindingsStore

pytestmark = pytest.mark.unit

RUNS = [
    ("cauchy", "2026-01"),
    ("cauchy", "2026-06"),
    ("cauchy", "2026-09"),
]


def finding(fid: str, month: str, thread: str = "x", **over: Any) -> Finding:
    return Finding(
        finding_id=fid,
        profile="cauchy",
        agent_key="a",
        agent_name="A",
        severity="act",
        title=f"T {fid}",
        explanation="e",
        proposal="p",
        evidence=[],
        rows=[],
        query_keys=[],
        detected_at=f"2026-10-20T00:00:00.00{fid[-1]}Z",
        as_of_month=month,
        status="new",
        report_path=None,
        authored_by="rules",
        thread_key=thread,
        **over,
    )


def resolution(month: str, since: str | None = None) -> FindingResolution:
    return FindingResolution(
        since_month=since or month,
        as_of_month=month,
        figure=evidence("Cases", "3"),
        evidence=[],
        sentence="Cleared",
        resolved_at="2026-10-20T00:00:00.000Z",
    )


# ------------------------------------------------------------------------------- which threads
def test_a_run_checks_the_older_threads_it_did_not_raise_and_rechecks_resolved_ones() -> None:
    findings = [
        finding("f1", "2026-01", "old"),
        finding("f2", "2026-06", "live"),
        finding("f3", "2026-01", "done", resolution=resolution("2026-03")),
        finding("f4", "2026-09", "later"),
        finding("f5", "2026-01", "same", resolution=resolution("2026-06")),
    ]
    checked = threads_to_check(findings, "2026-06", live={"live"})
    assert [(t.thread_key, t.latest.finding_id, t.resolution is not None) for t in checked] == [
        ("old", "f1", False),
        ("done", "f3", True),
    ]


def test_a_later_finding_reopens_a_resolved_thread_and_is_the_one_checked() -> None:
    findings = [finding("f1", "2026-01", resolution=resolution("2026-03")), finding("f2", "2026-04")]
    assert latest_resolution_month(findings) == "2026-03"
    checked = threads_to_check(findings, "2026-06", live=set())
    assert [t.latest.finding_id for t in checked] == ["f2"]


# ------------------------------------------------------------------------------------- the guard
def test_the_guard_holds_a_sentence_to_its_figures() -> None:
    clean = ResolutionDraft(
        as_of_month="2026-09",
        figure=evidence("Cases in Sep 2026", "3"),
        sentence="Scam fraud fell to 3 cases in Sep 2026 (2,0 per 1.000 accounts), below the 5 a month",
        evidence=[evidence("Cases per 1.000 open accounts, Sep 2026", "2,0")],
    )
    assert invented_in(clean) == []
    assert "Sep 2026" in resolution_facts(clean)
    planted = ResolutionDraft(
        as_of_month="2026-09",
        figure=evidence("Cases in Sep 2026", "3"),
        sentence="Scam fraud fell to 3 cases in Sep 2026, saving € 41.250",
    )
    assert invented_in(planted) == ["41.250"]


def _stub_runner(tmp_path: Path, sentence: str) -> tuple[AgentRunner, SqlFindingsStore]:
    store = SqlFindingsStore.open_duckdb(tmp_path / "state.duckdb")
    store.insert(finding("f1", "2026-01"))

    def resolve(ctx: Any, key: str, raised: str) -> ResolutionDraft | None:
        if ctx.as_of >= "2026-05":
            return None  # the condition is back
        return ResolutionDraft(as_of_month=ctx.as_of, figure=evidence("Loss in Feb 2026", "€ 1.234"), sentence=sentence)

    agent = AgentDefinition(
        key="a", name="A", purpose="p", schedule="* * * * *", query_keys=[], evaluate=lambda ctx: [], resolve=resolve
    )
    runner = AgentRunner({"cauchy": [agent]}, service=None, store=store, reports_dir=tmp_path)  # type: ignore[arg-type]
    return runner, store


def test_a_planted_invented_figure_is_rejected_and_nothing_is_stored(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    runner, store = _stub_runner(tmp_path, "Loss fell to € 1.234 in Feb 2026, saving € 98.765 a year")
    with caplog.at_level(logging.WARNING):
        result = runner.run("a", "cauchy", "2026-02")
    assert result.error is None
    assert result.resolved == []
    got = store.get("f1")
    assert got is not None and got.resolution is None
    assert "98.765" in caplog.text
    store.close()


def test_a_sentence_within_its_figures_is_stored_on_the_latest_finding(tmp_path: Path) -> None:
    runner, store = _stub_runner(tmp_path, "loss fell to € 1.234 in Feb 2026")
    result = runner.run("a", "cauchy", "2026-02")
    assert [f.finding_id for f in result.resolved] == ["f1"]
    got = store.get("f1")
    assert got is not None and got.resolution is not None
    assert got.resolution.sentence == "Loss fell to € 1.234 in Feb 2026"
    assert got.resolution.as_of_month == "2026-02"
    # a second run of the same month finds the thread resolved and leaves it alone
    assert runner.run("a", "cauchy", "2026-02").resolved == []
    # a later run checks it again: the figures move to that run, the first month stays
    later = runner.run("a", "cauchy", "2026-03").resolved
    assert [(f.resolution.since_month, f.resolution.as_of_month) for f in later if f.resolution] == [
        ("2026-02", "2026-03")
    ]
    # and once the condition is back by the agent's own test, the thread is open again
    assert runner.run("a", "cauchy", "2026-06").resolved == []
    reopened = store.get("f1")
    assert reopened is not None and reopened.resolution is None
    store.close()


# ------------------------------------------------------------------------- the story months
def test_the_story_months_resolve_what_cleared(fixtures_dir: Path, tmp_path: Path, have_data: bool) -> None:
    if not have_data:
        pytest.skip("no generated data under data/out")
    expected = json.loads((fixtures_dir / "parity" / "resolutions.json").read_text(encoding="utf-8"))
    ctx = create_context(state_db=tmp_path / "state.duckdb", reports_dir=tmp_path / "reports")
    try:
        resolved: list[dict[str, Any]] = []
        for profile, month in RUNS:
            for agent in ctx.runner.agents_for(profile):
                result = BookDeskAgent(ctx.runner, agent.key).run(profile, month)
                assert result.error is None, f"{profile} {month} {agent.key}"
                for f in result.resolved:
                    assert f.resolution is not None
                    r = f.resolution.model_dump(by_alias=True, exclude={"resolved_at"})
                    resolved.append(
                        {
                            "profile": profile,
                            "agentKey": agent.key,
                            "threadKey": f.thread_key,
                            "raised": f.as_of_month,
                            **r,
                        }
                    )
        assert resolved == expected["resolved"]
        # every thread left open is one its agent raised at the window end: live, not stale
        for profile, rows in expected["open"].items():
            listed = ctx.store.list(profile, 500)
            open_now = []
            for agent in ctx.runner.agents_for(profile):
                by_subject: dict[str, list[Finding]] = {}
                for f in (x for x in listed if x.agent_key == agent.key and x.status == "new"):
                    by_subject.setdefault(f.thread_key, []).append(f)
                for key, items in by_subject.items():
                    latest = max(items, key=lambda f: f.as_of_month or "")
                    if latest_resolution_month(items) <= (latest.as_of_month or ""):
                        open_now.append([agent.key, key, latest.as_of_month, latest.severity])
            assert open_now == rows, profile
            assert {r[2] for r in rows} == {"2026-09"}, profile
    finally:
        ctx.close()


def _resolutions_of(ctx: Any, runs: list[tuple[str, str]]) -> list[tuple[str, str, str, str]]:
    out = []
    for profile, month in runs:
        for agent in ctx.runner.agents_for(profile):
            for f in BookDeskAgent(ctx.runner, agent.key).run(profile, month).resolved:
                assert f.resolution is not None
                out.append((agent.key, f.thread_key, f.resolution.since_month, f.resolution.as_of_month))
    return out


def test_an_outflow_is_judged_against_the_baseline_it_was_raised_on(tmp_path: Path, have_data: bool) -> None:
    """Treasury review: in Mar 2026 the run's own baseline holds the shock, so the outflow "eases" against
    itself while EUR 3,4 mln. a month still leaves; against the raised baseline it stays open."""
    if not have_data:
        pytest.skip("no generated data under data/out")
    ctx = create_context(state_db=tmp_path / "state.duckdb", reports_dir=tmp_path / "reports")
    try:
        assert _resolutions_of(ctx, [("cauchy", "2026-01"), ("cauchy", "2026-03")]) == []
        assert ("deposit_outflow_watch", "savings", "2026-06", "2026-06") in _resolutions_of(
            ctx, [("cauchy", "2026-06")]
        )
    finally:
        ctx.close()


def test_every_story_resolution_passes_the_guard(fixtures_dir: Path) -> None:
    expected = json.loads((fixtures_dir / "parity" / "resolutions.json").read_text(encoding="utf-8"))
    assert expected["resolved"], "the story months resolve at least one thread"
    for r in expected["resolved"]:
        facts = "\n".join(f"{e['label']}: {e['value']}" for e in [r["figure"], *r["evidence"]])
        assert invented_numbers(r["sentence"], facts) == [], r["sentence"]


def test_resolve_speaks_where_the_rule_falls_silent(tmp_path: Path, have_data: bool) -> None:
    """For every subject an agent raises in a story month, `resolve` gives figures in each later story month
    whose rule is silent on it, and its sentence passes the guard: no thread of the story stays open by a
    gap between the rule and its resolution check."""
    if not have_data:
        pytest.skip("no generated data under data/out")
    ctx = create_context(state_db=tmp_path / "state.duckdb", reports_dir=tmp_path / "reports")
    try:
        for profile in ("cauchy",):
            months = [m for p, m in RUNS if p == profile]
            for agent in ctx.runner.agents_for(profile):
                assert agent.resolve is not None, f"{profile} {agent.key} has no resolution check"
                raised: dict[str, set[str]] = {}
                for month in months:
                    drafts: list[FindingDraft] = agent.evaluate(ctx.runner.context(profile, month))
                    raised[month] = {d.thread_key or agent.key for d in drafts}
                for subject in set().union(*raised.values()):
                    for month in months:
                        earlier = [m for m in months if m < month and subject in raised[m]]
                        if subject in raised[month] or not earlier:
                            continue
                        draft = agent.resolve(ctx.runner.context(profile, month), subject, earlier[-1])
                        where = f"{profile} {month} {agent.key} {subject}"
                        assert draft is not None, where
                        assert draft.as_of_month == month, where
                        assert invented_in(draft) == [], where
    finally:
        ctx.close()


def test_the_fraud_quiet_test_is_the_fraud_rule(tmp_path: Path, have_data: bool) -> None:
    """`_fraud_wave_silent` copies `_fraud_wave`'s test for one month: over the story months and the month
    before each, it is None exactly where the rule raises the family and cohort."""
    if not have_data:
        pytest.skip("no generated data under data/out")
    from bookdesk.agents.registry import _fraud_wave_silent
    from bookdesk.agents.types import months_before

    ctx = create_context(state_db=tmp_path / "state.duckdb", reports_dir=tmp_path / "reports")
    try:
        for profile in ("cauchy",):
            agent = ctx.runner.get("fraud_wave_watch", profile)
            assert agent is not None
            rows = ctx.runner.context(profile, "2026-09").run("fraud_rate_by_cohort")
            subjects = {f"{r['family']}:{r['cohort']}" for r in rows}
            for month in sorted({m for p, m in RUNS if p == profile} | {months_before(m, 1) for p, m in RUNS}):
                raised = {d.thread_key for d in agent.evaluate(ctx.runner.context(profile, month))}
                for subject in subjects:
                    family, cohort = subject.split(":", 1)
                    series = [r for r in rows if r.get("family") == family and r.get("cohort") == cohort]
                    assert (_fraud_wave_silent(series, month) is None) == (subject in raised), (
                        f"{profile} {month} {subject}"
                    )
    finally:
        ctx.close()
