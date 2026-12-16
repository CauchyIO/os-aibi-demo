"""
CAU-2187: `outflow_customers` lists every competitor a mover paid out to, the largest amount first, in
`moved_to`, and counts them in `banks_moved_to`. CAU-2189 filtered it to one product, added what the movers kept
(`kept_balance`, the list's order) and their relationship owner. The first test runs the saved query
over a handful of rows; the second checks the rules on each bank's generated book against the base
tables (skipped when the DuckDB files are absent), so it holds whatever counts a regeneration produces.
"""

from __future__ import annotations

from pathlib import Path

import duckdb
import pytest

from bookdesk.banks import query_catalog
from bookdesk.config import DATA_OUT_DIR
from bookdesk.data import DuckDbQueryService

pytestmark = pytest.mark.unit

QUERY = "outflow_customers"
EVERYONE = 1_000_000  # a limit above any book's movers, so the whole window comes back


def service(paths: dict[str, Path]) -> DuckDbQueryService:
    return DuckDbQueryService(lambda profile: paths[profile], {QUERY: query_catalog().shared[QUERY]})


def test_lists_every_bank_largest_amount_first_and_counts_them(tmp_path: Path) -> None:
    db = tmp_path / "book.duckdb"
    con = duckdb.connect(str(db))
    con.execute("CREATE TABLE regions AS SELECT 'R1' AS region_id, 'North' AS region_name")
    con.execute(
        "CREATE TABLE partners AS SELECT 'P1' AS partner_id, 'Adviser' AS partner_name, 'intermediary' AS partner_kind"
    )
    con.execute(
        "CREATE TABLE customers AS SELECT * FROM (VALUES "
        "('C-1', 'Ann', 'A', 'affluent', 'R1', 'P1'), ('C-2', 'Bob', 'B', 'mass', 'R1', NULL), "
        "('C-3', 'Cas', 'C', 'mass', 'R1', NULL), ('C-4', 'Dee', 'D', 'mass', 'R1', NULL)"
        ") v(customer_id, first_name, last_name, segment, region_id, partner_id)"
    )
    con.execute(
        "CREATE TABLE accounts AS SELECT * FROM (VALUES "
        "('A-1', 'C-1', 'savings'), ('A-1b', 'C-1', 'payment'), ('A-2', 'C-2', 'savings'), "
        "('A-3', 'C-3', 'savings'), ('A-4', 'C-4', 'savings')) v(account_id, customer_id, product)"
    )
    con.execute("CREATE TABLE loans AS SELECT 'C-2' AS customer_id, 'mortgage' AS product")
    con.execute(
        # what each savings account holds at the end of the window; C-3's account has no row that month
        "CREATE TABLE account_balances_monthly AS SELECT account_id, month, CAST(end_balance AS DOUBLE) AS end_balance "
        "FROM (VALUES ('A-1', '2026-01', 100.0), ('A-1', '2025-12', 9999.0), ('A-1b', '2026-01', 5000.0), "
        "('A-2', '2026-01', 900.0), ('A-4', '2026-01', 50.0)) v(account_id, month, end_balance)"
    )
    con.execute("CREATE TABLE v_customer_products AS SELECT customer_id, 2 AS distinct_products FROM customers")
    con.execute(
        # amounts are DOUBLE, as in the generated book
        "CREATE TABLE transactions AS SELECT account_id, CAST(amount AS DOUBLE) AS amount, category, counterparty, "
        "month FROM (VALUES "
        # C-1 pays three banks from savings in several payments (Rabobank 400, bunq 500, ING 300), and Rabobank
        # again from the payment account, which the savings list leaves out
        "('A-1', -300.0, 'outflow_to_competitor', 'ING', '2025-11'), "
        "('A-1', -400.0, 'outflow_to_competitor', 'Rabobank', '2025-11'), "
        "('A-1', -500.0, 'outflow_to_competitor', 'bunq', '2025-12'), "
        "('A-1b', -300.0, 'outflow_to_competitor', 'Rabobank', '2026-01'), "
        # outside the window or not an outflow: ignored
        "('A-1', -9000.0, 'outflow_to_competitor', 'ABN AMRO', '2026-02'), "
        "('A-1', -50.0, 'groceries', NULL, '2025-12'), "
        # C-2 pays one bank twice; C-3 pays two banks the same amount (the name breaks the tie)
        "('A-2', -100.0, 'outflow_to_competitor', 'ING', '2025-11'), "
        "('A-2', -150.0, 'outflow_to_competitor', 'ING', '2025-12'), "
        "('A-3', -200.0, 'outflow_to_competitor', 'Rabobank', '2025-12'), "
        "('A-3', -200.0, 'outflow_to_competitor', 'ING', '2025-12'), "
        # C-4 moved nothing to a competitor in the window
        "('A-4', -80.0, 'outflow_to_competitor', 'ING', '2025-10')"
        ") v(account_id, amount, category, counterparty, month)"
    )
    con.close()
    svc = service({"cauchy": db})
    try:
        window = {"month_from": "2025-11", "month_to": "2026-01"}
        rows = svc.run_query("cauchy", QUERY, {**window, "limit": 10})
        payment = svc.run_query("cauchy", QUERY, {**window, "product": "payment", "limit": 10})
    finally:
        svc.close()
    got = [(r["customer_id"], r["kept_balance"], r["moved_out"], r["moved_to"], r["banks_moved_to"]) for r in rows]
    # the most still to keep first: C-2 kept 900, C-1 100 on its savings account (not the payment account's 5,000),
    # C-3 nothing on record at the window's end
    assert got == [
        ("C-2", 900, 250, "ING", 1),
        ("C-1", 100, 1200, "bunq, Rabobank, ING", 3),
        ("C-3", 0, 400, "ING, Rabobank", 2),
    ]
    by_id = {r["customer_id"]: r for r in rows}
    assert (by_id["C-1"]["relationship_owner"], by_id["C-1"]["owner_kind"]) == ("Adviser", "intermediary")
    assert by_id["C-1"]["has_mortgage"] == 0
    assert by_id["C-1"]["has_transactional_account"] == 1
    assert (by_id["C-2"]["relationship_owner"], by_id["C-2"]["owner_kind"], by_id["C-2"]["has_mortgage"]) == (
        None,
        None,
        1,
    )
    # the product filter: only C-1's payment account moved money out
    assert [(r["customer_id"], r["kept_balance"], r["moved_out"], r["moved_to"]) for r in payment] == [
        ("C-1", 5000, 300, "Rabobank")
    ]


def test_ties_on_kept_balance_fall_back_to_moved_out_then_customer(tmp_path: Path) -> None:
    db = tmp_path / "book.duckdb"
    con = duckdb.connect(str(db))
    con.execute("CREATE TABLE regions AS SELECT 'R1' AS region_id, 'North' AS region_name")
    con.execute(
        "CREATE TABLE partners AS SELECT 'P1' AS partner_id, 'Adviser' AS partner_name, 'intermediary' AS partner_kind"
    )
    con.execute(
        "CREATE TABLE customers AS SELECT * FROM (VALUES ('C-2', 'B', 'B', 'mass', 'R1', ''), "
        "('C-1', 'A', 'A', 'mass', 'R1', ''), ('C-3', 'C', 'C', 'mass', 'R1', '')) "
        "v(customer_id, first_name, last_name, segment, region_id, partner_id)"
    )
    con.execute(
        "CREATE TABLE accounts AS SELECT * FROM (VALUES ('A-1', 'C-1', 'savings'), ('A-2', 'C-2', 'savings'), "
        "('A-3', 'C-3', 'savings')) v(account_id, customer_id, product)"
    )
    con.execute("CREATE TABLE loans AS SELECT 'C-9' AS customer_id, 'mortgage' AS product")
    con.execute("CREATE TABLE v_customer_products AS SELECT customer_id, 1 AS distinct_products FROM customers")
    con.execute(
        "CREATE TABLE account_balances_monthly AS SELECT account_id, month, CAST(end_balance AS DOUBLE) AS end_balance "
        "FROM (VALUES ('A-1', '2026-01', 10.0), "
        "('A-2', '2026-01', 10.0), ('A-3', '2026-01', 10.0)) v(account_id, month, end_balance)"
    )
    con.execute(
        "CREATE TABLE transactions AS SELECT account_id, CAST(amount AS DOUBLE) AS amount, category, counterparty, "
        "month FROM (VALUES ('A-1', -5.0, 'outflow_to_competitor', 'ING', '2025-12'), "
        "('A-2', -5.0, 'outflow_to_competitor', 'ING', '2025-12'), "
        "('A-3', -7.0, 'outflow_to_competitor', 'ING', '2025-12')) v(account_id, amount, category, counterparty, month)"
    )
    con.close()
    svc = service({"cauchy": db})
    try:
        rows = svc.run_query("cauchy", QUERY, {"month_from": "2025-11", "month_to": "2026-01", "limit": 2})
    finally:
        svc.close()
    # all kept 10: C-3 moved the most, then C-1 before C-2 by id; the limit cuts the same rows on any engine
    assert [r["customer_id"] for r in rows] == ["C-3", "C-1"]


def windows(con: duckdb.DuckDBPyConnection) -> list[tuple[str, str]]:
    """The query's default window and the bank's whole competitor-outflow window."""
    lo, hi = con.execute(
        "SELECT MIN(month), MAX(month) FROM transactions WHERE category = 'outflow_to_competitor'"
    ).fetchone() or (None, None)
    return [("2025-11", "2026-01")] + ([(str(lo), str(hi))] if lo and hi else [])


def products(con: duckdb.DuckDBPyConnection) -> list[str]:
    """Every product a competitor outflow left from in the book."""
    return [
        str(p)
        for (p,) in con.execute(
            "SELECT DISTINCT a.product FROM transactions t JOIN accounts a ON a.account_id = t.account_id "
            "WHERE t.category = 'outflow_to_competitor' ORDER BY 1"
        ).fetchall()
    ]


@pytest.mark.parametrize("bank", ["cauchy"])
def test_every_competitor_is_listed_for_every_mover_in_the_book(bank: str, have_data: bool) -> None:
    if not have_data:
        pytest.skip("no generated data under data/out")
    db = DATA_OUT_DIR / f"{bank}.duckdb"
    con = duckdb.connect(str(db), read_only=True)
    svc = service({bank: db})
    try:
        for (month_from, month_to), product in [(w, p) for w in windows(con) for p in products(con)]:
            per_bank = con.execute(
                "SELECT a.customer_id, t.counterparty, -SUM(t.amount) FROM transactions t "
                "JOIN accounts a ON a.account_id = t.account_id "
                "WHERE t.category = 'outflow_to_competitor' AND t.month BETWEEN $f AND $t AND a.product = $p "
                "GROUP BY 1, 2",
                {"f": month_from, "t": month_to, "p": product},
            ).fetchall()
            kept = dict(
                con.execute(
                    "WITH m AS (SELECT DISTINCT a.customer_id, a.account_id FROM transactions t "
                    "JOIN accounts a ON a.account_id = t.account_id WHERE t.category = 'outflow_to_competitor' "
                    "AND t.month BETWEEN $f AND $t AND a.product = $p) "
                    "SELECT m.customer_id, ROUND(COALESCE(SUM(b.end_balance), 0)) FROM m "
                    "LEFT JOIN account_balances_monthly b ON b.account_id = m.account_id AND b.month = $t GROUP BY 1",
                    {"f": month_from, "t": month_to, "p": product},
                ).fetchall()
            )
            owner = dict(
                con.execute(
                    "SELECT c.customer_id, p.partner_name FROM customers c "
                    "LEFT JOIN partners p ON p.partner_id = c.partner_id"
                ).fetchall()
            )
            expected: dict[str, list[tuple[str, float]]] = {}
            for customer_id, counterparty, moved in per_bank:
                expected.setdefault(customer_id, []).append((counterparty, moved))
            rows = svc.run_query(
                bank, QUERY, {"month_from": month_from, "month_to": month_to, "product": product, "limit": EVERYONE}
            )
            got = {r["customer_id"]: r for r in rows}
            where = f"{bank} {product} {month_from}..{month_to}"
            # the most still to keep first, then the most moved, then the customer id
            order = [(-r["kept_balance"], -r["moved_out"], r["customer_id"]) for r in rows]
            assert order == sorted(order), where
            assert set(got) == set(expected), where
            for customer_id, moves in expected.items():
                ranked = [name for name, _ in sorted(moves, key=lambda m: (-m[1], m[0]))]
                assert got[customer_id]["moved_to"] == ", ".join(ranked), f"{where} {customer_id}"
                assert got[customer_id]["banks_moved_to"] == len(moves), f"{where} {customer_id}"
                assert got[customer_id]["kept_balance"] == kept[customer_id], f"{where} {customer_id}"
                assert got[customer_id]["relationship_owner"] == owner[customer_id], f"{where} {customer_id}"
            # the list is joined with ", " and the agent splits it there, so no bank name may hold a comma
            assert not any("," in name for moves in expected.values() for name, _ in moves), where
            if bank == "cauchy" and product == "savings":
                # the book's planted savings-rate-cut outflow has customers who paid several banks (OA-090)
                assert any(len(m) > 1 for m in expected.values()), where
    finally:
        svc.close()
        con.close()
