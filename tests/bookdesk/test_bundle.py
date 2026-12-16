"""
The bundle and workflow rules `databricks bundle validate` does not check (docs/stories/CAU-2159.md,
CAU-2158, CAU-2183, CAU-2186, CAU-2190, CAU-2211): one app per bank, each on its own app folder src/apps/<bank>/
with the same scopes and command, no secret value and no variable inside the app config, the two folders
and the mail jobs' sources synced and nothing that must never reach the workspace, one AI/BI dashboard
and one Genie space per bank over its own catalog (each app holding its own space as a resource, with the
`ai-gateway` scope for Genie One, CAU-2218), one MLflow experiment per bank that only its app
writes to, its traces in a `traces` schema of the bank's catalog, the workflows pinned by commit SHA with
no stored secret, the runtime pins exact, and the mail jobs' run-as principal one variable with its value
in the target.
"""

from __future__ import annotations

import re
import tomllib
from pathlib import Path
from typing import Any

import pytest
import yaml

from bookdesk.banks import banks

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[2]
BUNDLE = ROOT / "databricks.yml"
APPS = ROOT / "resources" / "apps.yml"
LAKEBASE = ROOT / "resources" / "lakebase.yml"
AIBI = ROOT / "resources" / "aibi.yml"
EXPERIMENTS = ROOT / "resources" / "experiments.yml"
FRAUD_OVERLAY = ROOT / "resources" / "fraud_overlay.yml"
WORKFLOWS = sorted((ROOT / ".github" / "workflows").glob("*.yml"))
CLI_VERSION = "1.21.0"  # the version that last wrote acc's deployment state (CAU-2186)
PINNED_ACTION = re.compile(r"uses: ([\w.-]+/[\w.-]+)@([0-9a-f]{40}) # v\S+")
SETUP_CLI = re.compile(r"databricks/setup-cli@[0-9a-f]{40} # v(\S+)\n\s+with:\n\s+version: (\S+)")
NEVER_SYNCED = ("node_modules", "data/out", ".env", ".claude", "src/ui")
MAIL_SENDER = "f6f69c79-3235-4360-a7dc-1401c1e1b4be"  # aibi-demo-mail-sender-acc (CAU-2211)
TRACE_TABLES = ("annotations", "logs", "metrics", "spans")  # the `<prefix>_otel_*` tables MLflow creates


def load(path: Path) -> dict[Any, Any]:
    data: dict[Any, Any] = yaml.safe_load(path.read_text(encoding="utf-8"))  # a workflow's `on:` key reads as True
    return data


def apps() -> dict[str, dict[str, Any]]:
    resources: dict[str, dict[str, Any]] = load(APPS)["resources"]["apps"]
    return resources


def env_of(app: dict[str, Any]) -> dict[str, dict[str, str]]:
    return {item["name"]: item for item in app["config"]["env"]}


def test_one_target_acc_in_production_under_the_deployers_home_and_no_dev_target() -> None:
    bundle = load(BUNDLE)
    assert bundle["bundle"]["name"] == "aibi-demo-app"
    assert bundle["bundle"]["engine"] == "direct"  # Genie spaces exist only on the direct engine (CAU-2183)
    assert bundle["include"] == [
        "resources/apps.yml",
        "resources/lakebase.yml",
        "resources/aibi.yml",
        "resources/experiments.yml",
        "resources/mail_smoke.job.yml",
        "resources/okr_report.job.yml",
        "resources/dashboard_refresh.job.yml",
        "resources/apps_stop.job.yml",
        "resources/fraud_overlay.yml",
    ]
    assert list(bundle["targets"]) == ["acc"]  # dev is the laptop, never a Databricks target
    acc = bundle["targets"]["acc"]
    assert acc["mode"] == "production"
    assert acc["workspace"]["host"] == "https://adb-971256932836835.15.azuredatabricks.net"
    # one state whoever deploys, under the deploy principal's home, and its jobs run as the principal (CAU-2179)
    assert (
        acc["workspace"]["root_path"]
        == "/Workspace/Users/${var.deploy_application_id}/.bundle/${bundle.name}/${bundle.target}"
    )
    assert "current_user" not in str(acc)
    assert acc["run_as"] == {"service_principal_name": "${var.deploy_application_id}"}
    assert bundle["variables"]["deploy_application_id"]["lookup"] == {
        "service_principal": "sp-deploy-aibi-demo-app-acc"
    }
    assert {p["group_name"] for p in acc["permissions"]} == {"CauchyAdmin", "admins"}
    assert all(p["level"] == "CAN_MANAGE" for p in acc["permissions"])
    assert "profile" not in str(bundle["targets"])  # the profile is the command line's (CLAUDE.md)


def test_the_app_folders_what_the_build_writes_into_them_and_the_jobs_sources_are_synced() -> None:
    sync = load(BUNDLE)["sync"]
    assert sync == {
        # the mail jobs run from the synced checkout: their tasks, the engine and the shared queries (CAU-2211)
        "paths": ["src/apps/cauchy", "src/bookdesk", "src/jobs", "config/queries"],
        "include": ["src/apps/*/dist/**", "src/apps/*/wheels/**", "src/apps/*/requirements.txt"],
        "exclude": ["src/apps/*/ui/**", "src/apps/*/aibi/**"],
    }
    for path in sync["paths"]:
        assert not any(path == never or path.startswith(f"{never}/") for never in NEVER_SYNCED), path
    ignored = (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
    # what the build writes stays out of git, hence named under include
    assert {"dist/", "src/apps/*/wheels/", "src/apps/*/requirements.txt"} <= set(ignored)


def test_two_apps_one_per_bank_each_on_its_own_app_folder() -> None:
    resources = apps()
    assert list(resources) == ["book_desk_cauchy"]
    for key, bank in ((f"book_desk_{b}", b) for b in ("cauchy",)):
        app = resources[key]
        assert app["name"] == f"book-desk-{bank}" and len(app["name"]) <= 26
        assert app["source_code_path"] == f"../src/apps/{bank}"
        manifest = load(ROOT / "src" / "apps" / bank / "app.yaml")  # the folder's own, for a deploy from the UI
        assert manifest["command"] == app["config"]["command"]
        assert {e["name"]: e["value"] for e in manifest["env"]} == {"BANK_PROFILE": bank, "AGENT_SCHEDULER": "off"}
        assert app["lifecycle"] == {"started": bank == "cauchy"}  # stopped by default: apps bill while started
        assert app["config"]["command"] == (
            ["uv", "run", "--no-project", "--active", "-m", "bookdesk"]
            if bank == "cauchy"
            else ["python", "-m", "bookdesk"]
        )
        env = env_of(app)
        assert env["BANK_PROFILE"]["value"] == bank
        assert env["AGENT_SCHEDULER"]["value"] == "off"
        # Claude through Unity Gateway as the app's service principal, no key (CAU-2386)
        assert env["MODEL_PROVIDER"] == {"name": "MODEL_PROVIDER", "value": "databricks"}
        assert not [name for name in env if name.startswith("ANTHROPIC_")]
        assert env["DATABRICKS_WAREHOUSE_ID"] == {"name": "DATABRICKS_WAREHOUSE_ID", "value_from": "sql-warehouse"}
        assert env["LAKEBASE_ENDPOINT"] == {"name": "LAKEBASE_ENDPOINT", "value_from": "postgres"}  # CAU-2161
        # `ai-gateway`: Genie One through Unity Gateway's MCP server, as the user (CAU-2218; Victor's go)
        assert app["user_api_scopes"] == ["sql", "genie", "postgres", "ai-gateway"]
        by_name = {r["name"]: r for r in app["resources"]}
        assert by_name["sql-warehouse"]["sql_warehouse"] == {"id": "${var.warehouse_id}", "permission": "CAN_USE"}
        # the bank's own Genie space (resources/aibi.yml), CAN_RUN, its id injected by the platform (CAU-2218)
        assert by_name["genie-space"]["genie_space"] == {
            "name": f"${{resources.genie_spaces.genie_{bank}.title}}",
            "space_id": f"${{resources.genie_spaces.genie_{bank}.id}}",
            "permission": "CAN_RUN",
        }
        assert env["GENIE_SPACE_ID"] == {"name": "GENIE_SPACE_ID", "value_from": "genie-space"}
        # the Genie One comparison, on for the app in the bundle; the bank folder's default stays off (CAU-2219)
        assert env["GENIE_ONE_COMPARE"] == {"name": "GENIE_ONE_COMPARE", "value": "on"}
        assert banks()[bank].genie_one.compare is False
        assert not any(r.get("genie_space") for name, r in by_name.items() if name != "genie-space")  # one space
        postgres = by_name["postgres"]["postgres"]
        assert postgres["permission"] == "CAN_CONNECT_AND_CREATE"
        assert postgres["branch"] == "${resources.postgres_projects.book_desk.id}/branches/production"
        assert postgres["database"] == f"${{resources.postgres_databases.db_{bank}.id}}"
        # the agents' traces (CAU-2186): the bank's own experiment, its id injected by the platform
        assert by_name["experiment"]["experiment"] == {
            "experiment_id": f"${{resources.experiments.agents_{bank}.id}}",
            "permission": "CAN_EDIT",
        }
        assert env["MLFLOW_TRACKING_URI"] == {"name": "MLFLOW_TRACKING_URI", "value": "databricks"}
        assert env["MLFLOW_EXPERIMENT_ID"] == {"name": "MLFLOW_EXPERIMENT_ID", "value_from": "experiment"}
        # the spans are Unity Catalog tables (CAU-2190): the app writes the four, MODIFY (which grants SELECT,
        # USE SCHEMA and USE CATALOG too), and MLflow reads them through the app's warehouse
        assert env["MLFLOW_TRACING_SQL_WAREHOUSE_ID"] == {
            "name": "MLFLOW_TRACING_SQL_WAREHOUSE_ID",
            "value_from": "sql-warehouse",
        }
        tables = {name: r["uc_securable"] for name, r in by_name.items() if "uc_securable" in r}
        assert tables == {
            f"trace-{kind}": {
                "securable_full_name": f"book_desk_{bank}.traces.agents_otel_{kind}",
                "securable_type": "TABLE",
                "permission": "MODIFY",
            }
            for kind in TRACE_TABLES
        }
    paths = [app["source_code_path"] for app in resources.values()]
    assert len(set(paths)) == len(paths)  # CLI 1.20.0: one source_code_path per app


def test_no_variable_and_no_secret_value_inside_the_app_config() -> None:
    for app in apps().values():
        for item in app["config"]["env"]:
            if item["name"] == "STATE_JOB_PRINCIPAL":
                # the one variable: the bundle resolves it before the deploy (`bundle validate -o json`, CAU-2164)
                assert item["value"] == "${var.mail_run_as_application_id}"
                continue
            assert "${" not in str(item.get("value", "")), item  # every other value stays literal
            assert "secret" not in item["name"].lower(), item  # no secret by name either since CAU-2386
            assert not re.search(r"sk-ant|dapi[0-9a-f]{8}|eyJ[A-Za-z0-9_-]{20}", str(item.get("value", "")))
        assert not any("secret" in r for r in app["resources"])  # no scope-backed secret resource


@pytest.mark.parametrize("name", ["okr_report.job.yml", "dashboard_refresh.job.yml"])
def test_the_model_using_jobs_read_no_anthropic_key_and_keep_the_sdks_pinned(name: str) -> None:
    """The OKR mail and the dashboard refresh call Claude through Unity Gateway as their run-as identity
    (`bookdesk/job_env.py`, CAU-2386): nothing in their definition names a key, a secret or an `ANTHROPIC_`
    variable, and the two SDKs that call the gateway stay pinned."""
    path = ROOT / "resources" / name
    text = path.read_text(encoding="utf-8")
    body = "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("#"))
    assert not re.search(r"anthropic_api_key|ANTHROPIC_|secret", body, re.IGNORECASE), name
    jobs = load(path)["resources"]["jobs"]
    assert jobs
    for job in jobs.values():
        assert job["run_as"] == {"service_principal_name": "${var.mail_run_as_application_id}"}
        for environment in job["environments"]:
            pins = set(environment["spec"]["dependencies"])
            assert {"anthropic==1.15.0", "databricks-sdk==0.122.0"} <= pins
        for task in job["tasks"]:
            assert not task.get("environment_variables") and not task.get("spark_env_vars")
            assert not [p for p in task["spark_python_task"]["parameters"] if "secret" in p.lower()]


def test_lakebase_one_project_one_database_per_bank_and_the_app_principals_on_it() -> None:
    resources = load(LAKEBASE)["resources"]
    project = resources["postgres_projects"]["book_desk"]
    assert project["project_id"] == "book-desk" and project["pg_version"] == 17
    assert project["default_endpoint_settings"] == {
        "autoscaling_limit_min_cu": 0.5,
        "autoscaling_limit_max_cu": 2,
        "suspend_timeout_duration": "300s",  # scale to zero when idle
    }
    assert "no_suspension" not in project["default_endpoint_settings"]
    assert {p["service_principal_name"] for p in project["permissions"]} == {
        "${resources.apps.book_desk_cauchy.service_principal_client_id}",
        "${var.mail_run_as_application_id}",  # the dashboard refresh job connects too (CAU-2164)
    }
    # Lakebase projects grant CAN_USE or CAN_MANAGE only; the database access is the app resource's
    assert all(p["level"] == "CAN_USE" for p in project["permissions"])
    databases = resources["postgres_databases"]
    assert {db["postgres_database"] for db in databases.values()} == {
        "book_desk_cauchy",
    }
    assert all(d["role"] == "${resources.postgres_roles.app_owner.id}" for d in databases.values())
    # the job's role, which an app cannot create (no CREATEROLE) and each app grants its tables (CAU-2164)
    assert resources["postgres_roles"]["mail_sender"] == {
        "parent": "${resources.postgres_projects.book_desk.id}/branches/production",
        "role_id": "mail-sender",
        "postgres_role": "${var.mail_run_as_application_id}",
        "identity_type": "SERVICE_PRINCIPAL",
        "auth_method": "LAKEBASE_OAUTH_V1",
    }
    for app in apps().values():
        assert env_of(app)["STATE_JOB_PRINCIPAL"]["value"] == "${var.mail_run_as_application_id}"
    catalogs = resources["postgres_catalogs"]
    assert {c["catalog_id"] for c in catalogs.values()} == {
        "book_desk_cauchy_state",
    }


def test_one_dashboard_and_one_genie_space_per_bank_over_its_own_catalog() -> None:
    resources = load(AIBI)["resources"]
    assert set(resources) == {"dashboards", "genie_spaces"}
    assert list(resources["dashboards"]) == ["dashboard_cauchy"]
    assert list(resources["genie_spaces"]) == ["genie_cauchy"]
    for bank in ("cauchy",):
        board = resources["dashboards"][f"dashboard_{bank}"]
        assert board["file_path"] == f"../src/apps/{bank}/aibi/dashboard.lvdash.json"
        assert (ROOT / "resources" / board["file_path"]).resolve().is_file()
        assert board["warehouse_id"] == "${var.warehouse_id}"
        assert (board["dataset_catalog"], board["dataset_schema"]) == (f"book_desk_{bank}", bank)
        assert board["embed_credentials"] is False  # every query as its viewer, as the app's on-behalf-of
        space = resources["genie_spaces"][f"genie_{bank}"]
        assert space["file_path"] == f"../src/apps/{bank}/aibi/genie.geniespace.json"
        assert (ROOT / "resources" / space["file_path"]).resolve().is_file()
        assert space["warehouse_id"] == "${var.warehouse_id}"
        assert space["title"] and space["description"]
        for resource in (board, space):
            assert "permissions" not in resource  # the target's, as for the apps
            assert "schedule" not in resource and "subscriptions" not in str(resource)  # the issue's non-goals


def test_one_experiment_per_bank_under_the_bundle_root_written_only_by_its_own_app() -> None:
    experiments = load(EXPERIMENTS)["resources"]["experiments"]
    assert list(experiments) == ["agents_cauchy"]
    for bank in ("cauchy",):
        experiment = experiments[f"agents_{bank}"]
        # under the deployer's root path, not /Workspace/Shared, whose `users` CAN_MANAGE every object inherits;
        # a new name, as CAU-2186's `-agents` experiments cannot be bound to a location after their creation
        assert experiment["name"] == f"${{workspace.root_path}}/book-desk-{bank}-traces"
        # bound at creation to the bank's `traces` schema, named by reference so the schema is created first
        assert experiment["trace_location"] == {
            "uc_trace_location": {
                "catalog": f"${{resources.schemas.traces_{bank}.catalog_name}}",
                "schema": f"${{resources.schemas.traces_{bank}.name}}",
                "table_prefix": "agents",
            }
        }
        # the bank's app principal writes (CAN_EDIT); the viewers are the target's groups, as for the apps
        assert experiment["permissions"] == [
            {
                "level": "CAN_EDIT",
                "service_principal_name": f"${{resources.apps.book_desk_{bank}.service_principal_client_id}}",
            }
        ]


def test_each_banks_traces_in_a_schema_of_its_own_catalog_read_by_the_apps_groups() -> None:
    schemas = load(EXPERIMENTS)["resources"]["schemas"]
    assert list(schemas) == ["traces_cauchy"]
    for bank in ("cauchy",):
        schema = schemas[f"traces_{bank}"]
        # not the data schema: the Ask model reads every table there, and so does every reader of the data
        assert (schema["catalog_name"], schema["name"]) == (f"book_desk_{bank}", "traces")
        # the direct engine revokes any principal not listed, so the app principal's USE SCHEMA (its table
        # resources grant it) is listed beside the viewers'; nobody writes but through the table grants
        assert schema["grants"] == [
            {"principal": "CauchyAdmin", "privileges": ["USE_SCHEMA", "SELECT"]},
            {
                "principal": f"${{resources.apps.book_desk_{bank}.service_principal_client_id}}",
                "privileges": ["USE_SCHEMA"],
            },
        ]
    # the viewers are the account group among those that manage the apps (databricks.yml); the workspace-local
    # `admins` group holds CAN_MANAGE on the workspace objects but cannot hold a Unity Catalog grant
    assert all(g["principal"] != "admins" for s in schemas.values() for g in s["grants"])
    groups = [p["group_name"] for p in load(BUNDLE)["targets"]["acc"]["permissions"]]
    assert groups == ["CauchyAdmin", "admins"]


def test_an_app_folder_holds_no_node_or_python_project_of_its_own() -> None:
    # no package.json, so the platform runs no Node step; no pyproject.toml, so it installs the
    # requirements.txt the build writes (the engine's wheel and the locked pins), and nothing else
    for folder in sorted((ROOT / "src" / "apps").iterdir()):
        if (folder / "app.yaml").is_file():
            assert not (folder / "package.json").exists() and not (folder / "pyproject.toml").exists(), folder
    assert not (ROOT / "scripts" / "stage_apps.py").exists()  # replaced by scripts/build_apps.py (CAU-2158)


@pytest.mark.parametrize("path", WORKFLOWS, ids=lambda p: p.name)
def test_workflows_pin_actions_by_commit_sha_and_hold_no_secret(path: Path) -> None:
    text = path.read_text(encoding="utf-8")
    uses = [line.strip() for line in text.splitlines() if line.strip().startswith("- uses:")]
    assert uses and all(PINNED_ACTION.search(line) for line in uses), uses
    assert "secrets." not in text  # the identity is OIDC; host and client id are repository variables
    assert "${{ vars.DATABRICKS_CLIENT_ID }}" in text and "${{ vars.DATABRICKS_HOST }}" in text
    assert "DATABRICKS_AUTH_TYPE: github-oidc" in text
    assert "id-token: write" in text
    assert "environment: acc" in text
    for match in SETUP_CLI.finditer(text):
        assert match.group(1) == CLI_VERSION and match.group(2) == CLI_VERSION


def test_deploy_builds_the_app_folders_before_validate_deploy_run_and_the_running_poll() -> None:
    text = (ROOT / ".github" / "workflows" / "deploy.yml").read_text(encoding="utf-8")
    order = [
        "npm ci",
        "uv run scripts/build_apps.py",
        "databricks current-user me",
        "databricks bundle validate -t acc",
        "databricks bundle deploy -t acc",
        "databricks bundle run book_desk_cauchy -t acc",
        'if [ "$state" = "RUNNING" ]',
    ]
    positions = [text.index(step) for step in order]
    assert positions == sorted(positions)
    workflow = load(ROOT / ".github" / "workflows" / "deploy.yml")
    triggers = workflow[True]  # PyYAML reads the `on:` key as the boolean True
    assert triggers["push"]["branches"] == ["main"] and "workflow_dispatch" in triggers
    assert "databricks.yml" in triggers["push"]["paths"] and "resources/**" in triggers["push"]["paths"]
    assert "bundle deploy" not in (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")


def test_runtime_dependencies_are_pinned_exactly_for_the_wheel_and_the_exported_requirements() -> None:
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    for dep in project["project"]["dependencies"]:
        assert re.fullmatch(r"[A-Za-z0-9_.-]+==\d[\w.]*", dep), dep
    assert not (ROOT / "requirements.txt").exists()  # the lock is the one source; the build exports it per app
    assert (ROOT / ".python-version").read_text(encoding="utf-8").strip() == "3.11"


def test_the_fraud_overlay_is_a_schema_of_nns_catalog_written_by_its_builder_read_by_ontobricks() -> None:
    """The fraud-ring demo's overlay (CAU-2332) sits beside Cauchy Bank's book, not in it, with every grant it needs."""
    schemas = load(FRAUD_OVERLAY)["resources"]["schemas"]
    assert list(schemas) == ["fraud_overlay_cauchy"]
    schema = schemas["fraud_overlay_cauchy"]
    # not the data schema `cauchy`: the Book Desk's dashboards, Genie space and Ask read every table there
    assert (schema["catalog_name"], schema["name"]) == ("book_desk_cauchy", "fraud_overlay")
    # the direct engine revokes any principal not listed, so the builder's write and the app's read are listed
    assert schema["grants"] == [
        {"principal": "CauchyAdmin", "privileges": ["USE_SCHEMA", "SELECT"]},
        {"principal": "pablo@cauchy.io", "privileges": ["USE_SCHEMA", "CREATE_TABLE", "SELECT", "MODIFY"]},
        {"principal": "${var.ontobricks_playground_application_id}", "privileges": ["USE_SCHEMA", "SELECT"]},
    ]
    # the OntoBricks app's principal is looked up by name, so no id is copied by hand
    variable = load(BUNDLE)["variables"]["ontobricks_playground_application_id"]
    assert variable["lookup"] == {"service_principal": "app-1jwcmn ontobricks-playground"}


def test_the_mail_principal_is_one_variable_with_its_value_in_the_acc_target() -> None:
    bundle = load(BUNDLE)
    variable = bundle["variables"]["mail_run_as_application_id"]
    assert "default" not in variable  # never a value outside a target, never a human identity
    assert bundle["targets"]["acc"]["variables"] == {"mail_run_as_application_id": MAIL_SENDER}
    texts = [path.read_text(encoding="utf-8") for path in [BUNDLE, *sorted((ROOT / "resources").glob("*.yml"))]]
    assert sum(text.count(MAIL_SENDER) for text in texts) == 1  # the id is written once
    for path in sorted((ROOT / "resources").glob("*.job.yml")):
        assert "variables" not in load(path), path  # declared once, in databricks.yml
        for job in load(path)["resources"]["jobs"].values():
            assert "permissions" not in job  # the target's groups, as for every resource
            if path.name == "apps_stop.job.yml":
                # the app stop runs as the deployer, the target's run_as: the mail sender may not stop another
                # user's app (CAU-2254)
                assert "run_as" not in job
                continue
            assert job["run_as"] == {"service_principal_name": "${var.mail_run_as_application_id}"}
