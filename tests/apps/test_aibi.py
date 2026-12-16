"""
Each bank's AI/BI dashboard and Genie space files (CAU-2183): built from the bank's folder and fresh,
every dataset one of the bank's saved queries, the dashboard JSON within the rules the
`databricks-aibi-dashboards` skill names, the Genie space within the `serialized_space` rules of the
`databricks-genie-agents` skill, and neither file naming the other bank.
"""

from __future__ import annotations

import importlib.util
import json
import re
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import duckdb
import pytest
import yaml

from bookdesk.banks import Bank, banks, query_catalog
from bookdesk.config import DATA_OUT_DIR, REPO_ROOT

pytestmark = pytest.mark.unit


def _script(name: str) -> ModuleType:
    path = REPO_ROOT / "scripts" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(f"scripts_{name}", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


build = _script("build_aibi")
HEX32 = re.compile(r"^[0-9a-f]{32}$")
VERSIONS = {"counter": 2, "table": 2, "line": 3, "bar": 3}


def declared() -> dict[str, Bank]:
    return {key: bank for key, bank in banks().items() if (bank.app_dir / build.AIBI / build.DASHBOARD_SPEC).is_file()}


def dashboard(bank: Bank) -> dict[str, Any]:
    data: dict[str, Any] = json.loads((bank.app_dir / build.AIBI / build.DASHBOARD_FILE).read_text(encoding="utf-8"))
    return data


def genie(bank: Bank) -> dict[str, Any]:
    data: dict[str, Any] = json.loads((bank.app_dir / build.AIBI / build.GENIE_FILE).read_text(encoding="utf-8"))
    return data


def spec(bank: Bank) -> dict[str, Any]:
    data: dict[str, Any] = yaml.safe_load(
        (bank.app_dir / build.AIBI / build.DASHBOARD_SPEC).read_text(encoding="utf-8")
    )
    return data


def test_every_bank_declares_both_surfaces_and_the_committed_files_are_the_build() -> None:
    assert sorted(declared()) == sorted(banks())
    files = build.built_files()
    assert len(files) == 2 * len(banks())
    assert build.stale(files) == [], "run uv run scripts/build_aibi.py"


@pytest.mark.parametrize("key", sorted(banks()))
def test_every_dataset_is_one_of_the_banks_saved_queries_bound_as_the_page_binds_it(key: str) -> None:
    bank = banks()[key]
    catalog = query_catalog()
    declared_sets = spec(bank)["datasets"]
    for dataset in dashboard(bank)["datasets"]:
        source = declared_sets[dataset["name"]]
        query = catalog.get(key, source["query"])
        assert query is not None, f"{key} cannot run {source['query']}"
        sql = "".join(dataset["queryLines"])
        params = {k: build.fill(str(v), bank) for k, v in (source.get("params") or {}).items()}
        assert build.bind(query, params) in sql  # the query itself, unedited, inside any wrapper
        assert all(line.endswith("\n") for line in dataset["queryLines"])  # joined verbatim
        assert not re.search(r"\bbook_desk_\w+\.", sql)  # unqualified: dataset_catalog resolves it
        assert not re.search(r"(?<![:\w]):[a-z_]+\b", re.sub(r"'[^']*'", "''", sql))  # every parameter bound


def _widgets(board: dict[str, Any]) -> list[dict[str, Any]]:
    return [item["widget"] for page in board["pages"] for item in page["layout"]]


@pytest.mark.parametrize("key", sorted(banks()))
def test_the_dashboard_keeps_the_skills_rules(key: str) -> None:
    board = dashboard(banks()[key])
    names = {d["name"] for d in board["datasets"]}
    for page in board["pages"]:
        assert page["pageType"] == "PAGE_TYPE_CANVAS" and page["layoutVersion"] == "GRID_V1"
        rows: dict[int, int] = {}
        for item in page["layout"]:
            pos = item["position"]
            rows[pos["y"]] = rows.get(pos["y"], 0) + pos["width"]
            widget = item["widget"]
            assert re.fullmatch(r"[A-Za-z0-9_-]{1,60}", widget["name"])
            if "multilineTextboxSpec" in widget:
                assert "spec" not in widget and all(
                    line.endswith("\n") for line in widget["multilineTextboxSpec"]["lines"]
                )
                continue
            kind = widget["spec"]["widgetType"]
            assert widget["spec"]["version"] == VERSIONS[kind], widget["name"]
            assert widget["spec"]["frame"]["showTitle"] is True
            if kind == "counter":
                assert pos["height"] >= 3
                assert "color" not in widget["spec"]["encodings"]["value"]  # a coloured counter does not render
            query = widget["queries"][0]["query"]
            assert query["datasetName"] in names
            fields = {f["name"] for f in query["fields"]}
            encodings = widget["spec"]["encodings"]
            used = [c["fieldName"] for c in encodings.get("columns", [])]
            for enc in encodings.values():
                if isinstance(enc, dict):
                    used += [enc["fieldName"]] if "fieldName" in enc else []
                    used += [f["fieldName"] for f in enc.get("fields", [])]
            assert set(used) == fields, widget["name"]  # every field encoded, every encoding a field
            for f in query.get("filters", []):
                assert f["expression"].strip()
        assert set(rows.values()) == {12}, page["name"]  # every row fills the grid
    theme = board["uiSettings"]["theme"]
    assert theme["visualizationColors"][0] == banks()[key].profile.brand.primary.lower()  # "ours" first


@pytest.mark.parametrize("key", sorted(banks()))
def test_the_banks_accent_marks_only_its_own_series(key: str) -> None:
    """The chart rules: the accent means "ours", so only a declared `highlight` value may carry it."""
    bank = banks()[key]
    ours = bank.profile.brand.primary.lower()
    highlights = {
        w["color"]["highlight"]
        for p in spec(bank)["pages"]
        for w in p["widgets"]
        if w.get("color", {}).get("highlight")
    }
    for widget in _widgets(dashboard(bank)):
        color = widget.get("spec", {}).get("encodings", {}).get("color")
        for mapping in (color or {}).get("scale", {}).get("mappings", []):
            if mapping["color"] == ours:
                assert mapping["value"] in highlights, f"{widget['name']} gives the accent to {mapping['value']}"


@pytest.mark.parametrize("key", sorted(banks()))
def test_every_series_a_coloured_chart_draws_has_its_colour_named(key: str) -> None:
    """An unnamed series would fall back to the first theme colour, the accent: run each chart on DuckDB."""
    if not (DATA_OUT_DIR / f"{key}.duckdb").is_file():
        pytest.skip(f"no {DATA_OUT_DIR / f'{key}.duckdb'}; run bankgen all")
    figures = _script("aibi_figures")
    from bookdesk.data.duckdb_query_service import DuckDbQueryService, default_duckdb_paths

    bank = banks()[key]
    board = dashboard(bank)
    service = DuckDbQueryService(default_duckdb_paths(DATA_OUT_DIR), query_catalog())
    try:
        for widget in _widgets(board):
            color = widget.get("spec", {}).get("encodings", {}).get("color")
            if not color:
                continue
            named = {m["value"] for m in color["scale"].get("mappings", [])}
            drawn = {series for _, series in figures.board_chart(service, bank, board, widget, figures.for_duckdb)}
            assert drawn <= named, f"{widget['name']} draws {sorted(drawn - named)} without a colour"
    finally:
        service.close()


def test_window_tokens_count_months_back() -> None:
    bank = next(iter(banks().values()))
    end = bank.profile.window_to
    assert build.fill("{window.to}", bank) == end
    assert build.months_before("2026-02", 3) == "2025-11"
    assert build.fill("{window.to-0:month}", bank) == build.month_name(end)


@pytest.mark.parametrize("key", sorted(banks()))
def test_every_widget_but_text_says_how_the_page_computes_it(key: str) -> None:
    for page in spec(banks()[key])["pages"]:
        for widget in page["widgets"]:
            assert widget.get("app"), f"{key}: {widget['title']} has no app figure for scripts/aibi_figures.py"


@pytest.mark.parametrize("key", sorted(banks()))
def test_money_is_in_the_banks_currency(key: str) -> None:
    currency = banks()[key].profile.currency
    text = json.dumps(dashboard(banks()[key]))
    assert set(re.findall(r'"currencyCode": "(\w+)"', text)) == {currency}


@pytest.mark.parametrize("key", sorted(banks()))
def test_the_space_keeps_the_serialized_space_rules(key: str) -> None:
    bank = banks()[key]
    space = genie(bank)
    assert space["version"] == 2
    samples = space["config"]["sample_questions"]
    examples = space["instructions"]["example_question_sqls"]
    assert [s["id"] for s in samples] == sorted(s["id"] for s in samples)
    assert [e["id"] for e in examples] == sorted(e["id"] for e in examples)
    assert len(space["instructions"]["text_instructions"]) == 1  # the API takes at most one
    ids = (
        [s["id"] for s in samples]
        + [e["id"] for e in examples]
        + [t["id"] for t in space["instructions"]["text_instructions"]]
    )
    assert all(HEX32.match(i) for i in ids) and len(set(ids)) == len(ids)
    tables = [t["identifier"] for t in space["data_sources"]["tables"]]
    assert tables == sorted(tables) and len(tables) <= 30
    assert all(t.startswith(f"book_desk_{key}.{key}.") for t in tables)
    assert not any(t.endswith(".story_events") for t in tables)  # the generator's script stays hidden
    for table in space["data_sources"]["tables"]:
        configs = [c["column_name"] for c in table.get("column_configs", [])]
        assert configs == sorted(configs)
    # the sample questions are the bank's curated Ask questions, each with its SQL qualified to the bank
    assert sorted(s["question"][0] for s in samples) == sorted(q.question for q in bank.questions)
    for example in examples:
        sql = "".join(example["sql"])
        for name in re.findall(r"\b(?:FROM|JOIN)\s+([\w.]+)", sql, flags=re.IGNORECASE):
            assert name.startswith(f"book_desk_{key}.{key}."), f"{key}: {name} in {example['question'][0]}"


def test_neither_file_names_the_other_bank() -> None:
    for key, bank in declared().items():
        text = "".join(
            (bank.app_dir / build.AIBI / name).read_text(encoding="utf-8")
            for name in (build.DASHBOARD_SPEC, build.GENIE_SPEC, build.DASHBOARD_FILE, build.GENIE_FILE)
        )
        for other_key, other in banks().items():
            if other_key == key:
                continue
            assert other.profile.bank_name not in text and f"book_desk_{other_key}" not in text, (key, other_key)


def test_the_build_names_no_bank() -> None:
    text = "\n".join(
        (REPO_ROOT / "scripts" / f"{n}.py").read_text(encoding="utf-8")
        for n in ("build_aibi", "aibi_figures", "aibi_genie_check")
    )
    for key, bank in banks().items():
        assert bank.profile.bank_name not in text and not re.search(rf"[\"']{key}[\"']", text)


def test_qualify_prefixes_tables_after_from_and_join_only() -> None:
    sql = "SELECT l.n FROM loans l JOIN customers c ON c.id = l.id WHERE EXISTS (SELECT 1 FROM accounts a)"
    assert build.qualify(sql, "c.s") == (
        "SELECT l.n FROM c.s.loans l JOIN c.s.customers c ON c.id = l.id WHERE EXISTS (SELECT 1 FROM c.s.accounts a)"
    )


def test_bind_refuses_an_unknown_or_missing_parameter() -> None:
    query = query_catalog().shared["deposits_by_product_month"]
    with pytest.raises(build.SpecError):
        build.bind(query, {"month_from": "2024-10"})
    with pytest.raises(build.SpecError):
        build.bind(query, {"month_from": "2024-10", "month_to": "2026-09", "extra": "x"})
    assert "BETWEEN '2024-10' AND '2026-09'" in build.bind(query, {"month_from": "2024-10", "month_to": "2026-09"})


@pytest.mark.parametrize("key", sorted(banks()))
def test_the_space_lists_every_table_of_the_bank_file_but_the_story(key: str) -> None:
    path = DATA_OUT_DIR / f"{key}.duckdb"
    if not path.is_file():
        pytest.skip(f"no {path}; run bankgen all")
    con = duckdb.connect(str(path), read_only=True)
    try:
        names = {
            r[0]
            for r in con.execute(
                "SELECT table_name FROM information_schema.tables WHERE table_schema = 'main'"
            ).fetchall()
        }
    finally:
        con.close()
    assert names == set(build.GENIE_TABLES) | set(build.HIDDEN_TABLES)


def test_figure_check_reduces_rows_as_the_page_does() -> None:
    figures = _script("aibi_figures")
    bank = next(iter(banks().values()))
    rows = [
        {"month": "2026-09", "origin": "acquired:X", "a": 1, "b": 4},
        {"month": "2026-09", "origin": "legacy", "a": 1, "b": 6},
        {"month": "2026-08", "origin": "legacy", "a": 9, "b": 9},
    ]
    assert (
        figures.app_counter(rows, {"where": {"month": "2026-09"}, "agg": "ratio", "columns": ["a", "b"]}, bank) == 0.2
    )
    assert (
        figures.app_counter(rows, {"where": {"origin": {"prefix": "acquired:"}}, "agg": "sum", "column": "b"}, bank)
        == 4
    )
    assert (
        figures.app_counter(
            rows, {"where": {"origin": {"not_prefix": "acquired:"}}, "agg": "count", "column": "a"}, bank
        )
        == 2
    )
    assert figures.app_counter(rows, {"where": {"b": {"gt": 5}}, "agg": "max", "column": "b"}, bank) == 9


def test_the_genie_check_flags_a_table_outside_the_banks_schema() -> None:
    check = _script("aibi_genie_check")
    sql = (
        "WITH t AS (SELECT * FROM `cat`.`sch`.`loans`) "
        "SELECT * FROM t JOIN cat.sch.customers c ON 1 = 1 JOIN other.sch.x y ON 1 = 1"
    )
    assert check.tables_in(sql) == ["cat.sch.loans", "t", "cat.sch.customers", "other.sch.x"]
    assert check.foreign(sql, "cat.sch") == ["other.sch.x"]
    assert check.foreign("SELECT EXTRACT(year FROM d) FROM cat.sch.loans", "cat.sch") == []
    assert check.foreign("SELECT * FROM loans", "cat.sch") == ["loans"]  # a bank table left unqualified


def test_dashboard_files_are_not_synced_into_the_app_source() -> None:
    bundle = yaml.safe_load((REPO_ROOT / "databricks.yml").read_text(encoding="utf-8"))
    assert "src/apps/*/aibi/**" in bundle["sync"]["exclude"]
    assert Path(str(build.__file__)).name == "build_aibi.py"
