"""The OKR mail jobs (CAU-2155, included by CAU-2211): one per bank, run by hand only, as the managed mail
sender, serverless with the package's own pins, to victor@cauchy.io by default, one send per run, failure mail
to Victor."""

import re
import tomllib
from pathlib import Path
from typing import Any

import pytest
import yaml

from bookdesk.banks import okr_configs

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[2]
JOBS: dict[str, Any] = yaml.safe_load((ROOT / "resources" / "okr_report.job.yml").read_text("utf-8"))["resources"][
    "jobs"
]
CONFIGS = okr_configs()


def test_one_job_per_bank_with_a_configuration() -> None:
    assert sorted(JOBS) == sorted(f"okr_report_{bank}" for bank in CONFIGS)


@pytest.mark.parametrize("bank", ["cauchy"])
def test_run_by_hand_only_as_the_mail_principal_once_per_run_to_victor(bank: str) -> None:
    job = JOBS[f"okr_report_{bank}"]
    assert "schedule" not in job and "trigger" not in job and "continuous" not in job  # OA-071: by hand
    assert job["run_as"] == {"service_principal_name": "${var.mail_run_as_application_id}"}
    assert job["email_notifications"] == {"on_failure": ["victor@cauchy.io"]}
    assert job["max_concurrent_runs"] == 1
    assert {p["name"]: p["default"] for p in job["parameters"]} == {"as_of": "", "to": "victor@cauchy.io"}
    (task,) = job["tasks"]
    # a mail goes out at most once a run: no retry, and no serverless auto-optimization retry
    assert (task["max_retries"], task["retry_on_timeout"], task["disable_auto_optimization"]) == (0, False, True)


@pytest.mark.parametrize("bank", ["cauchy"])
def test_serverless_with_the_packages_runtime_pins_and_the_task_for_the_bank(bank: str) -> None:
    job = JOBS[f"okr_report_{bank}"]
    pins = tomllib.loads((ROOT / "pyproject.toml").read_text("utf-8"))["project"]["dependencies"]
    (env,) = job["environments"]
    assert env["spec"]["environment_version"] == "6" and env["spec"]["dependencies"] == pins
    assert "job_clusters" not in job and all(
        "new_cluster" not in t and "existing_cluster_id" not in t for t in job["tasks"]
    )
    (task,) = job["tasks"]
    assert task["environment_key"] == env["environment_key"]
    assert task["spark_python_task"]["python_file"] == "../src/jobs/okr_report.py"
    params = task["spark_python_task"]["parameters"]
    assert params[:4] == ["--bank", bank, "--warehouse-id", "${var.warehouse_id}"]
    assert "--token-source" not in params  # the job sends; only a verify run writes instead


def test_the_file_is_included_and_holds_no_secret() -> None:
    text = (ROOT / "resources" / "okr_report.job.yml").read_text("utf-8")
    bundle = yaml.safe_load((ROOT / "databricks.yml").read_text("utf-8"))
    assert "resources/okr_report.job.yml" in bundle["include"]
    # no secret in the definition: the key is read by the task, the mail token comes from the service credential
    definition = "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("#"))
    assert not re.search(r"secret", definition, flags=re.IGNORECASE)
