"""
The senior analyst and a domain analyst on the ResponsesAgent interface, and the model-from-code file
that `log_model` takes and `databricks.agents.deploy()` serves: logged, loaded and asked, unchanged.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import mlflow
import pytest
from mlflow.types.responses import ResponsesAgentRequest, ResponsesAgentResponse
from mlflow.types.responses_helpers import Message

import bookdesk.agents.senior.model_code as model_code
from bookdesk.agents.senior.responses import DomainResponsesAgent, SeniorAgent, last_user_text, request_bank
from bookdesk.dashboards.spec import parse_spec
from bookdesk.model import NoModel

from .fakes import ReplayModel, RuleService, analyst, book_rule, turn
from .test_analyst import flow_rule, proposal, tile

pytestmark = pytest.mark.unit

CLOCK = datetime(2026, 10, 20, 7, tzinfo=UTC)
MODEL_CODE = Path(model_code.__file__)


def text_of(response: ResponsesAgentResponse) -> str:
    item: Any = response.output[0]  # a text output item, built by create_text_output_item
    return str(item.content[0]["text"])


def ask(text: str, **custom: object) -> ResponsesAgentRequest:
    return ResponsesAgentRequest(input=[Message(role="user", content=text)], custom_inputs=custom or None)


def test_the_question_and_the_bank_come_from_the_request() -> None:
    assert last_user_text(ask("How is savings?")) == "How is savings?"
    assert request_bank(ask("x", profile="cauchy"), "x") == "cauchy"
    assert request_bank(ask("cauchy: how is savings?"), "cauchy: how is savings?") == "cauchy"


def test_the_senior_agent_answers_with_the_note_and_the_whole_result() -> None:
    model = ReplayModel([turn(("propose_dashboard", proposal("Savings flow", [tile("Savings kept leaving")])))])
    agent = SeniorAgent(analyst(RuleService(book_rule, flow_rule), model, CLOCK))
    response = agent.predict(ask("How is savings?", profile="cauchy", owner="ann@bank.example"))
    assert text_of(response) == "Read as the last two months of savings flow."
    out = response.custom_outputs or {}
    assert parse_spec(out["spec"]).title == "Savings flow" and out["cost"]["tool_calls"] == 1


def test_without_a_model_both_faces_answer_with_the_reason() -> None:
    for face in (SeniorAgent, DomainResponsesAgent):
        response = face(analyst(RuleService(), NoModel(), CLOCK)).predict(ask("How is savings?", profile="cauchy"))
        assert text_of(response).startswith("error: No model is configured")
    unknown = SeniorAgent(analyst(RuleService(), NoModel(), CLOCK)).predict(ask("How is savings?"))
    assert "must name the bank" in (unknown.custom_outputs or {})["error"]


@pytest.mark.filterwarnings("ignore:The filesystem tracking backend:FutureWarning")
def test_the_model_from_code_logs_loads_and_answers_without_a_code_change(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from mlflow.models.resources import DatabricksSQLWarehouse

    import bookdesk.tracing

    # the loaded agent wires itself from the environment: no warehouse, no tracking server, tracing off, and the
    # tracing module's once-only flag restored afterwards
    for var in ("DATABRICKS_WAREHOUSE_ID", "MLFLOW_TRACKING_URI", "MLFLOW_EXPERIMENT_NAME"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("BOOKDESK_TRACING", "off")
    monkeypatch.setattr(bookdesk.tracing, "_configured", False)

    before = mlflow.get_tracking_uri()
    monkeypatch.setenv("MLFLOW_ALLOW_FILE_STORE", "true")  # MLflow 3.17 refuses the file store without it (CAU-2190)
    mlflow.set_tracking_uri((tmp_path / "mlruns").as_uri())
    try:
        mlflow.set_experiment("verify-senior-analyst")
        with mlflow.start_run():
            info = mlflow.pyfunc.log_model(
                name="senior_analyst",
                python_model=str(MODEL_CODE),
                resources=[DatabricksSQLWarehouse(warehouse_id="0000000000000000")],
            )
        loaded = mlflow.pyfunc.load_model(info.model_uri)
        out = loaded.predict(
            {"input": [{"role": "user", "content": "How is savings?"}], "custom_inputs": {"profile": "cauchy"}}
        )
        # the tests run with MODEL_PROVIDER=none: the loaded agent built itself from the environment and says so
        assert out["output"][0]["content"][0]["text"].startswith("error: No model is configured")
        assert mlflow.models.get_model_info(info.model_uri).flavors["python_function"]
    finally:
        mlflow.set_tracking_uri(before)
