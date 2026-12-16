import pytest
from mlflow.types.responses import ResponsesAgentRequest
from mlflow.types.responses_helpers import Message

from bookdesk.agents.responses_agent import parse_instruction

pytestmark = pytest.mark.unit


def test_reads_the_bank_and_month_from_custom_inputs_json_or_words() -> None:
    assert parse_instruction(
        ResponsesAgentRequest(input=[], custom_inputs={"profile": "cauchy", "as_of": "2026-04"})
    ) == ("cauchy", "2026-04")
    assert parse_instruction(
        ResponsesAgentRequest(input=[Message(role="user", content='{"profile": "cauchy", "as_of": "2026-01"}')])
    ) == (
        "cauchy",
        "2026-01",
    )
    assert parse_instruction(
        ResponsesAgentRequest(input=[Message(role="user", content="run cauchy as of 2026-06")])
    ) == (
        "cauchy",
        "2026-06",
    )
    assert parse_instruction(ResponsesAgentRequest(input=[Message(role="user", content="cauchy")])) == ("cauchy", None)
    with pytest.raises(ValueError):
        parse_instruction(ResponsesAgentRequest(input=[Message(role="user", content="hello")]))
