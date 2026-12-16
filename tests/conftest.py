"""Every test, under tests/bookdesk and tests/jobs alike, runs without a model, without traces and without a
workspace: the environment is pinned before the package loads (moved here from tests/bookdesk/conftest.py by
CAU-2155, so a task test run on its own cannot reach the Anthropic API from a checkout with a `.env` key)."""

import os
from pathlib import Path

import bookdesk.config  # noqa: F401  # loads .env first, so the pops below are the last word

os.environ["MODEL_PROVIDER"] = "none"
os.environ["BOOKDESK_TRACING"] = "off"
os.environ.pop("BANK_PROFILE", None)
# no test may reach a workspace: the SDK finds no profile file and no host or token
os.environ["DATABRICKS_CONFIG_FILE"] = str(Path(__file__).parent / "no-such-databrickscfg")
for _var in (
    "DATABRICKS_HOST",
    "DATABRICKS_TOKEN",
    "DATABRICKS_CLIENT_ID",
    "DATABRICKS_CLIENT_SECRET",
    "DATABRICKS_CONFIG_PROFILE",
    # the state seam (CAU-2161): tests open their own DuckDB (or the Postgres BOOKDESK_TEST_POSTGRES names), never
    # the developer's; and the owner of what a test saves is the test's to say, not .env's
    "DATABRICKS_APP_NAME",
    "STATE_BACKEND",
    "PGHOST",
    "PGPASSWORD",
    "LAKEBASE_ENDPOINT",
    "APP_STATE_DB",
    "DEVELOPER_EMAIL",
    # the dashboard team's replay mode (CAU-2184) is the developer's choice, never a test's by accident
    "DASHBOARD_TEAM_REPLAY",
    # the Ask replay (CAU-2215) likewise
    "ASK_REPLAY",
    # the dashboard job's grant (CAU-2164) and the mail's token source are a deployment's, never a test's
    "STATE_JOB_PRINCIPAL",
    "MAIL_TOKEN_SOURCE",
    # the Genie One comparison (CAU-2218) is the bank folder's to switch in a test, never the developer's shell
    "GENIE_ONE_COMPARE",
    "GENIE_ONE_PREAMBLE",
    "GENIE_ONE_DEADLINE_S",
):
    os.environ.pop(_var, None)
