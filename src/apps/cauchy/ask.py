"""Cauchy Bank's scripted Ask questions: the curated answers without a model, and the model's worked examples.

Each summary states figures the SQL aggregates over the whole set its question names, in Cauchy's locale, and a
list cut by a LIMIT says "the top N of M" (CAU-2221, the rule in `docs/stories/CAU-2221.md`)."""

from __future__ import annotations

from pathlib import Path

from bookdesk.agents.types import make_format, n, sum_of
from bookdesk.api_types import Row
from bookdesk.genie.curated_genie import CuratedQuestion, top_of
from bookdesk.profiles import load_profile

FMT = make_format(load_profile(Path(__file__).parent).currency)
LIVE = "('current', 'delinquent')"  # a loan still on the book: neither paid off nor charged off
MOVERS_TOP, INTEREST_ONLY_TOP, CANDIDATES_TOP = 20, 50, 50


def _movers(rows: list[Row]) -> str:
    if not rows:
        return "No affluent customer who still holds a mortgage moved savings to a competitor since the November 2025 rate cut."
    total = n(rows[0].get("customers"))
    return (
        f"{FMT.int(total)} affluent customers who still hold a mortgage moved {FMT.money(n(rows[0].get('moved_out_total')))} "
        f"to competitors since the November 2025 rate cut; the table shows {top_of(MOVERS_TOP, total, FMT)} by amount moved, "
        f"led by {FMT.money(n(rows[0].get('moved_out')))}."
    )


def _adoption(rows: list[Row]) -> str:
    if not rows:
        return "No payment account has been opened yet."
    return (
        f"{FMT.int(sum_of(rows, 'customers'))} customers opened a payment account from "
        f"{FMT.month(str(rows[0].get('month')))} to {FMT.month(str(rows[-1].get('month')))}."
    )


def _interest_only(rows: list[Row]) -> str:
    if not rows:
        return "No live interest-only mortgage of a borrower aged 55 or over matures by the end of 2032."
    total = n(rows[0].get("loans"))
    return (
        f"{FMT.int(total)} live interest-only mortgages of borrowers aged 55 or over mature by the end of 2032, "
        f"{FMT.money(n(rows[0].get('amount_total')))} at origination; the table shows "
        f"{top_of(INTEREST_ONLY_TOP, total, FMT)}, earliest maturity first."
    )


def _energy(rows: list[Row]) -> str:
    if not rows:
        return "No live mortgage carries energy label D to G."
    first = rows[0]
    return (
        f"{FMT.int(n(first.get('loans_d_to_g')))} live mortgages carry energy label D to G, "
        f"{FMT.money(n(first.get('outstanding_d_to_g')))} outstanding in {FMT.month(str(first.get('month')))}, "
        f"{FMT.pct(n(first.get('share_of_book')))} of the {FMT.money(n(first.get('book_outstanding')))} mortgage book; "
        f"under 80% of today's property value these loans have {FMT.money(n(first.get('headroom_d_to_g')))} of headroom, "
        f"and {FMT.int(n(first.get('with_headroom_d_to_g')))} of them at least {FMT.money(20000)} each."
    )


def _fraud(rows: list[Row]) -> str:
    if not rows:
        return "No fraud case on the book."
    peak = max(rows, key=lambda r: n(r.get("loss")))
    total, on_payment = n(rows[0].get("loss_total")), n(rows[0].get("loss_on_payment_total"))
    share = (
        "all of it on payment accounts" if on_payment == total else f"{FMT.money(on_payment)} of it on payment accounts"
    )
    return (
        f"Fraud cost {FMT.money(total)} from {FMT.month(str(rows[0].get('month')))} to {FMT.month(str(rows[-1].get('month')))}, "
        f"{share}; the worst month, {FMT.month(str(peak.get('month')))}, lost {FMT.money(n(peak.get('loss')))} over "
        f"{FMT.int(n(peak.get('cases')))} cases, {FMT.int(n(peak.get('on_payment_accounts')))} of them on payment accounts."
    )


def _candidates(rows: list[Row]) -> str:
    if not rows:
        return "No customer holds three or more products without a payment account."
    total = n(rows[0].get("customers"))
    return (
        f"{FMT.int(total)} current customers hold three or more products and no payment account; the table shows "
        f"{top_of(CANDIDATES_TOP, total, FMT)}, most products first."
    )


QUESTIONS: list[CuratedQuestion] = [
    CuratedQuestion(
        question="Which affluent customers moved savings out after the rate cut and still hold a mortgage?",
        keywords=["affluent", "moved", "savings", "out", "rate", "cut", "mortgage"],
        # the cut is November 2025 (story_events CB-E2)
        sql=f"""SELECT customer_id, first_name, last_name, city, ROUND(moved) AS moved_out,
       COUNT(*) OVER () AS customers, ROUND(SUM(moved) OVER ()) AS moved_out_total
FROM (SELECT c.customer_id, c.first_name, c.last_name, c.city, -SUM(t.amount) AS moved
      FROM transactions t
      JOIN accounts a ON a.account_id = t.account_id
      JOIN customers c ON c.customer_id = a.customer_id
      WHERE t.category = 'outflow_to_competitor' AND t.month >= '2025-11' AND c.segment = 'affluent'
        AND EXISTS (SELECT 1 FROM loans l WHERE l.customer_id = c.customer_id AND l.product = 'mortgage'
                    AND l.status_at_window_end IN {LIVE})
      GROUP BY c.customer_id, c.first_name, c.last_name, c.city) m
ORDER BY moved_out DESC, customer_id LIMIT {MOVERS_TOP}""",
        summarise=_movers,
    ),
    CuratedQuestion(
        question="How many customers opened a payment account since the launch, by month?",
        keywords=["payment", "account", "opened", "launch", "month", "adoption"],
        sql="""SELECT substr(CAST(opened_date AS STRING), 1, 7) AS month, COUNT(DISTINCT customer_id) AS customers
FROM accounts WHERE product = 'payment' GROUP BY 1 ORDER BY 1""",
        summarise=_adoption,
    ),
    CuratedQuestion(
        question="Which interest-only mortgage borrowers aged 55 or over mature by the end of 2032?",
        keywords=["interest-only", "interest", "only", "55", "mature", "2032", "borrowers", "aflossingsvrij"],
        sql=f"""SELECT c.customer_id, c.last_name, c.age, l.maturity_date, ROUND(l.original_amount) AS amount, l.energy_label,
       COUNT(*) OVER () AS loans, ROUND(SUM(l.original_amount) OVER ()) AS amount_total
FROM loans l JOIN customers c ON c.customer_id = l.customer_id
WHERE l.product = 'mortgage' AND l.is_interest_only AND c.age >= 55 AND l.maturity_date <= DATE '2032-12-31'
  AND l.status_at_window_end IN {LIVE}
ORDER BY l.maturity_date, c.customer_id LIMIT {INTEREST_ONLY_TOP}""",
        summarise=_interest_only,
    ),
    CuratedQuestion(
        question="How much of the mortgage book has energy label D or worse, and how much headroom is there?",
        keywords=["energy", "label", "green", "headroom", "book", "worse"],
        # headroom as the mortgages page measures it (energy_label_book.sql): 80% of today's value minus the balance
        sql=f"""SELECT energy_label, loans, ROUND(raw_outstanding) AS outstanding, with_headroom, ROUND(raw_headroom) AS headroom,
       month, SUM(loans) OVER () AS loans_d_to_g, ROUND(SUM(raw_outstanding) OVER ()) AS outstanding_d_to_g,
       SUM(with_headroom) OVER () AS with_headroom_d_to_g, ROUND(SUM(raw_headroom) OVER ()) AS headroom_d_to_g,
       SUM(raw_outstanding) OVER () / raw_book AS share_of_book, ROUND(raw_book) AS book_outstanding
FROM (SELECT l.energy_label, COUNT(*) AS loans, SUM(m.outstanding_balance) AS raw_outstanding,
             SUM(CASE WHEN 0.8 * l.current_property_value - m.outstanding_balance >= 20000 THEN 1 ELSE 0 END) AS with_headroom,
             SUM(GREATEST(0.8 * l.current_property_value - m.outstanding_balance, 0)) AS raw_headroom,
             MAX(m.month) AS month, SUM(SUM(m.outstanding_balance)) OVER () AS raw_book
      FROM loans l JOIN loan_balances_monthly m ON m.loan_id = l.loan_id
      WHERE l.product = 'mortgage' AND l.status_at_window_end IN {LIVE}
        AND m.month = (SELECT MAX(month) FROM loan_balances_monthly)
      GROUP BY l.energy_label) b
WHERE energy_label >= 'D' ORDER BY energy_label""",
        summarise=_energy,
    ),
    CuratedQuestion(
        question="What did fraud cost per month, and how much of it hit the new payment accounts?",
        keywords=["fraud", "cost", "month", "payment", "phishing", "loss"],
        sql="""SELECT f.month, COUNT(*) AS cases, ROUND(SUM(f.loss_amount)) AS loss,
       SUM(CASE WHEN a.product = 'payment' THEN 1 ELSE 0 END) AS on_payment_accounts,
       ROUND(SUM(CASE WHEN a.product = 'payment' THEN f.loss_amount ELSE 0 END)) AS loss_on_payment_accounts,
       ROUND(SUM(SUM(f.loss_amount)) OVER ()) AS loss_total,
       ROUND(SUM(SUM(CASE WHEN a.product = 'payment' THEN f.loss_amount ELSE 0 END)) OVER ()) AS loss_on_payment_total
FROM fraud_cases f JOIN accounts a ON a.account_id = f.account_id GROUP BY f.month ORDER BY f.month""",
        summarise=_fraud,
    ),
    CuratedQuestion(
        question="Which customers hold three or more products but no payment account?",
        keywords=["three", "products", "no", "payment", "primary", "candidates", "cross-sell"],
        # held today: open accounts, live loans, active policies (v_customer_products also counts closed and repaid ones)
        sql=f"""SELECT c.customer_id, c.first_name, c.last_name, c.segment, h.products_held, COUNT(*) OVER () AS customers
FROM customers c
JOIN (SELECT customer_id, COUNT(*) AS products_held
      FROM (SELECT customer_id, product FROM accounts WHERE closed_date IS NULL
            UNION SELECT customer_id, product FROM loans WHERE status_at_window_end IN {LIVE}
            UNION SELECT customer_id, product FROM insurance_policies WHERE status = 'active') p
      GROUP BY customer_id) h ON h.customer_id = c.customer_id
WHERE h.products_held >= 3 AND c.churned_date IS NULL
  AND NOT EXISTS (SELECT 1 FROM accounts a WHERE a.customer_id = c.customer_id AND a.product = 'payment'
                  AND a.closed_date IS NULL)
ORDER BY h.products_held DESC, c.customer_id LIMIT {CANDIDATES_TOP}""",
        summarise=_candidates,
    ),
]
