"""
The agents every bank runs, shared by the engine: deposit outflow, maturity wall and fraud wave. A
bank's own agents live in its app folder (`src/apps/<bank>/agents.py`), which lists every agent the
bank runs, these three with the bank's values among them. Each reads saved queries only, so every
number it reports is reproducible. Rewritten after the expert panel review (docs/reviews): honest
denominators, count floors, base rates next to every share, priced proposals, and severity on the
last three months. Ported one to one from the TypeScript registry; the parity fixtures hold its output.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping

from bookdesk.agents.types import (
    AgentContext,
    AgentDefinition,
    AgentFormat,
    FindingDraft,
    ResolutionDraft,
    distinct,
    evidence,
    mean,
    months_before,
    n,
    sum_of,
    title,
    trailing,
)
from bookdesk.api_types import Row
from bookdesk.fmt import to_fixed
from bookdesk.jsonish import js

# a limit above any window's movers, so `outflow_customers` returns every one
EVERY_MOVER = 1_000_000


def banks_paid(everyone: list[Row], fmt: AgentFormat) -> str:
    """Which competitors the window's movers paid, counted by customer over every mover, most first.

    Each row's `moved_to` lists every bank the customer paid, largest amount first (CAU-2187), so a
    customer who paid two banks counts once for each; `banks_moved_to` says how many paid several.
    """
    if not everyone:
        return ""
    per_bank: dict[str, int] = {}
    for row in everyone:
        for bank in distinct([b.strip() for b in js(row.get("moved_to")).split(",") if b.strip()]):
            per_bank[bank] = per_bank.get(bank, 0) + 1
    ranked = sorted(per_bank.items(), key=lambda kv: (-kv[1], kv[0].casefold()))
    named = [f"{bank} ({fmt.int(count)})" for bank, count in ranked[:5]]
    more = len(ranked) - len(named)
    if more:
        named.append(f"{fmt.int(more)} more {'bank' if more == 1 else 'banks'}")
    banks = named[0] if len(named) == 1 else f"{', '.join(named[:-1])} and {named[-1]}"
    several = sum(1 for row in everyone if n(row.get("banks_moved_to")) > 1)
    who = "the one customer" if len(everyone) == 1 else f"the {fmt.int(len(everyone))}"
    return (
        f" Counted by customer, {who} who moved money to a competitor in these months went to {banks};"
        f" {'none' if several == 0 else fmt.int(several)} of them to more than one bank."
        " The list below starts with those who still keep the most."
    )


def share(rows: list[Row], test: Callable[[Row], bool]) -> float:
    """The share of rows that pass `test`; 0 for none."""
    return sum(1 for r in rows if test(r)) / len(rows) if rows else 0.0


def primary_clause(movers: float, base: float) -> str:
    """What the movers' transactional share says against the holders', in the direction it points."""
    if movers > base + 0.05:
        return ": the customers leaving are the ones the bank is trying to make primary."
    if movers < base - 0.05:
        return ", so the customers leaving are less often primary customers than holders are."
    return ", about the same."


def owners_to_route(everyone: list[Row], fmt: AgentFormat) -> str:
    """Who to route the movers through: the partner on record (`relationship_owner`, an intermediary or a banker as
    `owner_kind` says, CAU-2189), the one whose movers kept the most first, and how many have none on record."""
    if not everyone:
        return ""
    kept: dict[str, float] = {}
    movers: dict[str, int] = {}
    kinds: set[str] = set()
    for row in everyone:
        owner = str(row.get("relationship_owner") or "").strip()
        if owner:
            kept[owner] = kept.get(owner, 0) + n(row.get("kept_balance"))
            movers[owner] = movers.get(owner, 0) + 1
            kinds.add(str(row.get("owner_kind") or "").strip())
    unowned = len(everyone) - sum(movers.values())
    every = "the one mover" if len(everyone) == 1 else f"all {fmt.int(len(everyone))} movers"
    if not kept:
        return f" Call {every} this week; none has a partner on record."
    top, top_kept = sorted(kept.items(), key=lambda kv: (-kv[1], kv[0].casefold()))[0]
    kind = next(iter(kinds)) if len(kinds) == 1 else ""
    partners = PARTNERS.get(kind, ("partner", "partners"))[0 if len(kept) == 1 else 1]
    owned = sum(movers.values())
    if len(kept) == 1:
        if not unowned:
            return (
                f" Call {every} this week; {top}, the {partners} on record, can open the conversation"
                f" ({fmt.money(top_kept)} still with us)."
            )
        return (
            f" Call {'the one mover' if owned == 1 else f'the {fmt.int(owned)} movers'} whose {partners} on record is {top}"
            f" through that {partners} this week ({fmt.money(top_kept)} still with us); call the {fmt.int(unowned)}"
            " with none on record directly."
        )
    # the movers kept the money, not their partner: "Michielsen Hypotheken, whose 9 movers kept the most"
    group = "one mover" if movers[top] == 1 else f"{fmt.int(movers[top])} movers"
    lead = f"{top}, whose {group} kept the most ({fmt.money(top_kept)} still with us)"
    if not unowned:
        return (
            f" Call all {fmt.int(owned)} movers this week through the partner on record: each has one of"
            f" {fmt.int(len(kept))} {partners}; start with {lead}."
        )
    return (
        f" Call the {fmt.int(owned)} {'mover' if owned == 1 else 'movers'} with one of {fmt.int(len(kept))} {partners}"
        f" on record this week through that partner, starting with {lead}; call the {fmt.int(unowned)} with none on"
        " record directly."
    )


# the partner kinds of `partners.partner_kind`, singular and plural, for the routing sentence
PARTNERS = {"intermediary": ("intermediary", "intermediaries"), "banker": ("banker", "bankers")}


# ---------------------------------------------------------------------------------------------
def _deposit_outflow(ctx: AgentContext, policy_key: str) -> list[FindingDraft]:
    rows = ctx.run("deposit_net_flow_by_product_month")
    rates = ctx.run("interest_rates")
    profiles = ctx.run("product_holder_profile")
    recent = trailing(ctx.as_of, 3, 0)
    base = trailing(ctx.as_of, 6, 3)
    year_ago = [months_before(m, 12) for m in recent]
    out: list[FindingDraft] = []
    for product in distinct([js(r.get("product")) for r in rows]):
        series = [r for r in rows if r.get("product") == product]

        def at(months: list[str], series: list[Row] = series) -> list[float | int]:
            return [n(r.get("net_flow")) for r in series if js(r.get("month")) in months]

        rec = at(recent)
        bas = at(base)
        yoy = at(year_ago)
        if len(rec) < 3 or len(bas) < 3:
            continue
        rec_mean = mean(rec)
        base_mean = mean(bas)
        yoy_mean = mean(yoy) if yoy else None
        balance = n(next((r for r in series if r.get("month") == ctx.as_of), {}).get("end_balance"))
        drop = base_mean - rec_mean
        if rec_mean >= 0 or drop < 0.004 * balance:
            continue
        rate_key = {"savings": "savings", "bank_annuity": "annuity", "money_market": "money_market", "cd": "cd"}.get(
            product
        )

        def rate_at(m: str, key: str) -> float | int:
            return n(next((r for r in rates if r.get("month") == m and r.get("rate_key") == key), {}).get("rate_pct"))

        rate_now = rate_at(ctx.as_of, rate_key) if rate_key else None
        rate_before = rate_at(months_before(ctx.as_of, 3), rate_key) if rate_key else None
        summaries = ctx.run("outflow_summary", {"month_from": recent[2], "month_to": ctx.as_of, "product": product})
        summary = summaries[0] if summaries else None
        # one run for every mover of the product, the most still to keep first: the sentence counts them per bank, the
        # proposal routes them to their owners, and the finding carries them all (CAU-2189)
        everyone = ctx.run(
            "outflow_customers",
            {"month_from": recent[2], "month_to": ctx.as_of, "product": product, "limit": EVERY_MOVER},
        )
        profile = next((r for r in profiles if r.get("product") == product), None)
        # the movers' shares and what they kept, once per customer and account from the list itself: outflow_summary
        # takes a balance and a share per transaction, which overstates both (OA-106, CAU-2189)
        multi_movers = share(everyone, lambda r: n(r.get("distinct_products")) >= 2)
        multi_base = n(profile.get("multi_product_share")) if profile else 0
        txn_movers = share(everyone, lambda r: n(r.get("has_transactional_account")) == 1)
        txn_base = n(profile.get("transactional_share")) if profile else 0
        if rate_now is not None and rate_before is not None and rate_before - rate_now >= 0.2:
            # the policy rate as it moved over the same months: the book carries the 2026 hikes (CAU-2197)
            policy_now = rate_at(ctx.as_of, policy_key)
            policy_before = rate_at(months_before(ctx.as_of, 3), policy_key)
            policy = (
                f"while the policy rate stayed at {ctx.fmt.num(policy_now, 2)}%"
                if policy_now == policy_before
                else f"while the policy rate {'rose' if policy_now > policy_before else 'fell'} from"
                f" {ctx.fmt.num(policy_before, 2)}% to {ctx.fmt.num(policy_now, 2)}%"
            )
            cause = (
                f" The product rate was cut from {ctx.fmt.num(rate_before, 2)}% to {ctx.fmt.num(rate_now, 2)}% over the same three months"
                f" {policy}; that is the trigger."
            )
        elif product == "cd":
            cause = " The flow follows CD maturities renewing at lower rates, not a pricing change."
        else:
            cause = " No product rate change explains it; check competitor offers and maturities."
        seasonal = (
            f" A year earlier the same months ran {ctx.fmt.money(yoy_mean)} a month, so this is not seasonal."
            if yoy_mean is not None
            else ""
        )
        kept_balance = (
            sum_of(everyone, "kept_balance") if everyone else n(summary.get("kept_balance")) if summary else 0
        )
        if summary:
            who = (
                f" {ctx.fmt.int(n(summary.get('mover_accounts')))} accounts moved {ctx.fmt.money(n(summary.get('moved_out')))} out"
                f" and kept {ctx.fmt.money(kept_balance)} with us.{banks_paid(everyone, ctx.fmt)}"
                f" {ctx.fmt.pct(multi_movers)} of the movers hold two or more products,"
                f" against {ctx.fmt.pct(multi_base)} of all {title(product)} holders, {'so the movers are the multi-product customers' if multi_movers > multi_base + 0.05 else 'so this is not a multi-product story'}."
                f" {ctx.fmt.pct(txn_movers)} of them hold a transactional account with us against {ctx.fmt.pct(txn_base)} of holders"
                f"{primary_clause(txn_movers, txn_base)}"
            )
        else:
            who = ""
        # a cut prices the offer at the old rate; without one, at the 30 basis point concession the proposal names
        gap_cost = (
            (rate_before - rate_now) / 100
            if rate_now is not None and rate_before is not None and rate_before > rate_now
            else 0.003
        )
        retention_cost = kept_balance * gap_cost
        interest_saved = (
            (balance * (rate_before - rate_now)) / 100 if rate_now is not None and rate_before is not None else 0
        )
        mover_accounts = ctx.fmt.int(n(summary.get("mover_accounts"))) if summary else "0"
        out.append(
            FindingDraft(
                thread_key=product,
                severity="act" if drop > 0.02 * balance else "watch",
                as_of_month=ctx.as_of,
                # the share is the swing against the six months before, not the loss itself: the title says so (CAU-2180)
                title=f"{title(product)} lost {ctx.fmt.money_compact(-rec_mean)} a month over {ctx.fmt.month(recent[2])} to {ctx.fmt.month(ctx.as_of)}; the outflow is {ctx.fmt.pct(drop / max(balance, 1), 2)} of the book a month more than in the six months before",
                explanation=f"Net flow on {title(product)} averaged {ctx.fmt.money(rec_mean)} a month in {ctx.fmt.month(recent[2])} to {ctx.fmt.month(ctx.as_of)}, against {ctx.fmt.money(base_mean)} a month in the six months before.{seasonal}{cause}{who}",
                proposal=(
                    f"Do not reverse the cut: it saves about {ctx.fmt.money(interest_saved)} a year on the whole book. Offer the {mover_accounts} accounts that moved money a retention rate on what they kept, which costs about {ctx.fmt.money(retention_cost)} a year at the old rate, and measure the kept balance after three months.{owners_to_route(everyone, ctx.fmt)}"
                    if interest_saved > 0
                    else f"Offer the accounts that moved money a renewal rate on what they kept (about {ctx.fmt.money(retention_cost)} a year at a 30 basis point concession) rather than repricing the book, and check the maturities falling in these months.{owners_to_route(everyone, ctx.fmt)}"
                ),
                evidence=[
                    evidence("Recent net flow per month", ctx.fmt.money(rec_mean)),
                    evidence("Baseline net flow per month", ctx.fmt.money(base_mean)),
                    evidence("Same months a year earlier", ctx.fmt.money(yoy_mean) if yoy_mean is not None else "n/a"),
                    evidence("Book at month end", ctx.fmt.money_compact(balance)),
                    evidence(
                        "Product rate now / 3 months ago",
                        f"{ctx.fmt.num(rate_now, 2)}% / {ctx.fmt.num(rate_before if rate_before is not None else 0, 2)}%"
                        if rate_now is not None
                        else "n/a",
                    ),
                    evidence("Policy rate", f"{ctx.fmt.num(rate_at(ctx.as_of, policy_key), 2)}%"),
                    evidence(
                        "Movers with two or more products vs base",
                        f"{ctx.fmt.pct(multi_movers)} vs {ctx.fmt.pct(multi_base)}",
                    ),
                    evidence(
                        "Movers with a transactional account vs base",
                        f"{ctx.fmt.pct(txn_movers)} vs {ctx.fmt.pct(txn_base)}",
                    ),
                    # no cut, nothing saved: the figure is left out rather than shown as "n/a" (CAU-2189)
                    *(
                        [evidence("Interest saved by the cut, per year", ctx.fmt.money(interest_saved))]
                        if interest_saved > 0
                        else []
                    ),
                    evidence("Retention offer on kept balances, per year", ctx.fmt.money(retention_cost)),
                ],
                rows=everyone,
                query_keys=[
                    "deposit_net_flow_by_product_month",
                    "outflow_summary",
                    "outflow_customers",
                    "product_holder_profile",
                    "interest_rates",
                ],
            )
        )
    return out


def deposit_outflow_watch(policy_rate: str) -> AgentDefinition:
    """The agent for a bank whose policy rate is the `interest_rates` row `policy_rate` (the bank declares it)."""
    return AgentDefinition(
        key="deposit_outflow_watch",
        name="Deposit outflow watch",
        purpose="Compares each deposit product's net flow over the last three months with the six months before and the same months a year earlier, names the rate move behind it, and says who left against the base rate.",
        schedule="0 6 * * 1",
        query_keys=[
            "deposit_net_flow_by_product_month",
            "outflow_summary",
            "outflow_customers",
            "product_holder_profile",
            "interest_rates",
        ],
        evaluate=lambda ctx: _deposit_outflow(ctx, policy_rate),
        resolve=lambda ctx, key, raised: _deposit_outflow_resolved(ctx, key, raised),
    )


# ---------------------------------------------------------------------------------------------
def _maturity_wall(ctx: AgentContext) -> list[FindingDraft]:
    rows = ctx.run("maturing_balance_by_month", {"as_of": ctx.as_of})
    ahead = [months_before(ctx.as_of, -(i + 1)) for i in range(6)]
    behind = trailing(ctx.as_of, 12, 0)
    books = ctx.run("book_balance_at_month", {"month": ctx.as_of})
    book = books[0] if books else None
    rates = ctx.run("interest_rates")

    def index_now(key: str) -> float | int:
        return n(
            next(
                (r for r in rates if r.get("month") == ctx.as_of and js(r.get("rate_key")).lower() == key.lower()), {}
            ).get("rate_pct")
        )

    out: list[FindingDraft] = []
    for collateral in distinct([js(r.get("collateral_type")) for r in rows]):
        series = [r for r in rows if r.get("collateral_type") == collateral]
        ahead_rows = [r for r in series if js(r.get("maturity_month")) in ahead]
        ahead_balloon = sum_of(ahead_rows, "balloon")
        ahead_outstanding = sum_of(ahead_rows, "outstanding")
        behind_rows = [r for r in series if js(r.get("maturity_month")) in behind]
        pace = sum_of(behind_rows, "outstanding") / 2
        if ahead_balloon < 20_000_000 or ahead_outstanding < 1.8 * max(pace, 1):
            continue
        pace_text = (
            f"{ctx.fmt.num(ahead_outstanding / pace, 1)}x the recent pace"
            if pace >= 1_000_000
            else "against almost nothing maturing in the past year"
        )
        fixed_balloon = sum_of(ahead_rows, "fixed_balloon")
        loans = ctx.run(
            "loans_maturing_window",
            {"as_of": ctx.as_of, "month_from": ahead[0], "month_to": ahead[5], "collateral": collateral, "limit": 25},
        )
        with_reset = [
            {
                **lo,
                "renewal_coupon_pct": float(
                    to_fixed(index_now(js(lo.get("index_name") or "sofr")) + n(lo.get("margin_pct")), 2)
                ),
            }
            for lo in loans
        ]
        avg_current = mean([n(lo.get("current_coupon_pct")) for lo in loans])
        avg_renewal = mean([n(lo.get("renewal_coupon_pct")) for lo in with_reset])
        office = collateral == "office"
        concentration = (
            (n(book.get("office_balance")) if book else 0) / max(n(book.get("cre_balance")) if book else 0, 1)
            if office
            else None
        )
        out.append(
            FindingDraft(
                thread_key=collateral,
                severity="act" if fixed_balloon > 0.5 * ahead_balloon else "watch",
                as_of_month=ctx.as_of,
                title=f"{ctx.fmt.money_compact(ahead_balloon)} of {title(collateral)} balloons fall due in {ctx.fmt.month(ahead[0])} to {ctx.fmt.month(ahead[5])}, {pace_text}",
                explanation=f"{js(len(loans) if loans else len(ahead_rows))} {title(collateral)} loans mature between {ctx.fmt.month(ahead[0])} and {ctx.fmt.month(ahead[5])} with {ctx.fmt.money(ahead_outstanding)} outstanding today, of which {ctx.fmt.money(ahead_balloon)} is balloon principal that has to be refinanced or repaid; over the past year {ctx.fmt.money(pace)} per six months matured. {ctx.fmt.money(fixed_balloon)} of the balloons sit on fixed coupons that will renew near {ctx.fmt.num(avg_renewal, 2)}% against {ctx.fmt.num(avg_current, 2)}% today: the reset shock is on the fixed loans, the floating ones have already repriced. Loan-to-value in the list is at origination; office values have moved since. There is no debt-service coverage in the data, so the test at renewal is a conversation, not a number.{f' Office is {ctx.fmt.pct(concentration)} of commercial real estate exposure.' if concentration is not None else ''}",
                proposal=f"Open renewal conversations now with the borrowers in the list, largest fixed-coupon balloon first, and ask for current rent rolls so coverage at the renewal coupon can be tested before the maturity date. Offer term extensions only where coverage holds at {ctx.fmt.num(avg_renewal, 1)}%.{f' Hold office at or below 20% of commercial real estate exposure (currently {ctx.fmt.pct(concentration if concentration is not None else 0)}) until the wall has passed.' if office else ''}",
                evidence=[
                    evidence("Balloon principal due in six months", ctx.fmt.money(ahead_balloon)),
                    evidence("Outstanding on those loans today", ctx.fmt.money(ahead_outstanding)),
                    evidence("Matured per six months, past year", ctx.fmt.money(pace)),
                    evidence("Balloons on fixed coupons", ctx.fmt.money(fixed_balloon)),
                    evidence(
                        "Average coupon today / at renewal",
                        f"{ctx.fmt.num(avg_current, 2)}% / {ctx.fmt.num(avg_renewal, 2)}%",
                    ),
                    evidence(
                        "Index today",
                        f"SOFR {ctx.fmt.num(index_now('sofr'), 2)}%, prime {ctx.fmt.num(index_now('prime'), 2)}%",
                    ),
                    *(
                        [evidence("Office share of CRE", ctx.fmt.pct(concentration))]
                        if concentration is not None
                        else []
                    ),
                ],
                rows=with_reset,
                query_keys=[
                    "maturing_balance_by_month",
                    "loans_maturing_window",
                    "book_balance_at_month",
                    "interest_rates",
                ],
            )
        )
    return out


maturity_wall_watch = AgentDefinition(
    key="maturity_wall_watch",
    name="Maturity wall watch",
    purpose="Looks six months ahead for a collateral type whose balloon balances bunch up, counts outstanding balance rather than original amount, and lists the loans with the coupon they will reprice to.",
    schedule="0 6 * * 1",
    query_keys=["maturing_balance_by_month", "loans_maturing_window", "book_balance_at_month", "interest_rates"],
    evaluate=_maturity_wall,
    resolve=lambda ctx, key, raised: _maturity_wall_resolved(ctx, key),
)


# ---------------------------------------------------------------------------------------------
# a bank's words for the fraud agent: one text for every family, or one per family with "*" for the rest
FamilyText = str | Mapping[str, str]


def _for_family(text: FamilyText, family: str) -> str:
    return text if isinstance(text, str) else text.get(family, text.get("*", ""))


def _fraud_wave(ctx: AgentContext, proposal: FamilyText, explanation_note: FamilyText) -> list[FindingDraft]:
    rows = ctx.run("fraud_rate_by_cohort")
    out: list[FindingDraft] = []
    combos = distinct([f"{js(r.get('family'))}|{js(r.get('cohort'))}" for r in rows])
    for combo in combos:
        family, cohort = combo.split("|", 1)
        series = [r for r in rows if r.get("family") == family and r.get("cohort") == cohort]
        current = next((r for r in series if r.get("month") == ctx.as_of), None)
        if current is None or n(current.get("cases")) < 5:
            continue
        # baseline: trailing six months, excluding any month that was itself a spike against its own past
        past = [r for r in series if js(r.get("month")) < ctx.as_of]
        base_months = trailing(ctx.as_of, 6)
        base_rows = [r for r in past if js(r.get("month")) in base_months]
        naive_mean = mean([n(r.get("cases")) for r in base_rows])
        clean = [r for r in base_rows if n(r.get("cases")) < 2 * max(naive_mean, 1)]
        base_cases = mean([n(r.get("cases")) for r in clean])
        base_loss = mean([n(r.get("loss")) for r in clean])
        last_year = next((r for r in series if r.get("month") == months_before(ctx.as_of, 12)), None)
        cases = n(current.get("cases"))
        loss = n(current.get("loss"))
        if base_cases == 0 or cases < 2 * base_cases or loss < 1.5 * max(base_loss, 1):
            continue
        if last_year and n(last_year.get("cases")) >= 0.8 * cases:
            continue  # the same month last year looked like this: seasonal
        listed = ctx.run("fraud_cases_in_month", {"month": ctx.as_of, "family": family, "limit": 40})
        in_cohort = len(listed)
        counts: dict[str, int] = {}
        for r in listed:
            counts[js(r.get("channel"))] = counts.get(js(r.get("channel")), 0) + 1
        channels = sorted(counts.items(), key=lambda kv: -kv[1])
        customer_reported = n(current.get("customer_reported"))
        per_thousand = n(current.get("cases_per_1000"))
        base_per_thousand = mean([n(r.get("cases_per_1000")) for r in clean])
        channel_text = (
            f"{js(channels[0][1])} of {js(in_cohort)} listed cases came over {channels[0][0].replace('_', ' ')}."
            if channels
            else ""
        )
        out.append(
            FindingDraft(
                thread_key=f"{family}:{cohort}",
                severity="act" if cases > 3 * base_cases else "watch",
                as_of_month=ctx.as_of,
                # the multiple is the one the trigger and the severity judge, on case counts; the rate is context (CAU-2180)
                title=f"{title(family)} fraud on {cohort} ran at {ctx.fmt.num(per_thousand, 1)} cases per {ctx.fmt.int(1000)} accounts in {ctx.fmt.month(ctx.as_of)} against {ctx.fmt.num(base_per_thousand, 1)} before; {ctx.fmt.num(cases / base_cases, 1)}x the usual monthly cases, spike months excluded; {ctx.fmt.money_compact(loss)} lost",
                explanation=f"{js(cases)} {title(family)} cases hit {cohort} in {ctx.fmt.month(ctx.as_of)} ({ctx.fmt.num(per_thousand, 1)} per {ctx.fmt.int(1000)} open accounts, against {ctx.fmt.num(base_per_thousand, 1)} over the previous six months, spike months excluded), with {ctx.fmt.money(n(current.get('attempted')))} attempted and {ctx.fmt.money(loss)} lost after {ctx.fmt.money(n(current.get('recovered')))} recovered. {channel_text} {js(customer_reported)} {'was' if customer_reported == 1 else 'were'} reported by the customer rather than caught by a rule or model. Months are occurrence months; reports arrive days to weeks later, so the current month is still filling.{_for_family(explanation_note, family)}",
                proposal=_for_family(proposal, family).replace("{thousand}", ctx.fmt.int(1000)),
                evidence=[
                    evidence("Cases this month", js(cases)),
                    evidence(
                        f"Cases per {ctx.fmt.int(1000)} open accounts, now / before",
                        f"{ctx.fmt.num(per_thousand, 1)} / {ctx.fmt.num(base_per_thousand, 1)}",
                    ),
                    evidence(
                        "Attempted / lost / recovered",
                        f"{ctx.fmt.money(n(current.get('attempted')))} / {ctx.fmt.money(loss)} / {ctx.fmt.money(n(current.get('recovered')))}",
                    ),
                    evidence("Loss, trailing average per month", ctx.fmt.money(base_loss)),
                    evidence("Reported by the customer", f"{js(customer_reported)} of {js(cases)}"),
                    evidence("Main channel", channels[0][0].replace("_", " ") if channels else "n/a"),
                    evidence("Same month last year", f"{js(n(last_year.get('cases')))} cases" if last_year else "n/a"),
                ],
                rows=listed,
                query_keys=["fraud_rate_by_cohort", "fraud_cases_in_month"],
            )
        )
    return out


def fraud_wave_watch(proposal: FamilyText, explanation_note: FamilyText = "") -> AgentDefinition:
    """The agent with the bank's own proposal (`{thousand}` is written as 1,000 in the bank's digits) and an
    optional sentence closing the explanation; both are the bank's words, declared in its agents.py, one
    text for every fraud family or one per family (CAU-2195: a takeover wave is not answered with Positive Pay)."""
    return AgentDefinition(
        key="fraud_wave_watch",
        name="Fraud wave watch",
        purpose="Watches each fraud type family in each account cohort against its own trailing six months, on cases and on loss, per thousand open accounts, and names the customers hit.",
        schedule="0 */6 * * *",
        query_keys=["fraud_rate_by_cohort", "fraud_cases_in_month"],
        evaluate=lambda ctx: _fraud_wave(ctx, proposal, explanation_note),
        resolve=lambda ctx, key, raised: _fraud_wave_resolved(ctx, key, raised),
    )


# ---------------------------------------------------------------------------------------------
# Resolutions (CAU-2195): the runner asks for these only for a subject the rule above no longer raises
# at `ctx.as_of`. Each reads the rule's own figures for the subject and says which of its tests no
# longer holds; the sentence quotes only the figure and the evidence beside it (the runner's guard).
def _deposit_outflow_resolved(ctx: AgentContext, product: str, raised: str) -> ResolutionDraft | None:
    """The outflow is judged against the baseline the raising finding used (its six months before the three
    recent ones), not the run's own: a shock rolls into a moving baseline and would ease against itself."""
    series = [r for r in ctx.run("deposit_net_flow_by_product_month") if js(r.get("product")) == product]
    recent = trailing(ctx.as_of, 3, 0)
    base = trailing(raised, 6, 3)
    rec = [n(r.get("net_flow")) for r in series if js(r.get("month")) in recent]
    bas = [n(r.get("net_flow")) for r in series if js(r.get("month")) in base]
    if not raised or len(rec) < 3 or len(bas) < 3:
        return None
    rec_mean = mean(rec)
    base_mean = mean(bas)
    balance = n(next((r for r in series if r.get("month") == ctx.as_of), {}).get("end_balance"))
    period = f"{ctx.fmt.month(recent[2])} to {ctx.fmt.month(ctx.as_of)}"
    figure = evidence(f"Net flow per month, {period}", ctx.fmt.money_compact(rec_mean))
    if rec_mean >= 0:
        return ResolutionDraft(
            as_of_month=ctx.as_of,
            figure=figure,
            sentence=f"{title(product)} net flow is back above zero, {ctx.fmt.money_compact(rec_mean)} a month over {period}",
        )
    if base_mean - rec_mean >= 0.004 * balance:
        return None  # still an outflow the watch would raise against the baseline it was raised on
    before = f"{ctx.fmt.month(base[5])} to {ctx.fmt.month(base[0])}"
    tolerance = ctx.fmt.money_compact(0.004 * balance)
    share = ctx.fmt.pct(0.004, 2)
    return ResolutionDraft(
        as_of_month=ctx.as_of,
        figure=figure,
        sentence=f"{title(product)} net flow runs at {ctx.fmt.money_compact(rec_mean)} a month over {period}, within {tolerance} ({share} of the book) of the {ctx.fmt.money_compact(base_mean)} a month of {before}, the baseline the watch raised it against",
        evidence=[
            evidence(
                f"Baseline it was raised against, {before}; the watch raises at {tolerance} ({share} of the book) more outflow",
                ctx.fmt.money_compact(base_mean),
            ),
        ],
    )


def _maturity_wall_resolved(ctx: AgentContext, collateral: str) -> ResolutionDraft | None:
    series = [
        r
        for r in ctx.run("maturing_balance_by_month", {"as_of": ctx.as_of})
        if js(r.get("collateral_type")) == collateral
    ]
    ahead = [months_before(ctx.as_of, -(i + 1)) for i in range(6)]
    behind = trailing(ctx.as_of, 12, 0)
    ahead_rows = [r for r in series if js(r.get("maturity_month")) in ahead]
    ahead_balloon = sum_of(ahead_rows, "balloon")
    ahead_outstanding = sum_of(ahead_rows, "outstanding")
    pace = sum_of([r for r in series if js(r.get("maturity_month")) in behind], "outstanding") / 2
    window = f"{ctx.fmt.month(ahead[0])} to {ctx.fmt.month(ahead[5])}"
    month = ctx.fmt.month(ctx.as_of)
    # a wall that clears by falling due has not gone away: the balloons maturing now are named, and how each was
    # settled (repaid, refinanced, extended) is not in the data
    due_now = ctx.fmt.money_compact(sum_of([r for r in series if js(r.get("maturity_month")) == ctx.as_of], "balloon"))
    head = (
        f"The {title(collateral)} wall is falling due rather than cleared: {due_now} of balloons mature in {month} and "
        f"{ctx.fmt.money_compact(ahead_balloon)} in {window}"
    )
    tail = "; how each was settled is not in the data"
    now = evidence(f"Balloon principal maturing in {month}", due_now)
    if ahead_balloon < 20_000_000:
        floor = ctx.fmt.money_compact(20_000_000)
        return ResolutionDraft(
            as_of_month=ctx.as_of,
            figure=evidence(
                f"Balloon principal due {window} (the watch raises at {floor})", ctx.fmt.money_compact(ahead_balloon)
            ),
            sentence=f"{head}, under the watch's {floor} floor for a wall{tail}",
            evidence=[now],
        )
    if ahead_outstanding < 1.8 * max(pace, 1):
        ratio = ctx.fmt.num(ahead_outstanding / max(pace, 1), 1)
        return ResolutionDraft(
            as_of_month=ctx.as_of,
            figure=evidence(f"Balloon principal due {window}", ctx.fmt.money_compact(ahead_balloon)),
            sentence=f"{head}, {ratio}x the recent pace, under the {ctx.fmt.num(1.8, 1)}x the watch calls a wall{tail}",
            evidence=[
                now,
                evidence(f"Against the recent pace (the watch raises at {ctx.fmt.num(1.8, 1)}x)", f"{ratio}x"),
            ],
        )
    return None


def _fraud_wave_silent(series: list[Row], month: str) -> dict[str, float | int] | None:
    """The rule of `_fraud_wave` for one month of one cohort: None when it fires, else the figures and the
    test that failed (`floor`, `cases`, `loss`, `seasonal`, or `no_base`)."""
    current = next((r for r in series if r.get("month") == month), None)
    cases = n(current.get("cases")) if current else 0
    out: dict[str, float | int] = {
        "cases": cases,
        "loss": n(current.get("loss")) if current else 0,
        "attempted": n(current.get("attempted")) if current else 0,
        "recovered": n(current.get("recovered")) if current else 0,
        # from the row's own counts: the query's `cases_per_1000` is already rounded to two decimals
        "per_1000": cases * 1000 / max(n(current.get("open_accounts")), 1) if current else 0,
    }
    if cases < 5:
        return {**out, "test": 0}
    base_rows = [r for r in series if js(r.get("month")) in trailing(month, 6)]
    naive_mean = mean([n(r.get("cases")) for r in base_rows])
    clean = [r for r in base_rows if n(r.get("cases")) < 2 * max(naive_mean, 1)]
    base_cases = mean([n(r.get("cases")) for r in clean])
    base_loss = mean([n(r.get("loss")) for r in clean])
    out = {**out, "base_cases": base_cases, "base_loss": base_loss}
    if base_cases == 0:
        return {**out, "test": 4}
    if cases < 2 * base_cases:
        return {**out, "test": 1}
    if out["loss"] < 1.5 * max(base_loss, 1):
        return {**out, "test": 2}
    last_year = next((r for r in series if r.get("month") == months_before(month, 12)), None)
    if last_year and n(last_year.get("cases")) >= 0.8 * cases:
        return {**out, "test": 3, "year_ago": n(last_year.get("cases"))}
    return None


def _fraud_wave_resolved(ctx: AgentContext, key: str, raised: str) -> ResolutionDraft | None:
    """A wave is over when the rule stays silent two months running after the month that raised it: the
    run month alone is the youngest and still filling, so the month before it must be quiet too."""
    family, cohort = key.split(":", 1)
    prior = months_before(ctx.as_of, 1)
    if not raised or prior <= raised:
        return None
    series = [r for r in ctx.run("fraud_rate_by_cohort") if r.get("family") == family and r.get("cohort") == cohort]
    now = _fraud_wave_silent(series, ctx.as_of)
    before = _fraud_wave_silent(series, prior)
    if now is None or before is None or now["test"] == 4:
        return None
    month = ctx.fmt.month(ctx.as_of)
    head = f"{title(family)} fraud on {cohort}"
    cases = now["cases"]
    figure = evidence(f"Cases in {month} (the watch raises at 5)", ctx.fmt.int(cases))
    prior_cases = evidence(f"Cases in {ctx.fmt.month(prior)}", ctx.fmt.int(before["cases"]))
    rate = evidence(f"Cases per {ctx.fmt.int(1000)} open accounts, {month}", ctx.fmt.num(now["per_1000"], 1))
    money = evidence(
        f"Attempted / lost / recovered, {month}",
        f"{ctx.fmt.money(now['attempted'])} / {ctx.fmt.money(now['loss'])} / {ctx.fmt.money(now['recovered'])}",
    )
    test = int(now["test"])
    if test == 0:
        why = "under the watch's floor of 5 cases a month"
        rule = None
    elif test == 1:
        multiple = ctx.fmt.num(cases / now["base_cases"], 1)
        why = f"{multiple}x the {ctx.fmt.num(now['base_cases'], 1)} a month before, under the 2x that raises a wave"
        rule = evidence(
            f"Against the {ctx.fmt.num(now['base_cases'], 1)} a month before, spike months excluded", f"{multiple}x"
        )
    elif test == 2:
        why = f"a loss under {ctx.fmt.num(1.5, 1)}x the {ctx.fmt.money(now['base_loss'])} a month before"
        rule = evidence(
            "Loss a month before, spike months excluded",
            f"{ctx.fmt.money(now['base_loss'])}; the watch needs {ctx.fmt.num(1.5, 1)}x",
        )
    else:
        year_ago = ctx.fmt.int(now["year_ago"])
        why = f"close to the {year_ago} of the same month a year earlier, so seasonal"
        rule = evidence("Same month last year", year_ago)
    count = f"{ctx.fmt.int(before['cases'])} {'case' if before['cases'] == 1 else 'cases'} in {ctx.fmt.month(prior)} and {ctx.fmt.int(cases)} in {month}"
    said = (
        f"{head} had no cases in {ctx.fmt.month(prior)} or {month}"
        if cases == 0 and before["cases"] == 0
        else f"{head} ran {count} ({rate.value} per {ctx.fmt.int(1000)} accounts, {ctx.fmt.money(now['loss'])} lost in {month})"
    )
    return ResolutionDraft(
        as_of_month=ctx.as_of,
        figure=figure,
        sentence=f"{said}, {why}; {month} is still filling",
        evidence=[prior_cases, rate, money, *([rule] if rule else [])],
    )
