"""
Each agent's face on the MLflow `ResponsesAgent` interface, so the same object runs in the app
(the agents routes), in a job (`bookdesk.agents.cli`) and, if ever needed, behind a serving
endpoint. MLflow traces `predict` itself. The request names the bank and the month; the response
carries one text item per finding (its JSON) and the full `AgentRunResult` in `custom_outputs`.
"""

from __future__ import annotations

import json
from typing import Any

from mlflow.pyfunc import ResponsesAgent  # type: ignore[attr-defined]
from mlflow.types.responses import ResponsesAgentRequest, ResponsesAgentResponse

from bookdesk.agents.runner import AgentRunner
from bookdesk.api_types import AgentRunResult
from bookdesk.profiles import PROFILE_KEYS, ProfileKey, is_profile_key


def parse_instruction(request: ResponsesAgentRequest) -> tuple[ProfileKey, str | None]:
    """The bank and the month from the request: `custom_inputs`, a JSON object, or `<bank> 2026-01`."""
    profile: object = (request.custom_inputs or {}).get("profile")
    as_of: object = (request.custom_inputs or {}).get("as_of")
    if not profile:
        for item in reversed(request.input or []):
            content: Any = getattr(item, "content", None)
            if isinstance(content, list):
                content = " ".join(
                    str(getattr(c, "text", None) or (c.get("text") if isinstance(c, dict) else "")) for c in content
                )
            text = str(content or "").strip()
            if not text:
                continue
            if text.startswith("{"):
                try:
                    data = json.loads(text)
                    profile = data.get("profile")
                    as_of = data.get("as_of") or data.get("asOf")
                except ValueError:
                    pass
            else:
                words = text.split()
                profile = next((w for w in words if is_profile_key(w)), None)
                as_of = next((w for w in words if len(w) == 7 and w[4] == "-" and w[:4].isdigit()), None)
            break
    if not is_profile_key(profile):
        raise ValueError(f"The request must name the bank: {' or '.join(repr(k) for k in PROFILE_KEYS)}")
    return profile, str(as_of) if as_of else None


class BookDeskAgent(ResponsesAgent):
    def __init__(self, runner: AgentRunner, agent_key: str) -> None:
        self.runner = runner
        self.agent_key = agent_key

    def run(self, profile: ProfileKey, as_of: str | None = None) -> AgentRunResult:
        return self.runner.run(self.agent_key, profile, as_of)

    def predict(self, request: ResponsesAgentRequest) -> ResponsesAgentResponse:  # type: ignore[override]
        profile, as_of = parse_instruction(request)
        result = self.run(profile, as_of)
        output = [
            self.create_text_output_item(text=f.model_dump_json(by_alias=True), id=f"msg_{i + 1}")
            for i, f in enumerate(result.findings)
        ]
        if result.error:
            output.append(self.create_text_output_item(text=f"error: {result.error}", id="msg_error"))
        return ResponsesAgentResponse(output=output, custom_outputs=result.model_dump(by_alias=True))  # type: ignore[arg-type]
