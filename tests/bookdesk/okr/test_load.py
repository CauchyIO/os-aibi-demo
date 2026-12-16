"""
The loader: the configuration cases of tests/server/okr.test.ts at 2167673; the messages themselves are
held to zod's in test_okr_parity.py.
"""

from __future__ import annotations

import pytest

from bookdesk.banks import okr_configs, query_catalog
from bookdesk.data import parse_query
from bookdesk.okr import OkrConfigError, load_okr, parse_okr_config
from bookdesk.okr.compute import describe_formula

pytestmark = pytest.mark.unit

CATALOG = query_catalog()
# the examples below say `bank: cauchy`, so they are checked against the queries Cauchy can run
QUERIES = CATALOG.for_bank("cauchy")
GOOD = (
    "{ kind: measure, query: kpi_customers, month_column: null, measure: { column: active }, window: { kind: point } }"
)
RULE = "{ kind: threshold, months: 1, judge: each, on_track_at: 1, breached_at: 0 }"


def minimal(formula: str, rule: str = RULE) -> str:
    def line(key: str, title: str) -> str:
        return (
            f"      - {{ key: {key}, title: {title}, unit: count, direction: higher, "
            f'baseline: {{ value: 1, as_of: "2026-09" }}, targets: [{{ horizon: "2026-12", value: 2 }}], '
            f"status_rule: {rule}, formula: {formula}, caveats: [c], how_to_read: h }}"
        )

    head = (
        'bank: cauchy\nwritten: "2026-10-19"\ndomains:\n'
        "  - domain: deposits\n    title: Deposits\n    page: /deposits\n"
    )
    return (
        head
        + "    objective: o\n    impediments: [i]\n    key_results:\n"
        + "\n".join(line(k, t) for k, t in [("kr1", "a"), ("kr2", "b"), ("kr3", "c")])
        + "\n"
    )


def test_accepts_a_complete_key_result_and_rejects_what_the_formula_rule_requires() -> None:
    assert len(parse_okr_config(minimal(GOOD), QUERIES).domains[0].key_results) == 3
    ratio = (
        "{ kind: ratio, query: kpi_customers, month_column: null, numerator: { column: a }, window: { kind: point } }"
    )
    with pytest.raises(OkrConfigError):
        parse_okr_config(minimal(ratio), QUERIES)
    with pytest.raises(OkrConfigError, match="breached_at"):
        parse_okr_config(minimal(GOOD, "{ kind: threshold, months: 1, judge: each, on_track_at: 1 }"), QUERIES)
    with pytest.raises(OkrConfigError, match="tolerance"):
        parse_okr_config(minimal(GOOD, "{ kind: glide, months: 1, judge: each }"), QUERIES)


def test_rejects_a_query_that_is_not_saved_and_a_parameter_it_does_not_declare() -> None:
    with pytest.raises(OkrConfigError, match="not under config/queries"):
        parse_okr_config(minimal(GOOD.replace("kpi_customers", "no_such_query")), QUERIES)
    with pytest.raises(OkrConfigError, match="does not declare"):
        parse_okr_config(
            minimal(GOOD.replace("month_column: null", "month_column: null, parameters: { nope: 1 }")), QUERIES
        )
    strict = {"needs_id": parse_query("needs_id", "-- @param customer_id STRING\nSELECT 1 WHERE id = :customer_id")}
    needs_id = (
        "{ kind: measure, query: needs_id, month_column: null, measure: { column: age }, window: { kind: point } }"
    )
    with pytest.raises(OkrConfigError, match="leaves parameter 'customer_id'"):
        parse_okr_config(minimal(needs_id), strict)


def test_loads_the_banks_file_every_domain_every_query_key_every_caveat() -> None:
    configs = okr_configs(CATALOG)
    assert [d.domain for d in configs["cauchy"].domains] == [
        "deposits",
        "loans",
        "primary-bank",
        "mortgages",
        "fraud",
        "customers",
    ]
    for config in (configs["cauchy"],):
        for d in config.domains:
            assert len(d.key_results) >= 3
            for k in d.key_results:
                where = f"{config.bank} {d.domain} {k.key}"
                assert k.formula.query in CATALOG.for_bank(config.bank), where
                assert len(k.caveats) > 0, f"{where} caveats"
                assert len(k.targets) >= 2
                assert k.formula.query in describe_formula(k)


def test_a_file_naming_another_bank_is_refused(tmp_path: object) -> None:
    from pathlib import Path

    directory = Path(str(tmp_path))
    (directory / "okr.yaml").write_text(minimal(GOOD), encoding="utf-8")
    with pytest.raises(OkrConfigError, match=r"other/okr\.yaml says bank: cauchy"):
        load_okr({"other": directory / "okr.yaml"}, CATALOG)
