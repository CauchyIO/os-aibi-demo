"""
AC1 of CAU-2173: the Python OKR module answers as the TypeScript one did. The fixtures are the
TypeScript module's output at commit 2167673 (CAU-2153's head before its rebase), written by
`fixtures/capture_oracle.mjs`: the wire output of GET /api/okr and /api/okr/<domain>?as_of=2026-09
for the bank through the Express app, every key result at its baseline month (and a glide key
result the month after), and the zod loader's message for 28 bad inputs.

CAU-2180 moved the data on purpose (the book observed at the window end): the evaluated domains and the
baselines were refreshed from the Python module by `tests/bookdesk/refresh_fixtures.py fixtures`
(`meta.refreshed`), the loader's messages and the 404 body are still the TypeScript module's.

Status words, strings, keys and the shape compare exactly; numbers to one part in a million,
because DuckDB's ROUND(SUM()) moves by one unit between runs of either engine (OA-037).
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

import pytest

from bookdesk.banks import okr_configs, query_catalog
from bookdesk.config import DATA_OUT_DIR
from bookdesk.data import DuckDbQueryService, default_duckdb_paths
from bookdesk.jsonish import plain
from bookdesk.okr import (
    OkrConfigError,
    domain_summaries,
    evaluate_domain,
    evaluate_key_result,
    parse_okr_config,
)
from bookdesk.okr.compute import shift_month

from .okr_builders import HAVE_DATA

pytestmark = pytest.mark.unit

FIXTURES = Path(__file__).parent / "fixtures"
QUERIES = query_catalog()
CONFIGS = okr_configs(QUERIES)
REL = 1e-6


def load(name: str) -> dict[str, Any]:
    data: dict[str, Any] = json.loads((FIXTURES / name).read_text(encoding="utf-8"))
    return data


def differences(a: Any, b: Any, path: str = "") -> list[str]:
    """Where two JSON values differ; an integral double and an integer are the same number."""
    if isinstance(a, bool) or isinstance(b, bool):
        return [] if a is b else [f"{path}: {a!r} != {b!r}"]
    if isinstance(a, int | float) and isinstance(b, int | float):
        return [] if math.isclose(a, b, rel_tol=REL, abs_tol=1e-12) else [f"{path}: {a!r} != {b!r}"]
    if isinstance(a, dict) and isinstance(b, dict):
        if a.keys() != b.keys():
            return [f"{path}: keys {sorted(set(a) ^ set(b))}"]
        return [d for k in a for d in differences(a[k], b[k], f"{path}.{k}")]
    if isinstance(a, list) and isinstance(b, list):
        if len(a) != len(b):
            return [f"{path}: {len(a)} items != {len(b)}"]
        return [d for i, (x, y) in enumerate(zip(a, b, strict=True)) for d in differences(x, y, f"{path}[{i}]")]
    return [] if a == b else [f"{path}: {a!r} != {b!r}"]


WIRE = load("okr-2026-09.json")
DOMAINS = [(bank, domain) for bank in WIRE["banks"] for domain in WIRE["banks"][bank]["domains"]]


def test_the_oracle_covers_29_key_results() -> None:
    assert WIRE["meta"]["commit"] == "2167673" and WIRE["meta"]["as_of"] == "2026-09"
    assert sum(len(WIRE["banks"][b]["domains"][d]["key_results"]) for b, d in DOMAINS) == 29
    assert len(load("baselines.json")["baselines"]) == 29


@pytest.mark.parametrize("bank", WIRE["banks"])
def test_lists_the_same_domains(bank: str) -> None:
    assert differences(domain_summaries(CONFIGS.get(bank)), WIRE["banks"][bank]["summary"]) == []


@pytest.mark.skipif(not HAVE_DATA, reason="no generated data under data/out")
@pytest.mark.parametrize(("bank", "domain"), DOMAINS, ids=[f"{b}-{d}" for b, d in DOMAINS])
def test_evaluates_every_key_result_as_the_typescript_module_did(bank: str, domain: str) -> None:
    service = DuckDbQueryService(default_duckdb_paths(DATA_OUT_DIR), QUERIES)
    try:
        config = CONFIGS[bank]
        found = next(d for d in config.domains if d.domain == domain)
        got = plain(evaluate_domain(config, found, "2026-09", lambda key, p: service.run_query(bank, key, p)))
    finally:
        service.close()
    expected = WIRE["banks"][bank]["domains"][domain]
    assert [k["status"] for k in got["key_results"]] == [k["status"] for k in expected["key_results"]]
    assert differences(got, expected, f"{bank}.{domain}") == []


@pytest.mark.skipif(not HAVE_DATA, reason="no generated data under data/out")
def test_recomputes_every_baseline_as_the_typescript_module_did() -> None:
    service = DuckDbQueryService(default_duckdb_paths(DATA_OUT_DIR), QUERIES)
    found: list[str] = []
    try:
        for row in load("baselines.json")["baselines"]:
            bank = row["bank"]
            k = next(
                k
                for d in CONFIGS[bank].domains
                if d.domain == row["domain"]
                for k in d.key_results
                if k.key == row["key"]
            )

            def run(key: str, p: dict[str, Any], bank: str = bank) -> list[dict[str, Any]]:
                return service.run_query(bank, key, p)

            r = evaluate_key_result(k, k.baseline.as_of, run)
            got: dict[str, Any] = {"value": r["value"], "status": r["status"], "error": r.get("error")}
            want = {"value": row["value"], "status": row["status"], "error": row["error"]}
            if "next" in row:
                n = evaluate_key_result(k, shift_month(k.baseline.as_of, 1), run)
                got["next"] = {"as_of": n["as_of"], "value": n["value"], "status": n["status"]}
                want["next"] = row["next"]
            found += differences(got, want, f"{bank}.{row['domain']}.{row['key']}")
    finally:
        service.close()
    assert found == []


ERRORS = load("errors.json")["errors"]


@pytest.mark.parametrize("name", list(ERRORS))
def test_the_loader_says_what_zod_said(name: str) -> None:
    case = ERRORS[name]
    try:
        parse_okr_config(case["yaml"], QUERIES.for_bank("cauchy"), "okr")
        message = None
    except OkrConfigError as err:
        message = str(err)
    assert message == case["error"]


def test_the_404_body_is_the_same(tmp_path: Path) -> None:
    from fastapi.testclient import TestClient

    from bookdesk.app import create_app, create_context

    nf = WIRE["not_found"]
    ctx = create_context(
        data_dir=tmp_path / "nodata", state_db=tmp_path / "state.duckdb", reports_dir=tmp_path / "reports"
    )
    res = TestClient(create_app(ctx, scheduler=False)).get(
        f"/api/okr/{nf['domain']}", headers={"x-bank-profile": nf["bank"]}
    )
    assert (res.status_code, res.json()) == (nf["status"], nf["body"])
