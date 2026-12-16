"""
Cauchy Bank's prepared dashboards: the three questions My dashboards suggests to a new user, and what the
builder without a model assembles for each from the bank's saved queries (bookdesk/dashboards/prepared.py).
"""

from __future__ import annotations

from bookdesk.dashboards.prepared import PreparedDashboard, PreparedTile
from bookdesk.dashboards.spec import DashboardContext, Encoding, TileContext, TileFormat

LAST_MONTH = "The last month of the run's data, the month before the run."
WINDOW = "Every month of the data window, up to the run's month."

PREPARED: list[PreparedDashboard] = [
    PreparedDashboard(
        question="Is the savings book still leaving since the rate cut?",
        keywords=["savings", "leaving", "rate", "cut", "flow", "outflow", "competitor"],
        title="Savings net flow against the gap to the competitor's rate",
        reading="Read as the savings book's monthly net flow next to our savings rate and the competitor's: "
        "the bars show when the money left, the lines what the gap was at the time.",
        context=DashboardContext(
            purpose="Whether savings money keeps leaving as the gap to the competitor's rate widens, "
            "for the deposits owner.",
            how_to_read="Net flow below zero is money leaving; read it against the rate gap in the same month.",
            caveats=["The competitor's rate is one market series, not every competitor."],
        ),
        tiles=[
            PreparedTile(
                tile_id="net_flow_last",
                title="Savings net flow, last month",
                chart="kpi",
                query_key="savings_flow_vs_rate_gap",
                encoding=Encoding(value="net_flow"),
                format=TileFormat(unit="money"),
                context=TileContext(
                    computed="Money paid into savings accounts minus money taken out, in the month.",
                    columns=["net_flow"],
                    window=LAST_MONTH,
                    unit="The bank's currency.",
                    direction="higher",
                    how_to_read="Below zero, more money left the savings book than came in.",
                ),
            ),
            PreparedTile(
                tile_id="rate_gap",
                title="Gap to the competitor's savings rate, in percentage points",
                chart="kpi",
                query_key="savings_flow_vs_rate_gap",
                encoding=Encoding(value="rate_gap"),
                format=TileFormat(unit="number", digits=2),
                context=TileContext(
                    computed="The competitor's savings rate minus ours.",
                    columns=["rate_gap"],
                    window=LAST_MONTH,
                    unit="Percentage points.",
                    direction="lower",
                    how_to_read="The wider the gap, the more a saver gains by moving.",
                ),
            ),
            PreparedTile(
                tile_id="net_flow",
                title="Savings net flow by month: below zero is money leaving",
                chart="month_bars",
                query_key="savings_flow_vs_rate_gap",
                encoding=Encoding(x="month", y=["net_flow"]),
                format=TileFormat(unit="money"),
                context=TileContext(
                    computed="Money paid into savings accounts minus money taken out, per month.",
                    columns=["month", "net_flow"],
                    window=WINDOW,
                    unit="The bank's currency.",
                    direction="higher",
                    how_to_read="Each bar is one month's flow; a run of bars below zero is a sustained outflow.",
                ),
            ),
            PreparedTile(
                tile_id="rates",
                title="Our savings rate against the competitor's, by month",
                chart="month_line",
                query_key="savings_flow_vs_rate_gap",
                encoding=Encoding(x="month", y=["savings_rate", "market_rate"]),
                format=TileFormat(unit="points", digits=2),
                context=TileContext(
                    computed="The bank's savings rate and the competitor's, per month.",
                    columns=["month", "savings_rate", "market_rate"],
                    window=WINDOW,
                    unit="Percent per year.",
                    direction="neither",
                    how_to_read="The distance between the two lines is the gap of the KPI above.",
                ),
            ),
        ],
        layout=[["net_flow_last", "rate_gap"], ["net_flow", "rates"]],
    ),
    PreparedDashboard(
        # the suggestion the team builds live: "Who is the fraud wave aimed at?" asks for a rate comparison over a
        # handful of cases that the team could not title honestly on acc (2026-10-20); this one passed live in 137 s
        question="How much is fraud costing us each month, and which fraud types drive it?",
        keywords=["fraud", "costing", "month", "types", "drive", "scam", "cases", "losses"],
        title="Fraud cases by type and the money lost, by month",
        reading="Read as the fraud cases per month by type, so the scam that carries the wave stands out, the "
        "rate per 1,000 payment accounts for new accounts against older ones, and the money lost per month.",
        context=DashboardContext(
            purpose="Which kind of fraud the wave is made of and what it costs, for the fraud owner.",
            how_to_read="Read the type bands against the loss bars of the same month.",
        ),
        tiles=[
            PreparedTile(
                tile_id="cases_last",
                title="Fraud cases, last month",
                chart="kpi",
                query_key="fraud_new_payment_accounts",
                encoding=Encoding(value="cases"),
                format=TileFormat(unit="count"),
                context=TileContext(
                    computed="Fraud cases opened in the month.",
                    columns=["cases"],
                    window=LAST_MONTH,
                    unit="Cases.",
                    direction="lower",
                    how_to_read="All fraud types together.",
                ),
            ),
            PreparedTile(
                tile_id="loss_last",
                title="Lost to fraud, last month",
                chart="kpi",
                query_key="fraud_new_payment_accounts",
                encoding=Encoding(value="loss"),
                format=TileFormat(unit="money"),
                context=TileContext(
                    computed="Fraud losses booked in the month, after recoveries.",
                    columns=["loss"],
                    window=LAST_MONTH,
                    unit="The bank's currency.",
                    direction="lower",
                    how_to_read="Money the bank or its customers did not get back.",
                ),
            ),
            PreparedTile(
                tile_id="by_type",
                title="Fraud cases by type, by month: which scams carry the wave",
                chart="month_area",
                query_key="fraud_by_month_type",
                encoding=Encoding(x="month", y=["cases"], series="fraud_type"),
                format=TileFormat(unit="count"),
                context=TileContext(
                    computed="Fraud cases per month, stacked by fraud type.",
                    columns=["month", "fraud_type", "cases"],
                    window="Every month with a case.",
                    unit="Cases.",
                    direction="lower",
                    how_to_read="The top of the stack is all cases; the widest band is the type the wave is made of.",
                ),
            ),
            PreparedTile(
                tile_id="cohort_rate",
                title="Fraud cases per 1,000 payment accounts, accounts under six months against older ones",
                chart="month_line",
                query_key="fraud_rate_by_cohort",
                encoding=Encoding(x="month", y=["cases_per_1000"], series="cohort"),
                format=TileFormat(unit="per_1000", digits=1),
                context=TileContext(
                    computed="Fraud cases per 1,000 open payment accounts per month, by the account's age; the "
                    "fraud families share one denominator per cohort and month, so their rates add up.",
                    columns=["month", "cohort", "cases_per_1000"],
                    window="Every month since payment accounts launched.",
                    unit="Cases per 1,000 open accounts.",
                    direction="lower",
                    how_to_read="A rate, so the two groups compare whatever their size; a group appears once its "
                    "first accounts exist.",
                ),
            ),
            PreparedTile(
                tile_id="loss",
                title="Money lost to fraud by month",
                chart="month_bars",
                query_key="fraud_new_payment_accounts",
                encoding=Encoding(x="month", y=["loss"]),
                format=TileFormat(unit="money"),
                context=TileContext(
                    computed="Fraud losses per month, after recoveries.",
                    columns=["month", "loss"],
                    window="Every month with a case since payment accounts launched.",
                    unit="The bank's currency.",
                    direction="lower",
                    how_to_read="Each bar is one month's loss.",
                ),
            ),
        ],
        layout=[["cases_last", "loss_last"], ["by_type", "cohort_rate"], ["loss"]],
    ),
    PreparedDashboard(
        question="Which interest-only borrowers fail affordability at maturity?",
        keywords=["interest-only", "interest", "only", "affordability", "fail", "maturity", "borrowers", "mortgage"],
        title="Interest-only mortgages that fail the affordability test at maturity",
        reading="Read as the interest-only mortgages maturing after the borrower's pension age, tested at maturity "
        "income: how many fail, how many of those reset within two years, and the borrowers to call first.",
        context=DashboardContext(
            purpose="Which interest-only borrowers cannot carry their mortgage at maturity, for the mortgage owner.",
            how_to_read="The KPIs size the cohort; the table lists the borrowers in the order to call them.",
            caveats=["Income at maturity is an estimate; the test uses the 10-year mortgage rate of the run's month."],
        ),
        tiles=[
            PreparedTile(
                tile_id="tested",
                title="Interest-only loans tested at maturity",
                chart="kpi",
                query_key="interest_only_affordability_summary",
                parameters={"as_of": "{as_of}"},
                encoding=Encoding(value="tested"),
                format=TileFormat(unit="count"),
                context=TileContext(
                    computed="Interest-only mortgages that mature after the borrower's pension age, by 2040.",
                    columns=["tested"],
                    window="Balances at the run's month.",
                    unit="Loans.",
                    direction="neither",
                    how_to_read="The cohort the other figures are a part of.",
                ),
            ),
            PreparedTile(
                tile_id="failing",
                title="Fail a 15-year repayment at maturity income",
                chart="kpi",
                query_key="interest_only_affordability_summary",
                parameters={"as_of": "{as_of}"},
                encoding=Encoding(value="failing"),
                format=TileFormat(unit="count"),
                context=TileContext(
                    computed="Tested loans whose 15-year annuity payment exceeds 30% of the income at maturity.",
                    columns=["failing"],
                    window="Balances at the run's month.",
                    unit="Loans.",
                    direction="lower",
                    how_to_read="The list to call.",
                ),
            ),
            PreparedTile(
                tile_id="failing_balance",
                title="Balance of the loans that fail",
                chart="kpi",
                query_key="interest_only_affordability_summary",
                parameters={"as_of": "{as_of}"},
                encoding=Encoding(value="failing_balance"),
                format=TileFormat(unit="money"),
                context=TileContext(
                    computed="Outstanding balance of the loans that fail the 15-year test.",
                    columns=["failing_balance"],
                    window="Balances at the run's month.",
                    unit="The bank's currency.",
                    direction="lower",
                    how_to_read="The exposure behind the failing count.",
                ),
            ),
            PreparedTile(
                tile_id="failing_interest_only",
                title="Cannot carry the interest alone",
                chart="kpi",
                query_key="interest_only_affordability_summary",
                parameters={"as_of": "{as_of}"},
                encoding=Encoding(value="failing_interest_only"),
                format=TileFormat(unit="count"),
                context=TileContext(
                    computed="Tested loans whose interest alone exceeds 30% of the income at maturity.",
                    columns=["failing_interest_only"],
                    window="Balances at the run's month.",
                    unit="Loans.",
                    direction="lower",
                    how_to_read="The elevated-risk tier of the failing count.",
                ),
            ),
            PreparedTile(
                tile_id="failing_reset",
                title="Fail, with a fixed-rate reset inside 24 months",
                chart="kpi",
                query_key="interest_only_affordability_summary",
                parameters={"as_of": "{as_of}"},
                encoding=Encoding(value="failing_reset_24m"),
                format=TileFormat(unit="count"),
                context=TileContext(
                    computed="Failing loans whose fixed-rate period ends within 24 months of the run's month.",
                    columns=["failing_reset_24m"],
                    window="The 24 months after the run's month.",
                    unit="Loans.",
                    direction="lower",
                    how_to_read="The first group to call: the reset is the natural moment to talk.",
                ),
            ),
            PreparedTile(
                tile_id="to_call",
                title="The 20 interest-only borrowers with the highest payment to income at maturity",
                chart="table",
                query_key="interest_only_affordability",
                parameters={"as_of": "{as_of}", "limit": 20},
                max_rows=20,
                encoding=Encoding(
                    columns=[
                        "last_name",
                        "age_at_maturity",
                        "intermediary",
                        "outstanding",
                        "maturity_date",
                        "payment_to_income",
                        "customer_id",
                    ]
                ),
                format=TileFormat(
                    unit="text",
                    column_units={"age_at_maturity": "count", "outstanding": "money", "payment_to_income": "share"},
                ),
                context=TileContext(
                    computed="The tested borrowers, ranked by the 15-year annuity payment as a share of the income "
                    "at maturity.",
                    columns=["customer_id", "intermediary", "outstanding", "payment_to_income"],
                    window="Balances and the 10-year rate at the run's month.",
                    unit="Per borrower: the bank's currency, payment to income as a share.",
                    direction="lower",
                    how_to_read="Call from the top; above 30% the borrower fails the test. The intermediary is "
                    "who to call with.",
                ),
            ),
        ],
        layout=[["tested", "failing", "failing_balance"], ["failing_interest_only", "failing_reset"], ["to_call"]],
    ),
]
