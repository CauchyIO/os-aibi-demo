import re

import pytest

from bookdesk.banks import query_catalog
from bookdesk.data import parse_query, referenced_tables
from bookdesk.data.sql_files import QueryParam

pytestmark = pytest.mark.unit


def test_parses_appkit_style_parameter_annotations() -> None:
    q = parse_query("x", "-- @param limit INT = 25\n-- @param q STRING\nSELECT 1 WHERE a = :q LIMIT :limit")
    assert q.params == [QueryParam("limit", "INT", "25"), QueryParam("q", "STRING", None)]


def test_every_query_file_uses_the_common_dialect_and_declares_its_parameters() -> None:
    catalog = query_catalog()
    assert len(catalog) > 40 and len(catalog.shared) > 20
    queries = {**catalog.shared, **{k: q for own in catalog.by_bank.values() for k, q in own.items()}}
    for key, q in queries.items():
        assert "::" not in q.sql, key
        assert "strftime" not in q.sql, key
        without_comments = re.sub(r"--.*$", "", q.sql, flags=re.MULTILINE)
        used = {m.group(1) for m in re.finditer(r":(\w+)\b", without_comments) if not m.group(1)[0].isdigit()}
        declared = {p.name for p in q.params}
        for u in used:
            assert u in declared, f"{key} uses :{u} without -- @param"


def test_lists_the_tables_a_query_reads() -> None:
    assert referenced_tables("SELECT * FROM customers c JOIN accounts a ON a.customer_id = c.customer_id") == [
        "accounts",
        "customers",
    ]


def test_a_bank_runs_the_shared_queries_and_its_own_never_another_banks(tmp_path: object) -> None:
    from pathlib import Path

    from bookdesk.data import QueryCatalog

    root = Path(str(tmp_path))
    for folder, files in (("shared", ("kpi",)), ("cauchy", ("payment",)), ("towne", ("positive_pay",))):
        (root / folder).mkdir()
        for name in files:
            (root / folder / f"{name}.sql").write_text("SELECT 1")
    catalog = QueryCatalog.load(
        root / "shared", {"cauchy": root / "cauchy", "towne": root / "towne", "abn": root / "absent"}
    )
    assert sorted(catalog.for_bank("cauchy")) == ["kpi", "payment"]
    assert catalog.get("towne", "payment") is None and catalog.get("towne", "positive_pay") is not None
    assert catalog.for_bank("abn") == catalog.shared and len(catalog) == 3
    (root / "cauchy" / "kpi.sql").write_text("SELECT 2")
    with pytest.raises(ValueError, match="repeats shared queries: kpi"):
        QueryCatalog.load(root / "shared", {"cauchy": root / "cauchy"})
