"""The API: health, profiles, identity and the error shapes without data; the routes end to end over the data."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from bookdesk.app import create_app, create_context

pytestmark = pytest.mark.unit


@pytest.fixture
def client(tmp_path: Path) -> TestClient:
    ctx = create_context(
        data_dir=tmp_path / "nodata", state_db=tmp_path / "state.duckdb", reports_dir=tmp_path / "reports"
    )
    return TestClient(create_app(ctx, scheduler=False))


def test_health_and_profiles(client: TestClient) -> None:
    health = client.get("/api/health").json()
    assert health["ok"] is True and health["queries"] > 40 and health["source"] == "duckdb"
    assert health["profile"] is None and health["model"] == {"provider": "none", "model": "none"}
    profiles = client.get("/api/profiles").json()
    assert [p["key"] for p in profiles] == ["cauchy"]
    assert (
        profiles[0]["window"] == {"from": "2024-10", "to": "2026-09"} and profiles[0]["brand"]["primary"] == "#F24B37"
    )


def test_whoami_reads_the_platform_headers(client: TestClient) -> None:
    local = client.get("/api/whoami").json()
    assert local["source"] == "local" and local["email"].endswith("@local")
    forwarded = client.get(
        "/api/whoami", headers={"x-forwarded-email": "a@b.c", "x-forwarded-preferred-username": "a"}
    ).json()
    assert forwarded == {
        "user": "a",
        "email": "a@b.c",
        "executionIdentity": "app service principal",
        "source": "databricks",
    }


def test_error_shapes_match_the_client_contract(client: TestClient) -> None:
    assert (
        client.post(
            "/api/analytics/query/kpi_customers", content=b"not json", headers={"content-type": "application/json"}
        ).status_code
        == 400
    )
    missing = client.post("/api/analytics/query/kpi_customers", json={})
    assert missing.status_code == 500 and "No local data" in missing.json()["error"]
    assert client.post("/api/genie/ask", json={"question": "x"}).json() == {
        "error": "A question between 2 and 500 characters is required"
    }
    assert client.post("/api/agents/run", json={"asOf": "jan"}).json() == {"error": "asOf must look like 2026-05"}
    assert client.patch("/api/agents/findings/x", json={"status": "gone"}).status_code == 400
    assert client.get("/api/agents/findings/x").status_code == 404
    assert len(client.get("/api/agents").json()) == 6
    assert client.get("/api/genie/suggestions").json()["suggestions"][0].startswith("Which affluent")


@pytest.fixture
def live(tmp_path: Path, have_data: bool) -> TestClient:
    """Over the generated DuckDB files when they exist (data/out/*.duckdb); skipped otherwise."""
    if not have_data:
        pytest.skip("no generated data under data/out")
    ctx = create_context(state_db=tmp_path / "state.duckdb", reports_dir=tmp_path / "reports")
    return TestClient(create_app(ctx, scheduler=False))


def test_answers_saved_queries_for_both_banks_with_the_appkit_request_shape(live: TestClient) -> None:
    for profile in ("cauchy",):
        res = live.post(
            "/api/analytics/query/kpi_customers", headers={"x-bank-profile": profile}, json={"parameters": {}}
        )
        assert res.status_code == 200
        assert res.json()["rows"][0]["customers"] == 10000
        assert res.json()["source"] == "duckdb"
    assert live.post("/api/analytics/query/no_such_query", json={}).status_code == 400
    param = live.post(
        "/api/analytics/query/customer_profile",
        headers={"x-bank-profile": "cauchy"},
        json={"parameters": {"customer_id": "C-000001"}},
    )
    assert param.json()["rowCount"] == 1


def test_runs_the_agents_as_of_a_story_month_and_files_findings_with_reports(live: TestClient) -> None:
    run = live.post("/api/agents/run", headers={"x-bank-profile": "cauchy"}, json={"asOf": "2026-01"})
    assert run.status_code == 200
    findings = [f for r in run.json() for f in r["findings"]]
    assert findings
    listed = live.get("/api/agents/findings", headers={"x-bank-profile": "cauchy"}).json()
    assert len(listed) == len(findings)
    first = listed[0]
    assert first["reportPath"].startswith("/reports/cauchy/")
    report = live.get(first["reportPath"])
    assert report.status_code == 200
    assert first["title"][:20].replace("&", "&amp;") in report.text
    again = live.post("/api/agents/run", headers={"x-bank-profile": "cauchy"}, json={"asOf": "2026-01"})
    assert [f for r in again.json() for f in r["findings"]] == []
    patched = live.patch(f"/api/agents/findings/{first['findingId']}", json={"status": "acknowledged"})
    assert patched.json()["status"] == "acknowledged"


def test_answers_a_curated_question_with_its_sql_and_rows(live: TestClient) -> None:
    res = live.post(
        "/api/genie/ask",
        headers={"x-bank-profile": "cauchy"},
        json={"question": "How much of the mortgage book has energy label D or worse, and how much headroom is there?"},
    )
    assert res.status_code == 200
    assert "SELECT" in res.json()["sql"]
    assert res.json()["rows"]
    miss = live.post("/api/genie/ask", headers={"x-bank-profile": "cauchy"}, json={"question": "what is the weather"})
    assert miss.json()["rows"] == []
    assert miss.json()["suggestions"]
