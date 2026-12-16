"""The dashboard refresh job (CAU-2164): one job, hourly and paused (CAU-2238, to avoid cost),
serverless on environment 6 with the package's own pins, run as the managed mail sender, one task per
bank with the bank's Lakebase database and no retry of any kind, failure mail to Victor, and no secret
in the definition."""

import re
import tomllib
from pathlib import Path
from typing import Any

import pytest
import yaml

from bookdesk.banks import okr_configs

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[2]
FILE = ROOT / "resources" / "dashboard_refresh.job.yml"
JOBS: dict[str, Any] = yaml.safe_load(FILE.read_text("utf-8"))["resources"]["jobs"]


def test_one_hourly_job_paused_as_the_mail_sender_once_at_a_time() -> None:
    (job,) = JOBS.values()
    assert job["schedule"] == {
        "quartz_cron_expression": "0 0 * * * ?",  # every hour on the hour
        "timezone_id": "Europe/Amsterdam",
        "pause_status": "PAUSED",  # a deploy leaves it paused (CAU-2238); "Run now" still works
    }
    assert job["run_as"] == {"service_principal_name": "${var.mail_run_as_application_id}"}
    assert job["email_notifications"] == {"on_failure": ["victor@cauchy.io"]}
    assert job["max_concurrent_runs"] == 1 and job["timeout_seconds"] < 3600  # done before the next hour


def test_serverless_with_the_packages_runtime_pins() -> None:
    (job,) = JOBS.values()
    pins = tomllib.loads((ROOT / "pyproject.toml").read_text("utf-8"))["project"]["dependencies"]
    (env,) = job["environments"]
    assert env["spec"] == {"environment_version": "6", "dependencies": pins}
    assert "job_clusters" not in job
    assert all("new_cluster" not in t and "existing_cluster_id" not in t for t in job["tasks"])


def test_one_task_per_bank_without_retry_on_its_own_database() -> None:
    (job,) = JOBS.values()
    banks = sorted(okr_configs())
    assert [t["task_key"] for t in job["tasks"]] == [f"refresh_{b}" for b in banks]
    for task, bank in zip(job["tasks"], banks, strict=True):
        # a mail goes out at most once a slot: no task retry, and no serverless auto-optimization retry
        assert (task["max_retries"], task["retry_on_timeout"], task["disable_auto_optimization"]) == (0, False, True)
        assert "depends_on" not in task  # one bank's failure does not hold the other's
        assert task["spark_python_task"]["python_file"] == "../src/jobs/dashboard_refresh.py"
        assert task["spark_python_task"]["parameters"] == [
            "--bank",
            bank,
            "--due-now",
            "--warehouse-id",
            "${var.warehouse_id}",
            "--lakebase-endpoint",
            "${resources.postgres_projects.book_desk.id}/branches/production/endpoints/primary",
            "--database",
            f"${{resources.postgres_databases.db_{bank}.postgres_database}}",
        ]


def test_the_file_is_included_and_holds_no_secret() -> None:
    bundle = yaml.safe_load((ROOT / "databricks.yml").read_text("utf-8"))
    assert "resources/dashboard_refresh.job.yml" in bundle["include"]
    definition = "\n".join(line for line in FILE.read_text("utf-8").splitlines() if not line.lstrip().startswith("#"))
    assert not re.search(r"secret|token|password", definition, flags=re.IGNORECASE)
