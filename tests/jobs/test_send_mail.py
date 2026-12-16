"""The thin send_mail task: its parameters and the one call it makes, with the adapter replaced."""

import importlib.util
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from bookdesk.adapters.graph_mail import Delivery

pytestmark = pytest.mark.unit

TASK = Path(__file__).resolve().parents[2] / "src" / "jobs" / "send_mail.py"


def load_task() -> ModuleType:
    spec = importlib.util.spec_from_file_location("send_mail_task", TASK)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_parse_args_reads_the_job_parameters() -> None:
    task = load_task()
    args = task.parse_args(["--subject", "S", "--to", "a@cauchy.io,b@cauchy.io", "--body-path", "body.html"])
    assert (args.subject, args.to, args.body_path, args.attachment_path) == (
        "S",
        "a@cauchy.io,b@cauchy.io",
        "body.html",
        "",
    )
    with pytest.raises(SystemExit):
        task.parse_args(["--subject", "S"])


def test_main_calls_the_adapter_once_with_body_and_attachment(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    task = load_task()
    body = tmp_path / "body.html"
    body.write_text("<p>Hi</p>", encoding="utf-8")
    report = tmp_path / "report.html"
    report.write_bytes(b"<i/>")
    calls: list[tuple[Any, ...]] = []

    def fake_deliver(subject: str, html_body: str, to: list[str], attachments: Any) -> Delivery:
        calls.append((subject, html_body, to, attachments))
        return Delivery(sent=False, source="none", path=tmp_path / "mail.html")

    monkeypatch.setattr(task, "deliver", fake_deliver)
    argv = [
        "--subject",
        "S",
        "--to",
        "a@cauchy.io, b@cauchy.io",
        "--body-path",
        str(body),
        "--attachment-path",
        str(report),
    ]
    assert task.main(argv) == 0
    assert calls == [("S", "<p>Hi</p>", ["a@cauchy.io", "b@cauchy.io"], [("report.html", b"<i/>")])]
    assert (
        capsys.readouterr().out.strip()
        == f"send_mail: 2 recipient(s): not sent (token source none), written to {tmp_path / 'mail.html'}"
    )
