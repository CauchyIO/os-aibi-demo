"""
The model writes the words of a finding; the rules keep the numbers. An agent computes every
figure and drafts a plain explanation and proposal; the narrator rewrites both into a clearer
causal story and a sharper, priced proposal, using only the figures in the draft. A number
guard rejects any rewrite that contains a figure the draft did not, and the rules text stands.

The same narrator writes the paragraph per domain of the daily OKR mail (CAU-2155,
`narrate_okr_domain`): the figures the OKR module computed are the only numbers it may use, the
per-key-result context (how measured, how to read, caveats) is background it may not quote a
number from, and the guard plus a word limit decide whether the paragraph or the rules text goes out.
"""

from __future__ import annotations

import logging

import mlflow
from pydantic import BaseModel

from bookdesk.agents.types import AgentDefinition, FindingDraft
from bookdesk.jsonish import stringify
from bookdesk.model import ModelRequest, ModelService
from bookdesk.model.guards import invented_numbers
from bookdesk.profiles import PROFILES, ProfileKey
from bookdesk.tracing import tag_trace

log = logging.getLogger(__name__)


class Narrative(BaseModel):
    explanation: str
    proposal: str


class OkrNarrative(BaseModel):
    narrative: str


# the `agent` tag of an OKR paragraph's trace (bookdesk/tracing.py); a finding's narration is tagged by its agent run
OKR_NARRATOR = "okr_narrator"

# The issue's limit for a domain's paragraph in the OKR mail; the prompt asks for fewer so a reply rarely meets it.
OKR_NARRATIVE_WORDS = 120


def okr_narrative_problems(text: str, figures: str) -> list[str]:
    """Why a domain paragraph may not go out: empty, over the word limit, or a number not in the figures."""
    if not text.strip():
        return ["empty"]
    problems: list[str] = []
    words = len(text.split())
    if words > OKR_NARRATIVE_WORDS:
        problems.append(f"{words} words, over {OKR_NARRATIVE_WORDS}")
    invented = invented_numbers(text, figures)
    if invented:
        problems.append("invented " + ", ".join(invented))
    return problems


class Narrator:
    def __init__(self, model: ModelService, off_reason: str = "no model configured") -> None:
        self.model = model
        # what the run cost, for the record
        self.input_tokens = 0
        self.output_tokens = 0
        self.calls = 0
        # why the model is off, as the reader is told; and why the last OKR paragraph was not the model's
        self.off_reason = off_reason
        self.okr_rejection = ""

    @property
    def enabled(self) -> bool:
        return self.model.provider != "none"

    @property
    def authored_by(self) -> str:
        return self.model.model if self.enabled else "rules"

    @mlflow.trace(name="narrate", span_type="LLM")
    def narrate(self, agent: AgentDefinition, profile: ProfileKey, draft: FindingDraft) -> Narrative | None:
        """The rewritten explanation and proposal, or None when the model is off, fails or invents."""
        if not self.enabled:
            return None
        bank = PROFILES[profile]
        parts = [
            f"Finding: {draft.title}",
            f"Severity: {draft.severity}",
            f"As of: {draft.as_of_month or 'n/a'}",
            "Evidence:\n" + "\n".join(f"- {e.label}: {e.value}" for e in draft.evidence),
            f"Draft explanation: {draft.explanation}",
            f"Draft proposal: {draft.proposal}",
            f"First rows ({len(draft.rows)} in total): {stringify(draft.rows[:10])}" if draft.rows else "",
        ]
        facts = "\n\n".join(p for p in parts if p)
        system = f"""You are the analyst behind the agent "{agent.name}" at {bank.bank_name} ({bank.country}, {bank.currency}). The agent's job: {agent.purpose}

Rewrite the draft explanation and proposal for the executive who decides. Keep every figure exactly as written in the facts; do not add, round, convert or compute any number, percentage, count or date that is not already there. Explanation: at most 120 words, what moved, by how much, against what baseline, the cause the evidence supports, and who is affected. Proposal: at most 90 words, one concrete action with its cost or saving from the evidence, who owns it, and what to measure when. Plain language, no headings, no bullet points, no hedging words. Reply with JSON: {{"explanation": "...", "proposal": "..."}}."""
        try:
            reply = self.model.complete_json(
                ModelRequest(system=system, user=facts, json=True, max_tokens=2000), Narrative
            )
            self.calls += 1
            self.input_tokens += reply.input_tokens
            self.output_tokens += reply.output_tokens
            explanation = reply.value.explanation.strip()
            proposal = reply.value.proposal.strip()
            if not explanation or not proposal:
                return None
            invented = invented_numbers(f"{explanation} {proposal}", facts)
            if invented:
                log.warning(
                    "[narrator] %s/%s: rewrite invented %s; keeping the rules text",
                    agent.key,
                    profile,
                    ", ".join(invented),
                )
                return None
            return Narrative(explanation=explanation, proposal=proposal)
        except Exception as err:  # fallback by design: the rules text stands (SYSTEM-PATTERNS, Standards, Exceptions)
            log.warning("[narrator] %s/%s: %s; keeping the rules text", agent.key, profile, err)
            return None

    @mlflow.trace(name="narrate_okr_domain", span_type="LLM")
    def narrate_okr_domain(self, profile: ProfileKey, domain_title: str, figures: str, context: str) -> str | None:
        """A domain's paragraph for the OKR mail, or None when the model is off, fails, runs long or invents;
        `okr_rejection` then says which, in words fit for the reader."""
        tag_trace(profile, OKR_NARRATOR, None)  # the OKR mail's job: no signed-in user
        self.okr_rejection = ""
        if not self.enabled:
            self.okr_rejection = self.off_reason
            return None
        bank = PROFILES[profile]
        system = f"""You write the paragraph an executive of {bank.bank_name} ({bank.country}, {bank.currency}) reads first for the domain "{domain_title}" in the bank's daily OKR mail. Below it the mail shows the key results as a table, so do not list them all.

Say where the domain stands against its objective, which key results are breached or behind and why, and the one thing to act on first. Use only numbers that appear in FIGURES, written exactly as they appear there; do not add, round, convert or compute any number, percentage, count or date. CONTEXT explains how each key result is measured and read and what stands in the way; use it to explain the cause, but every number in it (policy rates, competitor rates, amounts, dates, shares in the caveats and impediments) is background: refer to it in words ("the ECB's rises", "the frozen competitor rate") and never write it.

Be exact about causes. Before naming why a status reads as it does, read the months judged in FIGURES: a month still inside them still counts. When neither FIGURES nor CONTEXT shows the cause, say the data cannot show it. A caveat about how the data was built (a generator's rule, a frozen rate, the edge of the window) is never a fact about customers or borrowers. A key result marked "judged on frozen inputs" that reads on track must be called on track on frozen inputs. Where the context names whom to act on first ("the ones to call first"), act on them. Where the context names a tension between two aims or two domains, the first action must not settle it: name the tension, pick a first step that costs nothing on the other side, and never ask to pause, hold or reverse the other side's work, which is the executive's call. A key result marked "first reading" has no earlier value: never say it has not moved. At most 90 words, plain language, no headings, no bullet points. Reply with JSON: {{"narrative": "..."}}."""
        user = f"FIGURES\n{figures}\n\nCONTEXT\n{context}"
        try:
            reply = self.model.complete_json(
                ModelRequest(system=system, user=user, json=True, max_tokens=2000), OkrNarrative
            )
            self.calls += 1
            self.input_tokens += reply.input_tokens
            self.output_tokens += reply.output_tokens
            text = " ".join(reply.value.narrative.split())
            problems = okr_narrative_problems(text, figures)
            if problems:
                log.warning(
                    "[narrator] okr %s/%s: %s; keeping the rules text", profile, domain_title, "; ".join(problems)
                )
                # the reader is told which check failed; the numbers and counts stay in the log
                self.okr_rejection = "the model's paragraph " + " and ".join(
                    "was empty"
                    if p == "empty"
                    else "used a number not in the figures"
                    if p.startswith("invented")
                    else f"ran over {OKR_NARRATIVE_WORDS} words"
                    for p in problems
                )
                return None
            return text
        except Exception as err:  # fallback by design: the rules text stands (SYSTEM-PATTERNS, Standards, Exceptions)
            log.warning("[narrator] okr %s/%s: %s; keeping the rules text", profile, domain_title, err)
            self.okr_rejection = "the model call failed"
            return None
