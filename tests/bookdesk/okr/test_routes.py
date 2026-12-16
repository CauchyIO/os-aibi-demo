"""GET /api/okr and /api/okr/{domain}: the route case of the TypeScript test at 2167673, and the shapes without data."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from bookdesk.app import create_app, create_context

from .okr_builders import HAVE_DATA

pytestmark = pytest.mark.unit


def client(tmp_path: Path, data: Path | None = None) -> TestClient:
    ctx = create_context(data_dir=data, state_db=tmp_path / "state.duckdb", reports_dir=tmp_path / "reports")
    return TestClient(create_app(ctx, scheduler=False))


def test_lists_domains_per_bank_and_refuses_a_domain_the_bank_lacks(tmp_path: Path) -> None:
    c = client(tmp_path, tmp_path / "nodata")
    cauchy = c.get("/api/okr", headers={"x-bank-profile": "cauchy"}).json()
    assert [d["domain"] for d in cauchy] == ["deposits", "loans", "primary-bank", "mortgages", "fraud", "customers"]
    assert cauchy[0] == {
        "domain": "deposits",
        "title": cauchy[0]["title"],
        "page": "/deposits",
        "objective": cauchy[0]["objective"],
        "key_results": 5,
    }
    assert "treasury" not in [d["domain"] for d in cauchy]
    missing = c.get("/api/okr/treasury", headers={"x-bank-profile": "cauchy"})
    assert missing.status_code == 404
    assert missing.json() == {"error": "No OKR for domain 'treasury' at Cauchy Bank"}


def test_without_data_every_key_result_reads_not_measured(tmp_path: Path) -> None:
    body = client(tmp_path, tmp_path / "nodata").get("/api/okr/deposits", headers={"x-bank-profile": "cauchy"}).json()
    assert body["as_of"] == "2026-09"
    assert {k["status"] for k in body["key_results"]} == {"unknown"}
    assert all("No local data" in k["error"] for k in body["key_results"])


@pytest.mark.skipif(not HAVE_DATA, reason="no generated data under data/out")
def test_serves_an_evaluated_domain_per_bank(tmp_path: Path) -> None:
    c = client(tmp_path)
    deposits = c.get("/api/okr/deposits?as_of=2026-09", headers={"x-bank-profile": "cauchy"})
    assert deposits.status_code == 200
    body = deposits.json()
    assert len(body["key_results"]) == 5
    first = body["key_results"][0]
    assert first["status"] == "on_track"
    assert first["baseline"]["as_of"] == "2026-06"
    assert "nib_share_by_month" in first["how_measured"]
    # a month that is not a month falls back to the window's end
    assert c.get("/api/okr/deposits?as_of=sep", headers={"x-bank-profile": "cauchy"}).json()["as_of"] == "2026-09"
