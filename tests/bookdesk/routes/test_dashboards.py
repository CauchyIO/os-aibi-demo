"""
/api/dashboards (CAU-2163): a user builds a dashboard from a question, keeps it, finds it after a
reload; nobody else sees it until it is shared, and then only reads it; the schedule writes the row
the refresh job reads; every tile carries its SQL, and the number guard's note when it rewrote a
title. Runs without the generated data too: tiles then carry their error, the authorization does not change.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from bookdesk.app import AppContext, create_app, create_context
from bookdesk.config import DATA_OUT_DIR
from bookdesk.dashboards.spec import BUILD_BUDGET
from bookdesk.state.dashboard_store import DashboardStore
from bookdesk.state.migrate import apply_migrations
from bookdesk.state.postgres import PostgresStateDb

from ..state.state_dbs import ENGINES, load_fixture, open_test_db

pytestmark = pytest.mark.unit

ANN = {"x-forwarded-email": "Ann.Lee@bank.example", "x-forwarded-preferred-username": "ann.lee@bank.example"}
BOB = {"x-forwarded-email": "bob@bank.example"}
Cauchy = {"x-bank-profile": "cauchy"}


@pytest.fixture(params=ENGINES)
def ctx(request: pytest.FixtureRequest, tmp_path: Path, have_data: bool) -> Iterator[AppContext]:
    """The app over DuckDB, and over Postgres when BOOKDESK_TEST_POSTGRES names one (the store the routes use)."""
    data = DATA_OUT_DIR if have_data else tmp_path / "nodata"
    context = create_context(data_dir=data, state_db=tmp_path / "state.duckdb", reports_dir=tmp_path / "reports")
    db = None
    if request.param == "postgres":
        db = open_test_db("postgres")
        apply_migrations(db)
        context.dashboards = DashboardStore(db)
    try:
        yield context
    finally:
        if isinstance(db, PostgresStateDb):
            db.drop_schema()
            db.close()


@pytest.fixture
def client(ctx: AppContext) -> TestClient:
    return TestClient(create_app(ctx, scheduler=False))


def suggestion(client: TestClient, bank: dict[str, str] = Cauchy) -> str:
    setup = client.get("/api/dashboards/setup", headers={**ANN, **bank}).json()
    assert len(setup["suggestions"]) == 3
    return str(setup["suggestions"][0])


def build_and_keep(client: TestClient, who: dict[str, str] = ANN, bank: dict[str, str] = Cauchy) -> dict[str, Any]:
    built = client.post("/api/dashboards/build", headers={**who, **bank}, json={"question": suggestion(client, bank)})
    assert built.status_code == 200, built.text
    kept = client.post(
        "/api/dashboards", headers={**who, **bank}, json={"conversationId": built.json()["conversationId"]}
    )
    assert kept.status_code == 200, kept.text
    return dict(kept.json())


def test_setup_names_the_builder_the_questions_and_the_jobs_time_zone(client: TestClient) -> None:
    cauchy = client.get("/api/dashboards/setup", headers={**ANN, **Cauchy}).json()
    assert (
        cauchy["builder"] == "prepared"
        and cauchy["modelConfigured"] is False
        and cauchy["me"] == "ann.lee@bank.example"
    )
    # the zone the bank's OKR job runs in (its okr.yaml report.timezone), no profile field
    assert cauchy["defaultTimezone"] == "Europe/Amsterdam" and "Europe/Amsterdam" in cauchy["timezones"]
    assert cauchy["suggestions"]
    assert client.get("/api/dashboards/setup", headers=Cauchy).json()["me"] is None  # no identity, nothing to write as


def test_a_user_builds_keeps_and_finds_it_after_a_reload(client: TestClient) -> None:
    question = suggestion(client)
    built = client.post("/api/dashboards/build", headers={**ANN, **Cauchy}, json={"question": question}).json()
    proposal = built["proposal"]
    assert proposal["note"].startswith("Your question matches the prepared dashboard")
    assert proposal["cost"]["toolCalls"] == 0 and proposal["cost"]["budgetToolCalls"] == BUILD_BUDGET.max_tool_calls
    assert [r["tileId"] for r in proposal["results"]] == [t["tileId"] for t in proposal["spec"]["tiles"]]
    assert [m["role"] for m in built["messages"]] == ["user", "assistant"] and built["messages"][0]["text"] == question
    # the conversation reads back, proposal and all, after a reload of the page
    again = client.get(f"/api/dashboards/conversations/{built['conversationId']}", headers={**ANN, **Cauchy}).json()
    assert again["proposal"]["spec"] == proposal["spec"]
    kept = client.post("/api/dashboards", headers={**ANN, **Cauchy}, json={"conversationId": built["conversationId"]})
    view = kept.json()
    assert view["role"] == "owner" and view["currentVersion"] == 1 and view["lastRun"]["kind"] == "build"
    assert view["sharedWith"] == [] and view["sharedWithEveryone"] is False
    # keeping the same proposal twice makes no second dashboard
    assert (
        client.post(
            "/api/dashboards", headers={**ANN, **Cauchy}, json={"conversationId": built["conversationId"]}
        ).status_code
        == 409
    )
    # nor after a refused question in the same conversation: the kept proposal is still the last one
    refused = client.post(
        "/api/dashboards/build",
        headers={**ANN, **Cauchy},
        json={"question": "What is the weather in Delft?", "conversationId": built["conversationId"]},
    ).json()
    assert refused["refusal"] and refused["proposal"]["spec"] == proposal["spec"]
    assert (
        client.post(
            "/api/dashboards", headers={**ANN, **Cauchy}, json={"conversationId": built["conversationId"]}
        ).status_code
        == 409
    )
    listed = client.get("/api/dashboards", headers={**ANN, **Cauchy}).json()
    assert [d["dashboardId"] for d in listed] == [view["dashboardId"]] and listed[0]["lastRunAt"]


def test_nobody_else_sees_it_until_it_is_shared_and_then_only_reads_it(client: TestClient) -> None:
    view = build_and_keep(client)
    did = view["dashboardId"]
    assert client.get("/api/dashboards", headers={**BOB, **Cauchy}).json() == []
    assert client.get(f"/api/dashboards/{did}", headers={**BOB, **Cauchy}).status_code == 404
    assert client.get(f"/api/dashboards/{did}/versions", headers={**BOB, **Cauchy}).status_code == 404
    assert client.post(f"/api/dashboards/{did}/refresh", headers={**BOB, **Cauchy}).status_code == 404

    shared = client.put(
        f"/api/dashboards/{did}/shares", headers={**ANN, **Cauchy}, json={"people": ["Bob@Bank.example"]}
    )
    assert shared.json()["sharedWith"] == ["bob@bank.example"]
    listed = client.get("/api/dashboards", headers={**BOB, **Cauchy})
    assert [(d["dashboardId"], d["role"], d["ownerName"]) for d in listed.json()] == [(did, "viewer", "Ann Lee")]
    seen = client.get(f"/api/dashboards/{did}", headers={**BOB, **Cauchy})
    assert seen.status_code == 200 and seen.json()["role"] == "viewer"
    # a viewer's views carry no address: no owner email, no recipients, no share list
    assert "bank.example" not in listed.text and "bank.example" not in seen.text
    assert seen.json()["sharedWith"] is None

    schedule = {
        "frequency": "daily",
        "timeOfDay": "07:00",
        "timezone": "Europe/Amsterdam",
        "recipients": ["bob@bank.example"],
    }
    for method, path, body in [
        ("post", f"/api/dashboards/{did}/refresh", None),
        ("put", f"/api/dashboards/{did}/schedule", schedule),
        ("delete", f"/api/dashboards/{did}/schedule", None),
        ("put", f"/api/dashboards/{did}/shares", {"people": [], "everyone": True}),
        ("post", f"/api/dashboards/{did}/versions/1/restore", None),
        ("delete", f"/api/dashboards/{did}", None),
        ("post", "/api/dashboards/build", {"question": suggestion(client), "dashboardId": did}),
    ]:
        res = client.request(method, path, headers={**BOB, **Cauchy}, json=body)
        assert res.status_code == 403, (method, path, res.text)
    # nor can a viewer keep the owner's conversation
    assert (
        client.put(f"/api/dashboards/{did}", headers={**BOB, **Cauchy}, json={"conversationId": "0" * 32}).status_code
        == 403
    )

    # shared with everyone in the app, then private again
    client.put(f"/api/dashboards/{did}/shares", headers={**ANN, **Cauchy}, json={"people": [], "everyone": True})
    carl = {"x-forwarded-email": "carl@bank.example"}
    assert len(client.get("/api/dashboards", headers={**carl, **Cauchy}).json()) == 1
    client.put(f"/api/dashboards/{did}/shares", headers={**ANN, **Cauchy}, json={"people": [], "everyone": False})
    assert client.get("/api/dashboards", headers={**carl, **Cauchy}).json() == []
    assert client.get("/api/dashboards", headers={**BOB, **Cauchy}).json() == []


def test_a_conversation_is_its_owners_only(client: TestClient) -> None:
    built = client.post(
        "/api/dashboards/build", headers={**ANN, **Cauchy}, json={"question": suggestion(client)}
    ).json()
    cid = built["conversationId"]
    assert client.get(f"/api/dashboards/conversations/{cid}", headers={**BOB, **Cauchy}).status_code == 404
    assert client.post("/api/dashboards", headers={**BOB, **Cauchy}, json={"conversationId": cid}).status_code == 404
    res = client.post(
        "/api/dashboards/build", headers={**BOB, **Cauchy}, json={"question": "fraud", "conversationId": cid}
    )
    assert res.status_code == 404


def test_without_an_identity_nothing_is_written(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    question = suggestion(client)
    res = client.post("/api/dashboards/build", headers=Cauchy, json={"question": question})
    assert res.status_code == 401 and "DEVELOPER_EMAIL" in res.json()["error"]
    monkeypatch.setenv("DATABRICKS_APP_NAME", "book-desk-cauchy")
    res = client.post("/api/dashboards/build", headers=Cauchy, json={"question": question})
    assert res.status_code == 401 and "X-Forwarded-Email" in res.json()["error"]
    assert client.get("/api/dashboards", headers=Cauchy).status_code == 401
    # locally the developer's address is the owner
    monkeypatch.delenv("DATABRICKS_APP_NAME")
    monkeypatch.setenv("DEVELOPER_EMAIL", "Dev@Cauchy.io")
    assert build_and_keep(client, who={})["role"] == "owner"
    assert client.get("/api/dashboards", headers={**ANN, **Cauchy}).json() == []


def test_an_unknown_question_is_the_error_state_with_the_questions_it_knows(client: TestClient) -> None:
    res = client.post(
        "/api/dashboards/build", headers={**ANN, **Cauchy}, json={"question": "What is the weather in Delft?"}
    )
    body = res.json()
    # a refusal is the conversation's answer, not a failed request
    assert res.status_code == 200 and body["proposal"] is None
    assert body["refusal"]["error"] == "I can build these three from the bank's saved queries; pick one below."
    assert len(body["refusal"]["suggestions"]) == 3
    convo = client.get(f"/api/dashboards/conversations/{body['conversationId']}", headers={**ANN, **Cauchy}).json()
    assert [m["role"] for m in convo["messages"]] == ["user", "assistant"] and convo["refusal"] == body["refusal"]
    # then a question it knows, in the same conversation: the proposal, and no refusal any more
    question = convo["refusal"]["suggestions"][1]
    again = client.post(
        "/api/dashboards/build",
        headers={**ANN, **Cauchy},
        json={"question": question, "conversationId": body["conversationId"]},
    ).json()
    assert again["refusal"] is None and again["proposal"]["spec"]["question"] == question
    assert client.post("/api/dashboards/build", headers={**ANN, **Cauchy}, json={"question": "x"}).status_code == 400


def test_edit_goes_back_to_the_conversation_and_saves_a_version(client: TestClient) -> None:
    view = build_and_keep(client)
    did = view["dashboardId"]
    other = client.get("/api/dashboards/setup", headers={**ANN, **Cauchy}).json()["suggestions"][1]
    edit = client.post(
        "/api/dashboards/build", headers={**ANN, **Cauchy}, json={"question": other, "dashboardId": did}
    ).json()
    assert edit["dashboardId"] == did
    saved = client.put(
        f"/api/dashboards/{did}", headers={**ANN, **Cauchy}, json={"conversationId": edit["conversationId"]}
    )
    assert saved.status_code == 200 and saved.json()["currentVersion"] == 2
    # the edit conversation cannot become a second dashboard, and a new-dashboard conversation cannot overwrite this one
    assert (
        client.post(
            "/api/dashboards", headers={**ANN, **Cauchy}, json={"conversationId": edit["conversationId"]}
        ).status_code
        == 409
    )
    versions = client.get(f"/api/dashboards/{did}/versions", headers={**ANN, **Cauchy}).json()
    assert [(v["version"], v["current"]) for v in versions] == [(2, True), (1, False)]
    restored = client.post(f"/api/dashboards/{did}/versions/1/restore", headers={**ANN, **Cauchy}).json()
    assert restored["currentVersion"] == 3 and restored["spec"]["title"] == view["spec"]["title"]
    # a change that is the same dashboard again saves nothing new
    same = client.post(
        "/api/dashboards/build", headers={**ANN, **Cauchy}, json={"question": view["question"], "dashboardId": did}
    ).json()
    unchanged = client.put(
        f"/api/dashboards/{did}", headers={**ANN, **Cauchy}, json={"conversationId": same["conversationId"]}
    )
    assert unchanged.json()["currentVersion"] == 3
    assert client.delete(f"/api/dashboards/{did}", headers={**ANN, **Cauchy}).json() == {"ok": True}
    assert client.get("/api/dashboards", headers={**ANN, **Cauchy}).json() == []


def test_scheduling_writes_the_row_the_refresh_job_reads(client: TestClient, ctx: AppContext) -> None:
    did = build_and_keep(client)["dashboardId"]
    body = {
        "frequency": "weekly",
        "weekday": 1,
        "timeOfDay": "07:30",
        "timezone": "Europe/Amsterdam",
        "recipients": ["ann.lee@bank.example", "Bob@Bank.example"],
    }
    saved = client.put(f"/api/dashboards/{did}/schedule", headers={**ANN, **Cauchy}, json=body).json()
    assert saved["active"] and saved["recipients"] == ["ann.lee@bank.example", "bob@bank.example"]
    next_run = datetime.fromisoformat(saved["nextRunAt"].replace("Z", "+00:00"))
    # 07:30 in Amsterdam on a Monday is 05:30 or 06:30 UTC
    assert next_run.isoweekday() == 1 and next_run.strftime("%H:%M") in ("05:30", "06:30")
    due = ctx.dashboards.due_schedules("cauchy", next_run)
    assert [(s.dashboard_id, s.owner_email, s.frequency) for s in due] == [(did, "ann.lee@bank.example", "weekly")]
    assert ctx.dashboards.due_schedules("other", next_run) == []
    view = client.get(f"/api/dashboards/{did}", headers={**ANN, **Cauchy}).json()
    assert view["schedule"]["nextRunAt"] == saved["nextRunAt"]
    listed = client.get("/api/dashboards", headers={**ANN, **Cauchy}).json()[0]
    assert listed["scheduleActive"] and listed["nextRunAt"] == saved["nextRunAt"]
    bad = client.put(f"/api/dashboards/{did}/schedule", headers={**ANN, **Cauchy}, json={**body, "weekday": None})
    assert bad.status_code == 400 and "weekday" in bad.json()["error"]
    assert (
        client.put(
            f"/api/dashboards/{did}/schedule", headers={**ANN, **Cauchy}, json={**body, "timezone": "Mars/Base"}
        ).status_code
        == 400
    )
    assert client.delete(f"/api/dashboards/{did}/schedule", headers={**ANN, **Cauchy}).json() == {"ok": True}
    stopped = client.get(f"/api/dashboards/{did}", headers={**ANN, **Cauchy}).json()["schedule"]
    assert stopped["active"] is False and stopped["nextRunAt"] is None
    assert ctx.dashboards.due_schedules("cauchy", next_run) == []


def test_every_tile_carries_its_sql_and_as_of_and_the_guard_note(client: TestClient, ctx: AppContext) -> None:
    view = build_and_keep(client)
    run = view["lastRun"]
    assert run["asOf"] == "2026-09"
    for tile in view["spec"]["tiles"]:
        assert tile["sql"].upper().lstrip().startswith(("SELECT", "WITH", "--")), tile["tileId"]
        assert tile["guardNote"] is None
    assert {r["tileId"] for r in run["results"]} == {t["tileId"] for t in view["spec"]["tiles"]}
    assert all(r["ranAt"] for r in run["results"])
    # a tile whose title the number guard rewrote says so
    spec = load_fixture("cauchy_savings_since_rate_cut.json")
    first = spec.tiles[0]
    noted = first.model_copy(
        update={
            "provenance": first.provenance.model_copy(
                update={
                    "guard_note": "The model's title named 4.2% where the data holds 3.9%; the title was rewritten."
                }
            )
        }
    )
    d = ctx.dashboards.create(
        spec.model_copy(update={"tiles": [noted, *spec.tiles[1:]]}), "agent", actor="ann.lee@bank.example"
    )
    got = client.get(f"/api/dashboards/{d.dashboard_id}", headers={**ANN, **Cauchy}).json()
    tiles = {t["tileId"]: t for t in got["spec"]["tiles"]}
    assert tiles[first.tile_id]["guardNote"].startswith("The model's title named 4.2%")
    sql_tile = next(t for t in spec.tiles if t.sql is not None)
    assert tiles[sql_tile.tile_id]["sql"] == sql_tile.sql and tiles[sql_tile.tile_id]["queryKey"] is None
    assert got["lastRun"] is None  # never refreshed: the page says so instead of showing figures


def test_the_builder_slot_can_be_swapped(ctx: AppContext) -> None:
    """The session swaps CAU-2162's builder into the context; the routes read the slot at every build."""
    from bookdesk.dashboards.builder import BuildCost, BuildResult
    from bookdesk.dashboards.spec import DashboardSpec

    seen: list[str] = []

    class Agent:
        def build(self, *, bank: str, owner: str, question: str, previous: DashboardSpec | None = None) -> BuildResult:
            seen.append(owner)
            spec = load_fixture("cauchy_customer_kpis.json")
            return BuildResult(
                spec=spec, note="agent", cost=BuildCost(tool_calls=3, input_tokens=10, output_tokens=5, seconds=1.0)
            )

    client = TestClient(create_app(ctx, scheduler=False))
    ctx.dashboard_builder = Agent()
    assert client.get("/api/dashboards/setup", headers={**ANN, **Cauchy}).json()["builder"] == "agent"
    built = client.post("/api/dashboards/build", headers={**ANN, **Cauchy}, json={"question": "anything at all"}).json()
    assert built["proposal"]["note"] == "agent" and seen == ["ann.lee@bank.example"]
