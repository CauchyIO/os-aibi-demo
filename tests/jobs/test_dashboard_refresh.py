"""The thin dashboard_refresh task (CAU-2164): its parameters, its identity paths in a job (the Graph token from
the `mailsender` service credential, the Lakebase password minted as the run-as principal, the model key read
once with `dbutils.secrets.get` from the bank's Unity Catalog secret, no legacy secret scope), and runs over
DuckDB: one due schedule written to the file sink with its run row, nothing due said twice."""

import importlib.util
import json
import re
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any

import anthropic
import databricks.sdk
import httpx2
import pytest

from bookdesk import job_env
from bookdesk.adapters.graph_mail import ServiceCredentialTokenSource, select_token_source
from bookdesk.config import DATA_OUT_DIR
from bookdesk.dashboards.schedule import ScheduleInput
from bookdesk.dashboards.spec import parse_spec
from bookdesk.model import AnthropicModel, ModelRequest
from bookdesk.state.dashboard_store import DashboardStore
from bookdesk.state.db import DuckDbStateDb
from bookdesk.state.migrate import apply_migrations
from bookdesk.state.postgres import LakebaseCredential

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[2]
TASK = ROOT / "src" / "jobs" / "dashboard_refresh.py"
SPEC = ROOT / "tests" / "fixtures" / "dashboards" / "cauchy_savings_since_rate_cut.json"
HAVE_DATA = (DATA_OUT_DIR / "cauchy.duckdb").is_file()
ENDPOINT = "projects/book-desk/branches/production/endpoints/primary"
SENDER = "f6f69c79-3235-4360-a7dc-1401c1e1b4be"


def load_task() -> ModuleType:
    spec = importlib.util.spec_from_file_location("dashboard_refresh_task", TASK)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_parse_args_reads_the_job_parameters() -> None:
    args = load_task().parse_args(
        ["--bank", "cauchy", "--due-now", "--warehouse-id", "w", "--lakebase-endpoint", ENDPOINT, "--database", "db"]
    )
    assert (args.bank, args.due_now, args.warehouse_id, args.lakebase_endpoint, args.database) == (
        "cauchy",
        True,
        "w",
        ENDPOINT,
        "db",
    )
    assert (args.token_source, args.app_url, args.state_db, args.profile) == ("auto", "", "", "")
    with pytest.raises(SystemExit):
        load_task().parse_args(["--bank", "abn"])


def test_in_a_job_the_graph_token_comes_from_the_mailsender_service_credential() -> None:
    source = select_token_source({"DATABRICKS_RUNTIME_VERSION": "client.6"})
    assert isinstance(source, ServiceCredentialTokenSource) and source.credential_name == "mailsender"
    assert select_token_source({}) is None  # a laptop writes the mail instead


def test_in_a_job_the_postgres_password_is_minted_as_the_run_as_principal(monkeypatch: pytest.MonkeyPatch) -> None:
    minted: list[str] = []
    endpoint_status = SimpleNamespace(hosts=SimpleNamespace(host="ep-x.database.eastus.azuredatabricks.net"))

    def generate(endpoint: str) -> Any:
        minted.append(endpoint)
        return SimpleNamespace(token="t")

    client = SimpleNamespace(
        postgres=SimpleNamespace(
            get_endpoint=lambda name: SimpleNamespace(status=endpoint_status),
            generate_database_credential=generate,
        ),
        current_user=SimpleNamespace(me=lambda: SimpleNamespace(user_name=SENDER)),
    )
    import databricks.sdk

    monkeypatch.setattr(databricks.sdk, "WorkspaceClient", lambda **kw: client)
    required: list[object] = []
    task = load_task()
    monkeypatch.setattr(task, "require_migrated", required.append)
    db = task.state_db(
        task.parse_args(["--bank", "cauchy", "--lakebase-endpoint", ENDPOINT, "--database", "book_desk_cauchy"])
    )
    assert required == [db]  # the job never migrates: the app owns the schema
    assert db._kwargs == {
        "host": "ep-x.database.eastus.azuredatabricks.net",
        "dbname": "book_desk_cauchy",
        "user": SENDER,  # the run-as service principal's application id is its Postgres role
        "sslmode": "require",
        "connect_timeout": 30,
        "application_name": "bookdesk-job",
    }
    assert isinstance(db._password, LakebaseCredential) and db._password.endpoint == ENDPOINT
    assert db._password() == "t" and minted == [ENDPOINT]
    assert (
        db.location
        == f"lakebase ep-x.database.eastus.azuredatabricks.net/book_desk_cauchy as {SENDER} (schema bookdesk)"
    )


def test_in_a_job_each_model_request_carries_the_job_identitys_fresh_token(monkeypatch: pytest.MonkeyPatch) -> None:
    """The refresh job's interpretation through Unity Gateway as its run-as identity, a token per request."""
    tokens = iter(["job-token-1", "job-token-2"])
    config = SimpleNamespace(
        host="https://adb-1.azuredatabricks.net", authenticate=lambda: {"Authorization": f"Bearer {next(tokens)}"}
    )
    monkeypatch.setenv("DATABRICKS_RUNTIME_VERSION", "client.6")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-must-not-be-read")
    monkeypatch.setattr(databricks.sdk, "WorkspaceClient", lambda: SimpleNamespace(config=config))
    model, source, off = job_env.model_service("cauchy")
    assert isinstance(model, AnthropicModel) and model.provider == "databricks" and off == ""
    assert source.startswith("Unity Gateway system.ai.claude-sonnet-5-5 as the job's run-as identity")
    seen: list[httpx2.Request] = []
    body = {
        "id": "m", "type": "message", "role": "assistant", "model": model.model, "stop_reason": "end_turn",
        "content": [{"type": "text", "text": "ok"}], "usage": {"input_tokens": 1, "output_tokens": 1},
    }  # fmt: skip

    def answer(request: httpx2.Request) -> httpx2.Response:
        seen.append(request)
        return httpx2.Response(200, json=body)

    model.client = model.client.with_options(  # the transport only; the client's middleware is kept
        http_client=anthropic.DefaultHttpxClient(transport=httpx2.MockTransport(answer))
    )
    for _ in range(2):
        model.complete(ModelRequest(system="s", user="u"))
    assert [r.headers["authorization"] for r in seen] == ["Bearer job-token-1", "Bearer job-token-2"]
    assert not any("x-api-key" in r.headers for r in seen)


def test_on_a_laptop_databricks_names_the_cli_profile(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DATABRICKS_RUNTIME_VERSION", raising=False)
    monkeypatch.setenv("MODEL_PROVIDER", "databricks")
    config = SimpleNamespace(host="https://adb-1.azuredatabricks.net", authenticate=dict)
    monkeypatch.setattr(databricks.sdk, "WorkspaceClient", lambda: SimpleNamespace(config=config))
    model, source, off = job_env.model_service("cauchy")
    assert model.provider == "databricks" and off == ""
    assert source == "Unity Gateway system.ai.claude-sonnet-5-5 as the Databricks CLI profile"


def test_no_legacy_secret_scope_and_one_secret_read_in_the_engine_and_the_tasks() -> None:
    sources = [*sorted((ROOT / "src" / "bookdesk").rglob("*.py")), *sorted((ROOT / "src" / "jobs").glob("*.py"))]
    texts = {p: p.read_text(encoding="utf-8") for p in sources}
    assert not [p for p, t in texts.items() if re.search(r"scope\s*=|list_scopes|secrets\.get\(\s*[\"']", t)]
    readers = [p.name for p, t in texts.items() if "secrets.get(" in t]
    assert readers == ["secrets.py"]  # bookdesk/model/secrets.py, read_uc_secret_in_job


def scheduled_state(path: Path, due: bool = True) -> str:
    """A dev state file with the savings dashboard scheduled daily at 09:00 Amsterdam, due now when `due`."""
    moment = datetime.now(UTC) - timedelta(days=2 if due else 0)
    db = DuckDbStateDb.open(path)
    apply_migrations(db)
    store = DashboardStore(db, clock=lambda: moment)
    d = store.create(parse_spec(SPEC.read_text("utf-8")), "agent", actor="dev@cauchy.io")
    rule = ScheduleInput(
        frequency="daily", time_of_day="09:00", timezone="Europe/Amsterdam", recipients=["dev@cauchy.io"]
    )
    store.set_schedule("cauchy", d.dashboard_id, rule, actor="dev@cauchy.io")
    return d.dashboard_id


@pytest.mark.skipif(not HAVE_DATA, reason="needs data/out/cauchy.duckdb")
def test_a_run_over_duckdb_writes_the_run_and_the_mail_from_noreply_to_the_recipients(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    state = tmp_path / "state.duckdb"
    dashboard_id = scheduled_state(state)
    argv = ["--bank", "cauchy", "--due-now", "--state-db", str(state), "--out-dir", str(tmp_path / "mail")]
    assert load_task().main([*argv, "--token-source", "none", "--app-url", "http://localhost:5174"]) == 0
    envelope = json.loads(next((tmp_path / "mail").glob("*.json")).read_text("utf-8"))
    assert envelope["sent"] is False and envelope["from"] == "noreply@cauchy.io" and envelope["to"] == ["dev@cauchy.io"]
    html = next((tmp_path / "mail").glob("*.html")).read_text("utf-8")
    assert f"http://localhost:5174/dashboards/{dashboard_id}" in html
    store = DashboardStore(DuckDbStateDb.open(state))
    (run,) = store.runs("cauchy", dashboard_id, "dev@cauchy.io")
    assert run.kind == "schedule" and run.status == "succeeded" and run.sent_at is not None
    out = capsys.readouterr().out
    assert (
        "queries on duckdb" in out
        and "mail token from none (written)" in out
        and "cauchy done: 0 sent, 1 written" in out
    )


@pytest.mark.skipif(not HAVE_DATA, reason="needs data/out/cauchy.duckdb")
def test_two_runs_with_nothing_due_send_nothing_and_log_it(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    state = tmp_path / "state.duckdb"
    scheduled_state(state, due=False)
    argv = ["--bank", "cauchy", "--due-now", "--state-db", str(state), "--out-dir", str(tmp_path / "mail")]
    task = load_task()
    assert task.main(argv) == 0 and task.main(argv) == 0
    assert not (tmp_path / "mail").exists()
    lines = [line for line in capsys.readouterr().out.splitlines() if "no schedule due for cauchy at " in line]
    assert len(lines) == 2 and all(line.endswith(": nothing refreshed, nothing sent") for line in lines)


def test_without_due_now_it_lists_and_runs_nothing(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    state = tmp_path / "state.duckdb"
    dashboard_id = scheduled_state(state)
    assert load_task().main(["--bank", "cauchy", "--state-db", str(state)]) == 0
    out = capsys.readouterr().out
    assert "1 schedule(s) due" in out and dashboard_id in out and "listed only; --due-now runs them" in out
    assert DashboardStore(DuckDbStateDb.open(state)).runs("cauchy", dashboard_id, "dev@cauchy.io") == []


@pytest.mark.skipif(not HAVE_DATA, reason="needs data/out/cauchy.duckdb")
def test_run_as_a_script_it_ends_without_system_exit(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # the serverless runner reads SystemExit(0) as a failed task (CAU-2155)
    import runpy
    import sys

    state = tmp_path / "state.duckdb"
    scheduled_state(state, due=False)
    monkeypatch.setattr(sys, "argv", [str(TASK), "--bank", "cauchy", "--due-now", "--state-db", str(state)])
    monkeypatch.setattr(sys, "path", list(sys.path))
    runpy.run_path(str(TASK), run_name="__main__")
