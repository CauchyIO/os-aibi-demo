"""
Cauchy Bank's agents: the three the engine shares, with Cauchy's policy rate and fraud proposal, and Cauchy's own
three, written about its story (the savings rate cut, the payment account, interest-only mortgages).
The engine runs exactly the list below, in this order (bookdesk/banks.py).
"""

from __future__ import annotations

from bookdesk.agents.registry import deposit_outflow_watch, fraud_wave_watch, maturity_wall_watch
from bookdesk.agents.types import (
    AgentContext,
    AgentDefinition,
    FindingDraft,
    ResolutionDraft,
    evidence,
    js_round,
    mean,
    months_before,
    n,
    sum_of,
)
from bookdesk.jsonish import js


def _rate_gap(ctx: AgentContext) -> list[FindingDraft]:
    rows = ctx.run("savings_flow_vs_rate_gap")
    idx = next((i for i, r in enumerate(rows) if r.get("month") == ctx.as_of), -1)
    current = rows[idx] if idx >= 0 else None
    prev = rows[idx - 1] if idx - 1 >= 0 else None
    if current is None:
        return []
    gap = n(current.get("rate_gap"))
    jump = gap - n(prev.get("rate_gap")) if prev else 0
    last3 = [n(r.get("net_flow")) for r in rows[max(0, idx - 2) : idx + 1]]
    flow3 = mean(last3)
    opened = next(
        (
            r
            for i, r in enumerate(rows)
            if i <= idx and n(r.get("rate_gap")) >= 0.4 and (i == 0 or n(rows[i - 1].get("rate_gap")) < 0.4)
        ),
        None,
    )
    if gap < 0.4 and jump < 0.3:
        return []
    tiers = ctx.run("savings_tier_cost", {"month": ctx.as_of})
    tier = next((t for t in tiers if t.get("tier") == "mortgage or 3+ products"), None)
    txn_tier = next((t for t in tiers if t.get("tier") == "transactional-account holders"), None)
    book = n(next((t for t in tiers if t.get("tier") == "whole savings book"), {}).get("balance"))
    rates = ctx.run("interest_rates")
    policy = n(
        next((r for r in rates if r.get("month") == ctx.as_of and r.get("rate_key") == "ecb_dfr"), {}).get("rate_pct")
    )
    cut_month = js(opened.get("month")) if opened else ctx.as_of
    cut_idx = next((i for i, r in enumerate(rows) if r.get("month") == cut_month), -1)
    before_row = rows[max(0, cut_idx - 1)] if rows else None
    rate_before = n(before_row.get("savings_rate")) if before_row else 0
    saved = (book * (rate_before - n(current.get("savings_rate")))) / 100
    tier_cost = (n(tier.get("balance")) if tier else 0) * gap / 100
    txn_tier_cost = (n(txn_tier.get("balance")) if txn_tier else 0) * gap / 100
    still_moving = flow3 < -0.004 * book
    tier_share = n(tier.get("share_of_savings")) if tier else 0
    txn_holders = js(n(txn_tier.get("holders"))) if txn_tier else "0"
    if still_moving or jump >= 0.3:
        head = f"Savings rate {'cut' if jump >= 0.3 else 'sits'} {ctx.fmt.num(gap, 2)} points below the market; {ctx.fmt.money_compact(-flow3)} a month is leaving"
        proposal = f"Do not add a blanket loyalty tier: the customers with a mortgage or three products hold {ctx.fmt.pct(tier_share)} of the savings book and the tier would cost about {ctx.fmt.money(tier_cost)} a year, against about {ctx.fmt.money(saved)} a year the cut saves. If anything, price a retention offer for the {txn_holders} savers who also hold a payment account ({ctx.fmt.money(txn_tier_cost)} a year at the full gap), because those are the primary-bank relationships. Next time, stage a cut of this size in two steps."
    else:
        head = f"The {ctx.fmt.num(gap, 2)}-point savings gap is no longer moving money; the shock after {ctx.fmt.month(cut_month)} lasted three months"
        proposal = "No action on price. Keep the gap, record that the outflow stopped after three months, and keep the retention offer for payment-account holders in reserve for the next step down."
    return [
        FindingDraft(
            severity="act" if jump >= 0.3 else ("watch" if still_moving else "info"),
            as_of_month=ctx.as_of,
            title=head,
            explanation=f"The bank pays {ctx.fmt.num(n(current.get('savings_rate')), 2)}% on savings against a competitor savings rate of {ctx.fmt.num(n(current.get('market_rate')), 2)}%, with the policy rate at {ctx.fmt.num(policy, 2)}%. The gap opened to 0.4 points or more in {cut_month}. Net savings flow over the last three months averages {ctx.fmt.money(flow3)} a month{', still well above the pre-cut run rate' if still_moving else ', back at the pre-cut run rate'}. The bank was 20 to 35 basis points below the market for a year before the cut with little outflow: the trigger was the size of the step, not being below the market.",
            proposal=proposal,
            evidence=[
                evidence("Bank savings rate", f"{ctx.fmt.num(n(current.get('savings_rate')), 2)}%"),
                evidence("Competitor savings rate", f"{ctx.fmt.num(n(current.get('market_rate')), 2)}%"),
                evidence("Policy rate", f"{ctx.fmt.num(policy, 2)}%"),
                evidence("Gap change this month", f"{'+' if jump >= 0 else ''}{ctx.fmt.num(jump, 2)} pts"),
                evidence("Net flow, last three months per month", ctx.fmt.money(flow3)),
                evidence("Interest saved by the cut, per year", ctx.fmt.money(saved)),
                evidence("Loyalty tier cost per year (mortgage or 3+ products)", ctx.fmt.money(tier_cost)),
                evidence("Share of savings held by that tier", ctx.fmt.pct(tier_share)),
                evidence("Retention offer cost, payment-account holders", ctx.fmt.money(txn_tier_cost)),
            ],
            rows=[r for r in rows if js(r.get("month")) <= ctx.as_of][-9:],
            query_keys=["savings_flow_vs_rate_gap", "savings_tier_cost", "interest_rates"],
        )
    ]


rate_gap_watch = AgentDefinition(
    key="rate_gap_watch",
    name="Savings rate gap watch",
    purpose="Fires when the bank's savings rate moves 30 basis points or more away from the competitor rate in one month, prices the loyalty tier people will ask for, and says whether the standing gap is still moving money.",
    schedule="0 7 * * *",
    query_keys=["savings_flow_vs_rate_gap", "savings_tier_cost", "interest_rates"],
    evaluate=_rate_gap,
    resolve=lambda ctx, key, raised: _rate_gap_resolved(ctx),
)


def _primary_bank(ctx: AgentContext) -> list[FindingDraft]:
    adoption = [r for r in ctx.run("payment_adoption_by_month") if js(r.get("month")) <= ctx.as_of]
    if not adoption:
        return []
    behaviours = ctx.run("primary_bank_behaviour", {"as_of": ctx.as_of, "month_from": months_before(ctx.as_of, 6)})
    behaviour = behaviours[0] if behaviours else None
    cohorts = ctx.run("adoption_vs_products")
    adopters = next((r for r in cohorts if r.get("cohort") == "payment account"), None)
    rest = next((r for r in cohorts if r.get("cohort") == "no payment account"), None)
    candidates = ctx.run(
        "primary_bank_candidates", {"as_of": ctx.as_of, "month_from": months_before(ctx.as_of, 6), "limit": 200}
    )
    by_partner = ctx.run(
        "candidates_by_partner", {"as_of": ctx.as_of, "month_from": months_before(ctx.as_of, 6), "limit": 10}
    )
    # the candidates in all, on the list's definition; the list itself is capped at 200 rows (CAU-2180)
    counts = ctx.run("primary_bank_candidate_count", {"as_of": ctx.as_of, "month_from": months_before(ctx.as_of, 6)})
    total = n(counts[0].get("candidates")) if counts else len(candidates)
    last = adoption[-1]
    prev = adoption[-2] if len(adoption) >= 2 else None
    holders = n(behaviour.get("holders")) if behaviour else 0
    primary = n(behaviour.get("primary_users")) if behaviour else 0
    dormant = n(behaviour.get("dormant")) if behaviour else 0
    adopters_avg = n(adopters.get("avg_other_products")) if adopters else 0
    rest_avg = n(rest.get("avg_other_products")) if rest else 0
    lift = adopters_avg - rest_avg
    response_rate = 0.03
    # the live offer: up to EUR 125 welcome money plus a free first year, about EUR 37 of fees forgone
    cost_per_conversion = 125 + 37
    expected = js_round(len(candidates) * response_rate)
    unlinked = next((r for r in by_partner if r.get("intermediary") == "no intermediary on record"), None)
    unlinked_count = n(unlinked.get("candidates")) if unlinked else 0
    partner_text = (
        f"{js(unlinked_count)} of the {js(total)} candidates have no intermediary on record and are reached through Cauchy's own app and email; the other {js(total - unlinked_count)} through their intermediary. "
        if unlinked
        else ""
    )
    return [
        FindingDraft(
            severity="info",
            as_of_month=ctx.as_of,
            title=f"{ctx.fmt.int(holders)} customers hold a payment account; {ctx.fmt.int(primary)} route their income into it",
            explanation=f"{js(n(last.get('accounts_opened')))} payment accounts opened in {ctx.fmt.month(ctx.as_of)} ({js(n(prev.get('accounts_opened')) if prev else 0)} the month before), {js(n(last.get('cumulative')))} since the launch. {js(primary)} of the {js(holders)} holders had salary, pension or business income land on it in three of the last six months; {js(dormant)} holders have never used it for income. Counting products other than the account itself, adopters hold {ctx.fmt.num(adopters_avg, 2)} against {ctx.fmt.num(rest_avg, 2)} for everyone else{': adopters are lighter customers, so the account is an entry product, not a reward for loyalty' if lift < -0.2 else ''}; churn after opening is {ctx.fmt.pct(n(adopters.get('churn_share')) if adopters else 0)} against {ctx.fmt.pct(n(rest.get('churn_share')) if rest else 0)}, which is not comparable because the adopters' window is shorter. The list below holds customers with three or more other products, no payment account and no money moved to a competitor in six months, ranked by how far their segment has adopted.",
            proposal=f"Offer the first {js(len(candidates))} listed customers the payment account on the live terms, the first year free and up to EUR 125 welcome money, with help to move their salary payment (the customer changes it with the employer); {partner_text}At a {ctx.fmt.pct(response_rate, 0)} response that is about {js(expected)} conversions at roughly EUR {cost_per_conversion} each (welcome money plus the fees forgone). Measure, at three and six months, how many route their income into it and the products they hold besides it.",
            evidence=[
                evidence("Holders", js(holders)),
                evidence("Use it as their income account", f"{js(primary)} ({ctx.fmt.pct(primary / max(holders, 1))})"),
                evidence("Opened this month", js(n(last.get("accounts_opened")))),
                evidence(
                    "Other products, adopters vs rest", f"{ctx.fmt.num(adopters_avg, 2)} vs {ctx.fmt.num(rest_avg, 2)}"
                ),
                evidence("Candidates (3+ products, no account, no outflow)", js(total)),
                evidence("Listed for the first wave", js(len(candidates))),
                evidence("Expected conversions at 3% response", js(expected)),
                evidence("Cost per conversion", f"EUR {cost_per_conversion}"),
            ],
            rows=by_partner if by_partner else candidates[:25],
            query_keys=[
                "payment_adoption_by_month",
                "primary_bank_behaviour",
                "adoption_vs_products",
                "primary_bank_candidates",
                "primary_bank_candidate_count",
                "candidates_by_partner",
            ],
        )
    ]


primary_bank_watch = AgentDefinition(
    key="primary_bank_watch",
    name="Primary-bank conversion watch",
    purpose="Tracks who holds the payment account and who actually uses it as their main account, counts products other than the account itself, and keeps the salary-switch list grouped by intermediary with the offer priced.",
    schedule="0 6 * * 1",
    query_keys=[
        "payment_adoption_by_month",
        "primary_bank_behaviour",
        "adoption_vs_products",
        "primary_bank_candidates",
        "primary_bank_candidate_count",
        "candidates_by_partner",
    ],
    evaluate=_primary_bank,
    resolve=lambda ctx, key, raised: _primary_bank_resolved(ctx),
)


def _interest_only_affordability(ctx: AgentContext) -> list[FindingDraft]:
    listed = ctx.run("interest_only_affordability", {"as_of": ctx.as_of, "limit": 500})
    if not listed:
        return []
    failing = [r for r in listed if n(r.get("payment_to_income")) > 0.3]
    resets = ctx.run("rate_resets_ahead", {"as_of": ctx.as_of})
    reset_loans = sum_of(resets, "loans")
    reset_io = sum_of(resets, "interest_only")
    cohort = ctx.run("interest_only_cohort", {"as_of": ctx.as_of})
    total_io = sum_of(cohort, "loans")
    exposure = sum_of(failing, "outstanding")
    by_intermediary: dict[str, int] = {}
    for r in failing:
        by_intermediary[js(r.get("intermediary"))] = by_intermediary.get(js(r.get("intermediary")), 0) + 1
    unlinked = by_intermediary.get("no intermediary on record", 0)
    # the coupon the resets leave behind, over every reset in the two years, weighted by loans (CAU-2180)
    avg_coupon = sum(n(r.get("avg_coupon_pct")) * n(r.get("loans")) for r in resets) / max(reset_loans, 1)
    horizon = months_before(ctx.as_of, -24)
    failing_reset = [
        r
        for r in failing
        # the definition of interest_only_affordability_summary.failing_reset_24m: after the as-of month, up to the
        # first day of the month 24 months on
        if r.get("fixed_rate_period_end")
        and js(r.get("fixed_rate_period_end"))[:7] > ctx.as_of
        and js(r.get("fixed_rate_period_end"))[:10] <= f"{horizon}-01"
    ]
    return [
        FindingDraft(
            severity="act" if len(failing) >= 50 else "watch",
            as_of_month=ctx.as_of,
            title=f"{ctx.fmt.int(len(failing))} interest-only borrowers reach pension age before maturity and fail a 30% test on pension income; {js(len(failing_reset))} of them reset within two years",
            explanation=f"Of {js(total_io)} interest-only mortgages still live at {ctx.fmt.month(ctx.as_of)}, {js(len(listed))} mature after the borrower's state pension age and by 2040. Converting the outstanding balance to a fifteen-year annuity at today's ten-year rate would cost {js(len(failing))} of them more than 30% of their estimated income at maturity (state pension floor plus a 70% replacement of today's income); {ctx.fmt.money(exposure)} of balance sits with them. {js(reset_loans)} mortgages leave their fixed-rate period within two years, {js(reset_io)} of them interest-only, moving from an average {ctx.fmt.num(avg_coupon, 2)}% coupon to the current market rate; {js(len(failing_reset))} of the failing borrowers are among them, and for them that reset, not the maturity date, is the first shock. Loan-to-value is marked to an indexed value with a label discount, not an appraisal.",
            proposal=f"Offer each listed borrower, through the originating intermediary ({js(unlinked)} have no intermediary on record: resolve the partner record before contact), a partial conversion to annuity, bundled with the label-tiered rate on an energy upgrade where the label is D or worse. Start with the {js(len(failing_reset))} who reset within two years, then sequence by maturity year and payment-to-income. Record the advice; this cohort is what the AFM scan asks about.",
            evidence=[
                evidence("Interest-only mortgages", js(total_io)),
                evidence("Maturing after pension age, by 2040", js(len(listed))),
                evidence("Failing the 30% test", js(len(failing))),
                evidence("Balance with failing borrowers", ctx.fmt.money(exposure)),
                evidence("Fixed-rate resets within two years", f"{js(reset_loans)} ({js(reset_io)} interest-only)"),
                evidence("Failing and resetting within two years", js(len(failing_reset))),
                evidence("No intermediary on record", js(unlinked)),
            ],
            rows=failing[:30],
            query_keys=[
                "interest_only_affordability",
                "interest_only_cohort",
                "rate_resets_ahead",
            ],
        )
    ]


interest_only_affordability_watch = AgentDefinition(
    key="interest_only_affordability_watch",
    name="Interest-only affordability watch",
    purpose="Tests every interest-only borrower who reaches pension age before maturity against an annuity on their income at maturity, and flags the fixed-rate resets that bite first.",
    schedule="0 6 1 * *",
    query_keys=["interest_only_affordability", "interest_only_cohort", "rate_resets_ahead"],
    evaluate=_interest_only_affordability,
    resolve=lambda ctx, key, raised: _interest_only_resolved(ctx),
)


# Resolutions (CAU-2195): the runner asks for these only when the rule above no longer raises its
# subject at `ctx.as_of`; each reads the rule's figure and says which test no longer holds.
def _rate_gap_resolved(ctx: AgentContext) -> ResolutionDraft | None:
    rows = ctx.run("savings_flow_vs_rate_gap")
    idx = next((i for i, r in enumerate(rows) if r.get("month") == ctx.as_of), -1)
    if idx < 0:
        return None
    gap = n(rows[idx].get("rate_gap"))
    jump = gap - n(rows[idx - 1].get("rate_gap")) if idx >= 1 else 0
    if gap >= 0.4 or jump >= 0.3:
        return None  # the rule still fires
    month = ctx.fmt.month(ctx.as_of)
    trigger = f"{ctx.fmt.num(0.4, 2)} pts"
    return ResolutionDraft(
        as_of_month=ctx.as_of,
        figure=evidence(
            f"Savings rate gap to the market, {month} (the watch raises at {trigger})", f"{ctx.fmt.num(gap, 2)} pts"
        ),
        sentence=f"The savings rate gap is back to {ctx.fmt.num(gap, 2)} points at {month}, under the watch's {ctx.fmt.num(0.4, 2)}-point floor, and rose less than {ctx.fmt.num(0.3, 2)} points in the month",
        evidence=[
            evidence(
                f"Gap change in {month} (the watch raises at {ctx.fmt.num(0.3, 2)} pts)", f"{ctx.fmt.num(jump, 2)} pts"
            )
        ],
    )


def _primary_bank_resolved(ctx: AgentContext) -> ResolutionDraft | None:
    if any(js(r.get("month")) <= ctx.as_of for r in ctx.run("payment_adoption_by_month")):
        return None  # the rule reports on the account whenever it has opened
    month = ctx.fmt.month(ctx.as_of)
    return ResolutionDraft(
        as_of_month=ctx.as_of,
        figure=evidence(f"Payment accounts opened by {month}", "0"),
        sentence=f"No payment account had opened by {month}",
    )


def _interest_only_resolved(ctx: AgentContext) -> ResolutionDraft | None:
    if ctx.run("interest_only_affordability", {"as_of": ctx.as_of, "limit": 500}):
        return None  # the rule still has borrowers to test
    month = ctx.fmt.month(ctx.as_of)
    return ResolutionDraft(
        as_of_month=ctx.as_of,
        figure=evidence(f"Interest-only borrowers maturing after pension age by 2040, {month}", "0"),
        sentence=f"No live interest-only borrower reaches pension age before a maturity by 2040 at {month}",
    )


AGENTS: list[AgentDefinition] = [
    deposit_outflow_watch(policy_rate="ecb_dfr"),
    rate_gap_watch,
    maturity_wall_watch,
    fraud_wave_watch(
        proposal="Delay first payments to a new payee by four hours and the raising of daily limits on all payment accounts, not only new ones; show the bank-impersonation warning in the app; contact the victims in the list (every scam case of the month on payment accounts, both cohorts) and ask how they were approached, to find the customers at risk next. Measure monthly, by occurrence month, cases per {thousand} accounts. The NVB reports just over 45% of bank-helpdesk damage reimbursed under the coulance framework in 2025, so up to half the bank-helpdesk loss line is the bank's cost."
    ),
    primary_bank_watch,
    interest_only_affordability_watch,
]
