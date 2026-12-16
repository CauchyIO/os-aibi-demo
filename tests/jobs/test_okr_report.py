"""The thin okr_report task (CAU-2155).

Its parameters, the model it picks in a job and on a laptop, and one run over DuckDB.
"""

import importlib.util
import json
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any

import databricks.sdk
import pytest

from bookdesk.config import DATA_OUT_DIR
from bookdesk.model import AnthropicModel, ModelError, NoModel, gateway, secrets

pytestmark = pytest.mark.unit

TASK = Path(__file__).resolve().parents[2] / "src" / "jobs" / "okr_report.py"
HAVE_DATA = (DATA_OUT_DIR / "cauchy.duckdb").is_file()


def load_task() -> ModuleType:
    spec = importlib.util.spec_from_file_location("okr_report_task", TASK)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_parse_args_reads_the_job_parameters() -> None:
    task = load_task()
    args = task.parse_args(["--bank", "cauchy", "--warehouse-id", "abc", "--as-of", "", "--to", ""])
    assert (args.bank, args.warehouse_id, args.as_of, args.to, args.token_source, args.out_dir, args.profile) == (
        "cauchy",
        "abc",
        "",
        "",
        "auto",
        "",
        "",
    )
    with pytest.raises(SystemExit):
        task.parse_args(["--bank", "abn"])
    with pytest.raises(SystemExit):
        task.parse_args(["--bank", "cauchy", "--token-source", "smtp"])


def test_a_laptop_run_on_the_warehouse_takes_the_named_profile(monkeypatch: pytest.MonkeyPatch) -> None:
    import databricks.sdk

    profiles: list[str] = []

    class FakeClient:
        def __init__(self, profile: str) -> None:
            profiles.append(profile)

    monkeypatch.setattr(databricks.sdk, "WorkspaceClient", FakeClient)
    service = load_task().query_service("abc", {}, "aibi-acc")
    assert profiles == ["aibi-acc"] and service.source == "databricks"


def test_the_warehouse_when_named_and_duckdb_otherwise() -> None:
    task = load_task()
    service = task.query_service("13ee27ac339ceda7", {})
    assert service.source == "databricks" and service.location("cauchy") == ("book_desk_cauchy", "cauchy")


def test_in_a_job_the_model_is_unity_gateway_as_the_jobs_identity_and_no_secret_is_read(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    task = load_task()
    monkeypatch.setenv("DATABRICKS_RUNTIME_VERSION", "client.6")
    clients: list[tuple[Any, ...]] = []

    class JobWorkspace:  # the job's run-as identity: the SDK's default credentials, no profile named
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            clients.append((*args, *kwargs.items()))
            self.config = SimpleNamespace(host="https://adb-1.azuredatabricks.net", authenticate=dict)

    monkeypatch.setattr(databricks.sdk, "WorkspaceClient", JobWorkspace)
    monkeypatch.setattr(secrets, "read_uc_secret_in_job", lambda name: pytest.fail(f"read {name}"))
    model, source, off = task.model_service("cauchy")
    assert isinstance(model, AnthropicModel) and model.provider == "databricks" and off == ""
    assert model.model == "system.ai.claude-sonnet-5-5" and clients == [()]
    assert str(model.client.base_url) == "https://adb-1.azuredatabricks.net/ai-gateway/anthropic/"
    assert source == "Unity Gateway system.ai.claude-sonnet-5-5 as the job's run-as identity (cauchy)"


def test_in_a_job_a_gateway_client_that_cannot_be_built_means_no_model_and_says_so(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    task = load_task()
    monkeypatch.setenv("DATABRICKS_RUNTIME_VERSION", "client.6")

    def refuse() -> Any:
        raise ModelError("MODEL_PROVIDER=databricks needs Databricks credentials (ValueError)")

    monkeypatch.setattr(gateway, "workspace_client", refuse)
    model, source, off = task.model_service("cauchy")
    assert isinstance(model, NoModel) and "needs Databricks credentials (ValueError)" in source
    assert off == "the model's Databricks credentials could not be resolved"


def test_on_a_laptop_the_model_comes_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    task = load_task()
    monkeypatch.delenv("DATABRICKS_RUNTIME_VERSION", raising=False)
    model, source, off = task.model_service("cauchy")  # MODEL_PROVIDER=none in the tests
    assert isinstance(model, NoModel) and source == "none configured" and off == "no model configured"


@pytest.mark.skipif(not HAVE_DATA, reason="needs data/out/<bank>.duckdb")
def test_a_run_over_duckdb_writes_the_mail_with_its_attachment(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    task = load_task()
    code = task.main(
        ["--bank", "cauchy", "--to", "dev@cauchy.io", "--token-source", "none", "--out-dir", str(tmp_path)]
    )
    assert code == 0
    envelope = json.loads(next(tmp_path.glob("*.json")).read_text("utf-8"))
    assert envelope["sent"] is False and envelope["from"] == "noreply@cauchy.io" and envelope["to"] == ["dev@cauchy.io"]
    assert envelope["subject"].startswith("Cauchy Bank OKR summary, ") and envelope["attachments"][0].startswith(
        "cauchy-okr-summary-"
    )
    assert len(list(tmp_path.glob("*.html"))) == 2
    out = capsys.readouterr().out
    assert "queries on duckdb" in out and "6 domains" in out and "not sent (token source none)" in out


@pytest.mark.skipif(not HAVE_DATA, reason="needs data/out/<bank>.duckdb")
def test_run_as_a_script_it_ends_without_system_exit(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # the serverless runner reads SystemExit(0) as a failed task (verify run 817581154763281 on acc)
    import runpy
    import sys

    argv = [
        str(TASK),
        "--bank",
        "cauchy",
        "--to",
        "dev@cauchy.io",
        "--token-source",
        "none",
        "--out-dir",
        str(tmp_path),
    ]
    monkeypatch.setattr(sys, "argv", argv)
    monkeypatch.setattr(sys, "path", list(sys.path))
    runpy.run_path(str(TASK), run_name="__main__")
    assert len(list(tmp_path.glob("*.json"))) == 1
