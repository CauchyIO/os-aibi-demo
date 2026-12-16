from typing import Any

import pytest

from bookdesk.banks import banks, query_catalog

pytestmark = pytest.mark.unit


def test_only_reads_saved_queries_the_bank_can_run() -> None:
    catalog = query_catalog()
    for key, bank in banks().items():
        own = catalog.for_bank(key)
        for a in bank.agents:
            for k in a.query_keys:
                assert k in own, f"{key}: {a.key} reads {k}"


def test_each_bank_lists_its_agents_once_and_six_exist() -> None:
    lists = {key: [a.key for a in bank.agents] for key, bank in banks().items()}
    assert lists == {
        "cauchy": [
            "deposit_outflow_watch",
            "rate_gap_watch",
            "maturity_wall_watch",
            "fraud_wave_watch",
            "primary_bank_watch",
            "interest_only_affordability_watch",
        ],
    }
    assert len({k for keys in lists.values() for k in keys}) == 6


def test_the_agents_list_keeps_each_banks_order() -> None:
    from bookdesk.agents.runner import merge_orders

    cauchy = ["deposit", "rate_gap", "maturity", "fraud", "primary", "io"]
    other = ["deposit", "acquired", "maturity", "fraud"]
    merged = merge_orders([cauchy, other])
    assert merged == ["deposit", "rate_gap", "acquired", "maturity", "fraud", "primary", "io"]
    for order in (cauchy, other):
        assert [k for k in merged if k in order] == order
    assert merge_orders([["a", "b"], ["b", "a"]]) == ["a", "b"]  # a disagreement takes the first bank's order


def test_the_outflow_sentence_counts_every_mover_per_bank() -> None:
    """CAU-2187: the banks are ranked over every mover in the window; CAU-2189: the finding carries them all."""
    from bookdesk.agents.registry import banks_paid
    from bookdesk.agents.types import make_format

    everyone = [
        {"moved_to": "ABN AMRO", "banks_moved_to": 1},
        {"moved_to": "bunq, Openbank", "banks_moved_to": 2},
        {"moved_to": "Openbank", "banks_moved_to": 1},
        {"moved_to": "Openbank, ING, ABN AMRO", "banks_moved_to": 3},
    ]
    assert banks_paid(everyone, make_format("EUR")) == (
        " Counted by customer, the 4 who moved money to a competitor in these months went to Openbank (3),"
        " ABN AMRO (2), bunq (1) and ING (1); 2 of them to more than one bank."
        " The list below starts with those who still keep the most."
    )
    six = [{"moved_to": b, "banks_moved_to": 1} for b in ["A", "B", "C", "D", "E", "F", "G"]]
    sentence = banks_paid(six, make_format("USD"))
    assert "went to A (1), B (1), C (1), D (1), E (1) and 2 more banks; none of them" in sentence
    one = banks_paid([{"moved_to": "Truist", "banks_moved_to": 1}], make_format("USD"))
    assert one.startswith(" Counted by customer, the one customer who moved money") and "went to Truist (1);" in one
    assert banks_paid([], make_format("EUR")) == ""


def test_the_outflow_proposal_routes_every_mover_to_their_owner() -> None:
    """CAU-2189: every mover is routed, the owner with the most kept balance named first."""
    from bookdesk.agents.registry import owners_to_route
    from bookdesk.agents.types import make_format

    everyone: list[dict[str, Any]] = [
        {"relationship_owner": "Rijn Hypotheken", "owner_kind": "intermediary", "kept_balance": 100_000},
        {"relationship_owner": "Delta Advies", "owner_kind": "intermediary", "kept_balance": 60_000},
        {"relationship_owner": "Delta Advies", "owner_kind": "intermediary", "kept_balance": 50_000},
        {"relationship_owner": None, "owner_kind": None, "kept_balance": 900_000},
    ]
    sentence = owners_to_route(everyone, make_format("EUR"))
    assert sentence.startswith(
        " Call the 3 movers with one of 2 intermediaries on record this week through that partner,"
        " starting with Delta Advies, whose 2 movers kept the most ("
    )
    assert sentence.endswith("still with us); call the 1 with none on record directly.")
    every = owners_to_route(
        [
            {"relationship_owner": "Ann Lee", "owner_kind": "banker", "kept_balance": 5},
            {"relationship_owner": "Bo Ray", "owner_kind": "banker", "kept_balance": 9},
        ],
        make_format("USD"),
    )
    assert every == (
        " Call all 2 movers this week through the partner on record: each has one of 2 bankers;"
        " start with Bo Ray, whose one mover kept the most ($9 still with us)."
    )
    one = owners_to_route(
        [{"relationship_owner": "Shane Nguyen", "owner_kind": "banker", "kept_balance": 10}], make_format("USD")
    )
    assert one == (
        " Call the one mover this week; Shane Nguyen, the banker on record, can open the conversation"
        " ($10 still with us)."
    )
    assert owners_to_route([{"relationship_owner": None, "kept_balance": 1}], make_format("USD")) == (
        " Call the one mover this week; none has a partner on record."
    )
    mixed = owners_to_route(
        [
            {"relationship_owner": "Ann Lee", "owner_kind": "banker", "kept_balance": 5},
            {"relationship_owner": None, "owner_kind": None, "kept_balance": 7},
        ],
        make_format("USD"),
    )
    assert mixed == (
        " Call the one mover whose banker on record is Ann Lee through that banker this week ($5 still with us);"
        " call the 1 with none on record directly."
    )
    assert owners_to_route([], make_format("EUR")) == ""
