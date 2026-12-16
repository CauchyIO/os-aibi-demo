"""Runs agents against the query service, stores findings, renders the HTML report for each, and
closes the agent's open threads its rule no longer fires on (CAU-2195)."""

from __future__ import annotations

import logging
import time
import uuid
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path

import mlflow

from bookdesk.agents.narrator import Narrator
from bookdesk.agents.report import write_digest_report, write_finding_report
from bookdesk.agents.resolve import invented_in, threads_to_check
from bookdesk.agents.types import AgentContext, AgentDefinition, FindingDraft, make_format, sentence
from bookdesk.api_types import AgentInfo, AgentRunResult, Finding, FindingResolution
from bookdesk.data import QueryService
from bookdesk.profiles import PROFILES, ProfileKey
from bookdesk.state import FindingsStore
from bookdesk.tracing import tag_trace, trace_user

log = logging.getLogger(__name__)


def now_iso() -> str:
    """`new Date().toISOString()`: UTC to the millisecond with a Z."""
    t = datetime.now(UTC)
    return t.strftime("%Y-%m-%dT%H:%M:%S.") + f"{t.microsecond // 1000:03d}Z"


List = list  # the class below names a method `list`


def merge_orders(orders: Sequence[Sequence[str]]) -> List[str]:
    """
    One sequence holding every key once, in which each input keeps its own order: the next key is the
    earliest bank's next key that no bank still expects after a key not yet placed. With several banks'
    agent lists this gives the order the agents list had before the banks declared their own.
    """
    placed: List[str] = []
    pending = [[k for k in order] for order in orders]
    while any(pending):
        for order in pending:
            if not order:
                continue
            candidate = order[0]
            if all(candidate not in other[1:] for other in pending):
                break
        else:  # the banks disagree on an order; take the first bank's next key
            candidate = next(order[0] for order in pending if order)
        placed.append(candidate)
        pending = [[k for k in order if k != candidate] for order in pending]
    return placed


class AgentRunner:
    def __init__(
        self,
        agents: Mapping[ProfileKey, Sequence[AgentDefinition]],
        service: QueryService,
        store: FindingsStore,
        reports_dir: Path,
        narrator: Narrator | None = None,
    ) -> None:
        # each bank's agents, as its app folder lists them (bookdesk/banks.py); one key may carry a
        # different definition per bank (a shared agent with the bank's values)
        self.by_bank = {profile: list(defs) for profile, defs in agents.items()}
        self.service = service
        self.store = store
        self.reports_dir = reports_dir
        # rewrites the words of a new finding from its figures; without one the rules text stands
        self.narrator = narrator

    def agents_for(self, profile: ProfileKey) -> List[AgentDefinition]:
        return self.by_bank.get(profile, [])

    @property
    def agents(self) -> List[AgentDefinition]:
        """One definition per agent key across the banks served, in an order that keeps every bank's own order."""
        first: dict[str, AgentDefinition] = {}
        for defs in self.by_bank.values():
            for a in defs:
                first.setdefault(a.key, a)
        return [first[key] for key in merge_orders([[a.key for a in defs] for defs in self.by_bank.values()])]

    def profiles_of(self, key: str) -> List[ProfileKey]:
        """The banks that run the agent `key`."""
        return [profile for profile, defs in self.by_bank.items() if any(a.key == key for a in defs)]

    def list(self) -> List[AgentInfo]:
        return [
            AgentInfo(
                key=a.key,
                name=a.name,
                purpose=a.purpose,
                schedule=a.schedule,
                profiles=self.profiles_of(a.key),
                query_keys=list(a.query_keys),
            )
            for a in self.agents
        ]

    def get(self, key: str, profile: ProfileKey | None = None) -> AgentDefinition | None:
        """The bank's definition of the agent, or the first bank's when no bank is named."""
        defs = self.agents_for(profile) if profile is not None else self.agents
        return next((a for a in defs if a.key == key), None)

    def latest_month(self, profile: ProfileKey) -> str:
        """The last month with balances; the default "as of" for a run."""
        rows = self.service.run_sql(profile, "SELECT MAX(month) AS m FROM account_balances_monthly")
        value = rows[0].get("m") if rows else None
        return str(value) if value is not None else PROFILES[profile].window_to

    def context(self, profile: ProfileKey, as_of: str | None = None) -> AgentContext:
        """What an agent evaluates against: the bank, its formats, the month and its saved queries."""
        bank = PROFILES[profile]
        return AgentContext(
            profile=profile,
            currency=bank.currency,
            fmt=make_format(bank.currency),
            as_of=as_of or self.latest_month(profile),
            run=lambda key, params=None: self.service.run_query(profile, key, params),
        )

    @mlflow.trace(name="agent_run", span_type="CHAIN")
    def run(self, agent_key: str, profile: ProfileKey, as_of: str | None = None) -> AgentRunResult:
        tag_trace(profile, agent_key, trace_user())  # the narrator's spans sit inside this trace
        agent = self.get(agent_key)
        started_at = now_iso()
        started = time.perf_counter()
        if agent is None:
            return AgentRunResult(
                agent_key=agent_key,
                profile=profile,
                started_at=started_at,
                elapsed_ms=0,
                findings=[],
                error=f"Unknown agent '{agent_key}'",
            )
        bank_agent = self.get(agent_key, profile)
        if bank_agent is None:
            # a known agent another bank runs: nothing to do for this one
            return AgentRunResult(
                agent_key=agent_key, profile=profile, started_at=started_at, elapsed_ms=0, findings=[]
            )
        agent = bank_agent
        ctx = self.context(profile, as_of)
        try:
            drafts = agent.evaluate(ctx)
            findings: List[Finding] = []
            for d in drafts:
                title = sentence(d.title)
                if self.store.exists(profile, agent.key, title, d.as_of_month):
                    continue
                narrative = self.narrator.narrate(agent, profile, d) if self.narrator else None
                finding = Finding(
                    finding_id=str(uuid.uuid4()),
                    profile=profile,
                    agent_key=agent.key,
                    agent_name=agent.name,
                    severity=d.severity,
                    title=title,
                    explanation=narrative.explanation if narrative else d.explanation,
                    proposal=narrative.proposal if narrative else d.proposal,
                    evidence=d.evidence,
                    rows=d.rows,
                    query_keys=d.query_keys,
                    detected_at=now_iso(),
                    as_of_month=d.as_of_month,
                    status="new",
                    report_path=None,
                    authored_by=self.narrator.authored_by if narrative and self.narrator else "rules",
                    thread_key=d.thread_key or agent.key,
                )
                finding.report_path = write_finding_report(self.reports_dir, finding)
                self.store.insert(finding)
                findings.append(finding)
            resolved = self.resolve_cleared(agent, ctx, drafts)
            return AgentRunResult(
                agent_key=agent_key,
                profile=profile,
                started_at=started_at,
                elapsed_ms=round((time.perf_counter() - started) * 1000),
                findings=findings,
                resolved=resolved,
            )
        except Exception as err:
            return AgentRunResult(
                agent_key=agent_key,
                profile=profile,
                started_at=started_at,
                elapsed_ms=round((time.perf_counter() - started) * 1000),
                findings=[],
                error=str(err),
            )

    def resolve_cleared(self, agent: AgentDefinition, ctx: AgentContext, drafts: List[FindingDraft]) -> List[Finding]:
        """Each thread of the agent its rule did not raise at `ctx.as_of`: the agent's figures, the sentence
        under the number guard, and the resolution written on the thread's latest finding. A thread already
        resolved keeps its first month and takes the run's figures; one whose condition is back reopens."""
        if agent.resolve is None:
            return []
        live = {d.thread_key or agent.key for d in drafts}
        resolved: List[Finding] = []
        for thread in threads_to_check(self.store.for_agent(ctx.profile, agent.key), ctx.as_of, live):
            try:
                draft = agent.resolve(ctx, thread.thread_key, thread.latest.as_of_month or "")
            except Exception as err:  # one subject's check never fails the run whose findings are stored
                log.warning("[resolve] %s/%s %s: %s; left as it was", agent.key, ctx.profile, thread.thread_key, err)
                continue
            if draft is None:
                if thread.resolution is not None and thread.holder is not None:
                    # the condition is back by the agent's own test: the thread is open again ("not seen since")
                    self.store.set_resolution(thread.holder.finding_id, None)
                    log.info("[resolve] %s/%s %s: reopened at %s", agent.key, ctx.profile, thread.thread_key, ctx.as_of)
                continue  # otherwise the inbox's "not seen since" stands
            invented = invented_in(draft)
            if invented:
                log.warning(
                    "[resolve] %s/%s %s: the sentence quotes %s, not in its figures; not resolved",
                    agent.key,
                    ctx.profile,
                    thread.thread_key,
                    ", ".join(invented),
                )
                continue
            resolution = FindingResolution(
                since_month=thread.resolution.since_month if thread.resolution else draft.as_of_month,
                as_of_month=draft.as_of_month,
                figure=draft.figure,
                evidence=draft.evidence,
                sentence=sentence(draft.sentence),
                resolved_at=now_iso(),
            )
            if thread.holder is not None and thread.holder.finding_id != thread.latest.finding_id:
                self.store.set_resolution(thread.holder.finding_id, None)
            self.store.set_resolution(thread.latest.finding_id, resolution)
            resolved.append(thread.latest.model_copy(update={"resolution": resolution}))
        return resolved

    def run_all(self, profile: ProfileKey, as_of: str | None = None) -> List[AgentRunResult]:
        """Each agent of the bank through its ResponsesAgent face, then the digest; routes, CLI, scheduler use it."""
        from bookdesk.agents.responses_agent import BookDeskAgent

        results = [BookDeskAgent(self, agent.key).run(profile, as_of) for agent in self.agents_for(profile)]
        findings = [f for r in results for f in r.findings]
        if findings:
            write_digest_report(self.reports_dir, profile, as_of or self.latest_month(profile), findings)
        return results
