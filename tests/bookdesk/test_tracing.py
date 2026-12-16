"""
Where traces go (CAU-2155, CAU-2186, CAU-2190) and what every agent's trace is tagged with. Tracing stays off in
every test (tests/conftest.py pins `BOOKDESK_TRACING=off`): the mlflow calls that would write are
replaced here, never made.
"""

import logging
import os
from pathlib import Path
from typing import Any, cast

import mlflow
import pytest
from mlflow.entities import Experiment
from mlflow.entities.trace_location import UnityCatalog

import bookdesk.agents.narrator as narrator_module
import bookdesk.agents.runner as runner_module
import bookdesk.genie.model_genie as genie_module
import bookdesk.tracing as tracing
from bookdesk import config
from bookdesk.agents.narrator import OKR_NARRATOR, Narrator
from bookdesk.agents.runner import AgentRunner
from bookdesk.genie.model_genie import ASK_AGENT, ModelGenie
from bookdesk.identity import NOBODY, Identity, reset_identity, set_identity
from bookdesk.model.model_service import NoModel

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[2]
DESTINATION_VARS = (
    "BOOKDESK_TRACING",
    "MLFLOW_TRACKING_URI",
    "MLFLOW_EXPERIMENT_ID",
    "MLFLOW_EXPERIMENT_NAME",
    "DATABRICKS_RUNTIME_VERSION",
    "DATABRICKS_HOST",
    "DATABRICKS_CLIENT_ID",
    "DATABRICKS_TOKEN",
    "MLFLOW_ALLOW_FILE_STORE",
)


@pytest.fixture
def calls(monkeypatch: pytest.MonkeyPatch) -> list[Any]:
    """A fresh `configure_tracing` with every mlflow call that would write recorded instead."""
    seen: list[Any] = []
    monkeypatch.setattr(tracing, "_configured", False)
    monkeypatch.setattr(mlflow.tracing, "disable", lambda: seen.append("disable"))
    monkeypatch.setattr(mlflow, "set_tracking_uri", lambda uri: seen.append(("uri", uri)))

    def set_experiment(name: str | None = None, experiment_id: str | None = None) -> None:
        seen.append(("experiment", name, experiment_id))

    monkeypatch.setattr(mlflow, "set_experiment", set_experiment)
    for var in DESTINATION_VARS:
        monkeypatch.delenv(var, raising=False)
    return seen


@pytest.mark.parametrize("tracking_uri", [None, "databricks"])
def test_a_job_without_experiment_disables_tracing(
    monkeypatch: pytest.MonkeyPatch, calls: list[Any], tracking_uri: str | None
) -> None:
    if tracking_uri:  # the serverless runtime sets the URI and no experiment (verify run 459304620318178)
        monkeypatch.setenv("MLFLOW_TRACKING_URI", tracking_uri)
    monkeypatch.setenv("DATABRICKS_RUNTIME_VERSION", "client.6")
    assert tracing.configure_tracing() == "off" and calls == ["disable"]


def test_an_app_with_its_experiment_resource_traces_to_the_experiment_id(
    monkeypatch: pytest.MonkeyPatch, calls: list[Any]
) -> None:
    # resources/apps.yml: MLFLOW_TRACKING_URI=databricks, MLFLOW_EXPERIMENT_ID from `value_from: experiment`
    monkeypatch.setenv("MLFLOW_TRACKING_URI", "databricks")
    monkeypatch.setenv("MLFLOW_EXPERIMENT_ID", "1234567890")
    monkeypatch.setenv("DATABRICKS_HOST", "https://example.azuredatabricks.net")
    monkeypatch.setenv("DATABRICKS_CLIENT_ID", "app-principal")
    assert tracing.configure_tracing() == "env"
    assert calls == [("experiment", None, "1234567890")]


def experiment(location: UnityCatalog | None) -> Experiment:
    return Experiment("1234567890", "/Users/x/e", "dbfs:/e", "active", trace_location=location)


def test_the_log_line_names_the_unity_catalog_table_an_experiment_is_bound_to(
    monkeypatch: pytest.MonkeyPatch, calls: list[Any], caplog: pytest.LogCaptureFixture
) -> None:
    # resources/experiments.yml binds each bank's experiment to book_desk_<bank>.traces with the prefix `agents`
    bound = experiment(UnityCatalog(catalog_name="book_desk_cauchy", schema_name="traces", table_prefix="agents"))
    monkeypatch.setattr(mlflow, "set_experiment", lambda name=None, experiment_id=None: bound)
    monkeypatch.setenv("MLFLOW_TRACKING_URI", "databricks")
    monkeypatch.setenv("MLFLOW_EXPERIMENT_ID", "1234567890")
    with caplog.at_level(logging.INFO, logger="bookdesk.tracing"):
        assert tracing.configure_tracing() == "env"
    assert (
        "MLflow tracing to experiment 1234567890 at databricks, "
        "spans in Unity Catalog book_desk_cauchy.traces.agents_otel_spans" in caplog.messages
    )


def test_trace_destination_says_where_the_spans_go() -> None:
    bound = experiment(UnityCatalog(catalog_name="c", schema_name="s", table_prefix="p"))
    assert tracing.trace_destination(bound) == "spans in Unity Catalog c.s.p_otel_spans"
    assert tracing.trace_destination(experiment(None)) == "spans in the experiment"
    assert tracing.trace_destination(None) == "spans in the experiment"  # what the replaced set_experiment returns


def test_an_experiment_name_still_works(monkeypatch: pytest.MonkeyPatch, calls: list[Any]) -> None:
    # the laptop against acc (CAU-2162's check): a profile URI and a named experiment
    monkeypatch.setenv("MLFLOW_TRACKING_URI", "databricks://aibi-acc")
    monkeypatch.setenv("MLFLOW_EXPERIMENT_NAME", "/Users/someone@example.com/verify-x")
    assert tracing.configure_tracing() == "env"
    assert calls == [("experiment", "/Users/someone@example.com/verify-x", None)]


def test_an_app_with_a_tracking_uri_and_no_experiment_turns_tracing_off(
    monkeypatch: pytest.MonkeyPatch, calls: list[Any]
) -> None:
    monkeypatch.setenv("MLFLOW_TRACKING_URI", "databricks")
    monkeypatch.setenv("DATABRICKS_HOST", "https://example.azuredatabricks.net")
    monkeypatch.setenv("DATABRICKS_CLIENT_ID", "app-principal")
    assert tracing.configure_tracing() == "off" and calls == ["disable"]


def test_an_experiment_that_cannot_be_opened_turns_tracing_off_not_the_app(
    monkeypatch: pytest.MonkeyPatch, calls: list[Any]
) -> None:
    def refused(name: str | None = None, experiment_id: str | None = None) -> None:
        raise PermissionError("PERMISSION_DENIED")

    monkeypatch.setattr(mlflow, "set_experiment", refused)
    monkeypatch.setenv("MLFLOW_TRACKING_URI", "databricks")
    monkeypatch.setenv("MLFLOW_EXPERIMENT_ID", "1234567890")
    assert tracing.configure_tracing() == "off" and calls == ["disable"]


def test_locally_traces_go_to_the_file_store_under_data_out_mlruns(
    monkeypatch: pytest.MonkeyPatch, calls: list[Any], tmp_path: Path
) -> None:
    assert vars(tracing)["DATA_OUT_DIR"] == config.DATA_OUT_DIR
    if not os.environ.get("BANK_DATA_DIR"):  # the developer's own data directory moves the store with it
        assert config.DATA_OUT_DIR == ROOT / "data" / "out"
    monkeypatch.setattr(tracing, "DATA_OUT_DIR", tmp_path)  # the test writes nothing under the checkout
    # configure_tracing sets the opt-in with os.environ; registering it first lets monkeypatch remove it afterwards
    monkeypatch.setenv("MLFLOW_ALLOW_FILE_STORE", "unset")
    monkeypatch.delenv("MLFLOW_ALLOW_FILE_STORE")
    assert tracing.configure_tracing() == "local"
    assert calls == [("uri", (tmp_path / "mlruns").as_uri()), ("experiment", "book-desk", None)]
    assert (tmp_path / "mlruns").is_dir()
    assert os.environ["MLFLOW_ALLOW_FILE_STORE"] == "true"  # MLflow 3.17 refuses the file store without it


def test_the_test_session_runs_with_tracing_off(monkeypatch: pytest.MonkeyPatch) -> None:
    assert os.environ["BOOKDESK_TRACING"] == "off"  # tests/conftest.py
    monkeypatch.setattr(tracing, "_configured", False)
    assert tracing.configure_tracing() == "off"
    with mlflow.start_span(name="probe"):
        assert mlflow.get_current_active_span() is None  # no span is recorded anywhere


@pytest.fixture
def updates(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    seen: list[dict[str, Any]] = []
    monkeypatch.setattr(mlflow, "get_current_active_span", lambda: object())
    monkeypatch.setattr(mlflow, "update_current_trace", lambda **kwargs: seen.append(kwargs))
    return seen


def test_tag_trace_sets_bank_agent_and_the_user_as_mlflow_trace_user(updates: list[dict[str, Any]]) -> None:
    tracing.tag_trace("cauchy", "deposit_outflow", "victor@example.com")
    tracing.tag_trace("cauchy", "okr_narrator", None)
    assert updates == [
        {"tags": {"bank": "cauchy", "agent": "deposit_outflow"}, "user": "victor@example.com"},
        {"tags": {"bank": "cauchy", "agent": "okr_narrator"}, "user": None},
    ]


def test_tag_trace_does_nothing_without_an_open_span(monkeypatch: pytest.MonkeyPatch) -> None:
    def never(**kwargs: Any) -> None:
        raise AssertionError("no trace to update")

    monkeypatch.setattr(mlflow, "get_current_active_span", lambda: None)
    monkeypatch.setattr(mlflow, "update_current_trace", never)
    tracing.tag_trace("cauchy", "ask", "victor@example.com")


def test_the_trace_user_is_the_signed_in_user_else_the_developer_outside_apps(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("DATABRICKS_APP_NAME", raising=False)
    monkeypatch.setenv("DEVELOPER_EMAIL", "Dev@Example.com")
    token = set_identity(Identity(email="Prospect@Example.com", user="prospect", on_behalf_of=True))
    try:
        assert tracing.trace_user() == "prospect@example.com"
    finally:
        reset_identity(token)
    assert tracing.trace_user() == "dev@example.com"
    monkeypatch.setenv("DATABRICKS_APP_NAME", "book-desk-cauchy")  # inside Apps nobody is made up
    token = set_identity(NOBODY)
    try:
        assert tracing.trace_user() is None
    finally:
        reset_identity(token)


@pytest.fixture
def tagged(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, str, str | None]]:
    """What each agent entry point tags its trace with; tracing itself stays off."""
    seen: list[tuple[str, str, str | None]] = []

    def record(bank: str, agent: str, user: str | None) -> None:
        seen.append((bank, agent, user))

    for module in (runner_module, genie_module, narrator_module):
        monkeypatch.setattr(module, "tag_trace", record)
    monkeypatch.delenv("DATABRICKS_APP_NAME", raising=False)
    monkeypatch.setenv("DEVELOPER_EMAIL", "dev@example.com")
    return seen


def test_an_agent_run_tags_its_trace_with_the_bank_the_agent_and_the_user(
    tagged: list[tuple[str, str, str | None]], tmp_path: Path
) -> None:
    runner = AgentRunner({"cauchy": []}, cast(Any, None), cast(Any, None), tmp_path)
    result = runner.run("deposit_outflow", "cauchy")
    assert result.error  # no agent registered: the run ends at once, tagged all the same
    assert tagged == [("cauchy", "deposit_outflow", "dev@example.com")]


class _Curated:
    def ask(self, profile: str, question: str) -> str:
        return f"curated {profile}: {question}"


def test_ask_tags_its_trace_curated_answers_included(tagged: list[tuple[str, str, str | None]]) -> None:
    genie = ModelGenie(cast(Any, None), NoModel(), cast(Any, _Curated()))
    token = set_identity(Identity(email="prospect@example.com", user=None, on_behalf_of=True))
    try:
        assert cast(Any, genie.ask("cauchy", "How many customers?")) == "curated cauchy: How many customers?"
    finally:
        reset_identity(token)
    assert tagged == [("cauchy", ASK_AGENT, "prospect@example.com")]


def test_an_okr_paragraph_tags_its_trace_with_the_bank_and_no_user(tagged: list[tuple[str, str, str | None]]) -> None:
    assert Narrator(NoModel()).narrate_okr_domain("cauchy", "Deposits", "figures", "context") is None
    assert tagged == [("cauchy", OKR_NARRATOR, None)]
