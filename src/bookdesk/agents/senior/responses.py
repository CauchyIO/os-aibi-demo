"""
The senior analyst and a domain analyst on the MLflow `ResponsesAgent` interface, so the same objects
run in the app, in a job and, when a story needs it, behind a serving endpoint (`databricks.agents.deploy()`
takes a model logged from `model_code.py`). The request's last user message is the question; the bank
is `custom_inputs.profile` (or a bank's key among the words), the owner `custom_inputs.owner`, a
dashboard being edited `custom_inputs.previous`, a domain analyst's domain `custom_inputs.domain`. The
reply is one text item (the note, or `error: ...`) and the full result in `custom_outputs`.
"""

from __future__ import annotations

import os
from typing import Any

from mlflow.pyfunc import ResponsesAgent  # type: ignore[attr-defined]
from mlflow.types.responses import ResponsesAgentRequest, ResponsesAgentResponse

from bookdesk.agents.senior.analyst import SeniorAnalyst, senior_from_banks
from bookdesk.agents.senior.loop import BuildError, compact
from bookdesk.dashboards.spec import parse_spec
from bookdesk.profiles import PROFILE_KEYS, is_profile_key


def last_user_text(request: ResponsesAgentRequest) -> str:
    """The text of the request's last message, whatever shape its content takes."""
    for item in reversed(request.input or []):
        content: Any = getattr(item, "content", None)
        if content is None and isinstance(item, dict):
            content = item.get("content")
        if isinstance(content, list):
            content = " ".join(
                str(getattr(c, "text", None) or (c.get("text") if isinstance(c, dict) else "") or "") for c in content
            )
        text = str(content or "").strip()
        if text:
            return text
    return ""


def request_bank(request: ResponsesAgentRequest, text: str) -> str:
    bank: object = (request.custom_inputs or {}).get("profile")
    if not bank:
        bank = next((w.strip(".,:;") for w in text.split() if is_profile_key(w.strip(".,:;"))), None)
    if not is_profile_key(bank):
        raise BuildError(f"The request must name the bank: {' or '.join(repr(k) for k in PROFILE_KEYS)}")
    return bank


def analyst_from_environment() -> SeniorAnalyst:
    """What the app and a job wire: the query seam and the model the environment names, tracing configured."""
    from bookdesk.app import create_query_service
    from bookdesk.banks import query_catalog
    from bookdesk.config import DATA_OUT_DIR
    from bookdesk.model import create_model_service
    from bookdesk.tracing import configure_tracing

    configure_tracing()
    service = create_query_service(query_catalog(), DATA_OUT_DIR, os.environ)
    return senior_from_banks(service, create_model_service())


class _Lazy(ResponsesAgent):
    """Builds its analyst on the first request, so logging the model needs no credentials and no data."""

    def __init__(self, analyst: SeniorAnalyst | None = None) -> None:
        self._analyst = analyst

    @property
    def analyst(self) -> SeniorAnalyst:
        if self._analyst is None:
            self._analyst = analyst_from_environment()
        return self._analyst

    def _error(self, err: Exception) -> ResponsesAgentResponse:
        return ResponsesAgentResponse(
            output=[self.create_text_output_item(text=f"error: {err}", id="msg_error")],  # type: ignore[list-item]
            custom_outputs={"error": str(err)},
        )


class SeniorAgent(_Lazy):
    def predict(self, request: ResponsesAgentRequest) -> ResponsesAgentResponse:  # type: ignore[override]
        try:
            question = last_user_text(request)
            bank = request_bank(request, question)
            inputs = request.custom_inputs or {}
            previous = parse_spec(inputs["previous"]) if inputs.get("previous") else None
            result = self.analyst.build(
                bank=bank, owner=str(inputs.get("owner") or "agent"), question=question, previous=previous
            )
        except (BuildError, ValueError) as err:
            return self._error(err)
        return ResponsesAgentResponse(
            output=[self.create_text_output_item(text=result.note, id="msg_1")],  # type: ignore[list-item]
            custom_outputs=result.model_dump(mode="json"),
        )


class DomainResponsesAgent(_Lazy):
    def predict(self, request: ResponsesAgentRequest) -> ResponsesAgentResponse:  # type: ignore[override]
        try:
            text = last_user_text(request)
            bank = request_bank(request, text)
            domain = str((request.custom_inputs or {}).get("domain") or "")
            answer = self.analyst.ask_domain(bank=bank, domain=domain, request=text)
        except (BuildError, ValueError) as err:
            return self._error(err)
        return ResponsesAgentResponse(
            output=[self.create_text_output_item(text=answer.note, id="msg_1")],  # type: ignore[list-item]
            custom_outputs={
                "domain": answer.domain,
                "note": answer.note,
                "tiles": [t.model_dump(mode="json") for t in answer.tiles],
                "rows": compact(answer.rows),
            },
        )
