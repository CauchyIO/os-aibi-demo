"""The mail smoke job (CAU-2154, included by CAU-2211): paused, run by hand as the managed mail sender, to
victor@cauchy.io with the synced synthetic body by default, one send per run, serverless, no secret."""

import re
from pathlib import Path
from typing import Any

import pytest
import yaml

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[2]
FILE = ROOT / "resources" / "mail_smoke.job.yml"
JOB: dict[str, Any] = yaml.safe_load(FILE.read_text("utf-8"))["resources"]["jobs"]["mail_smoke"]


def test_paused_by_hand_only_as_the_mail_principal_once_per_run() -> None:
    assert JOB["schedule"]["pause_status"] == "PAUSED"  # a deploy never makes it run on its own
    assert JOB["run_as"] == {"service_principal_name": "${var.mail_run_as_application_id}"}
    assert JOB["max_concurrent_runs"] == 1 and JOB["timeout_seconds"] == 900
    (task,) = JOB["tasks"]
    assert (task["max_retries"], task["retry_on_timeout"], task["disable_auto_optimization"]) == (0, False, True)
    assert "job_clusters" not in JOB and "new_cluster" not in task and "existing_cluster_id" not in task
    (env,) = JOB["environments"]
    assert task["environment_key"] == env["environment_key"] and env["spec"]["environment_version"] == "6"
    assert task["spark_python_task"]["python_file"] == "../src/jobs/send_mail.py"


def test_to_victor_with_the_synced_synthetic_body_by_default() -> None:
    defaults = {p["name"]: p["default"] for p in JOB["parameters"]}
    assert defaults["to"] == "victor@cauchy.io"
    assert defaults["body_path"] == "${workspace.file_path}/src/jobs/mail_smoke.html"
    body = ROOT / "src" / "jobs" / "mail_smoke.html"
    assert body.is_file()  # src/jobs is synced (databricks.yml), so the default resolves in the workspace
    assert "src/jobs" in yaml.safe_load((ROOT / "databricks.yml").read_text("utf-8"))["sync"]["paths"]
    assert "Synthetic" in body.read_text("utf-8")


def test_the_file_is_included_and_holds_no_secret() -> None:
    bundle = yaml.safe_load((ROOT / "databricks.yml").read_text("utf-8"))
    assert "resources/mail_smoke.job.yml" in bundle["include"]
    definition = "\n".join(line for line in FILE.read_text("utf-8").splitlines() if not line.lstrip().startswith("#"))
    assert not re.search(r"secret", definition, flags=re.IGNORECASE)
