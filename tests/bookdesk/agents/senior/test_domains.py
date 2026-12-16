"""A domain is what the bank's okr.yaml declares; its queries and tables come from the bank's own declarations."""

from __future__ import annotations

import pytest

from bookdesk.agents.senior.domains import bank_domains, describe_query
from bookdesk.banks import banks, okr_configs, query_catalog

from .fakes import recorded

pytestmark = pytest.mark.unit


def test_each_bank_s_domains_are_its_okr_domains_with_their_queries_and_tables() -> None:
    catalog = query_catalog()
    okr = okr_configs(catalog)
    for key, bank in banks().items():
        queries = catalog.for_bank(key)
        domains = bank_domains(okr[key], bank.agents, queries)
        assert [d.key for d in domains] == [d.domain for d in okr[key].domains]
        for d in domains:
            assert d.queries and set(d.queries) <= set(queries)
            # every key result's query is in the brief, and the tables are those the queries read
            assert {kr.formula.query for kr in d.key_results} <= set(d.queries)
            assert d.tables
        deposits = next(d for d in domains if d.key == "deposits")
        # the question of AC1 needs the flow by product and the movers: every bank's deposit analysts know them
        assert {"deposit_net_flow_by_product_month", "outflow_customers", "outflow_summary"} <= set(deposits.queries)
        assert {"accounts", "account_balances_monthly", "transactions"} <= set(deposits.tables)


def test_a_bank_without_okrs_has_no_domains_and_unknown_tables_are_dropped() -> None:
    catalog = query_catalog()
    okr = okr_configs(catalog)
    key = next(iter(banks()))
    assert bank_domains(None, [], catalog.for_bank(key)) == []
    only = bank_domains(okr[key], banks()[key].agents, catalog.for_bank(key), known_tables=["accounts"])
    assert all(set(d.tables) <= {"accounts"} for d in only)


def test_a_query_is_described_by_its_leading_comment_and_its_parameters() -> None:
    saved = query_catalog().shared["outflow_customers"]
    line = describe_query(saved)
    assert line.startswith("outflow_customers: Who moved money out to a competitor")
    assert "month_from STRING = 2025-11" in line and "limit INT = 50" in line and "@param" not in line


def test_the_recorded_deposits_analyst_chose_the_saved_queries_for_the_question() -> None:
    data = recorded()
    domain_calls = [c for t in data["turns"] if t["agent"] != "senior" for c in t["calls"]]
    looked_up = {c["input"]["query_key"] for c in domain_calls if c["name"] == "run_query"}
    assert {"deposit_net_flow_by_product_month", "outflow_customers"} <= looked_up
    tiles = data["result"]["spec"]["tiles"]
    named = {k for t in tiles for k in t["provenance"]["query_keys"]}
    assert {"deposit_net_flow_by_product_month", "outflow_customers"} <= named
