"""
MLflow tracing: on everywhere, tolerant of having nowhere to write. Locally the traces go to a
file store under `data/out/mlruns` (ignored by git); on Databricks to the tracking server named by
`MLFLOW_TRACKING_URI` and the experiment named by `MLFLOW_EXPERIMENT_ID` (what the app's `experiment`
resource injects, CAU-2186) or `MLFLOW_EXPERIMENT_NAME`. An experiment bound to a Unity Catalog trace
location (the bank's `traces` schema, CAU-2190) routes its spans to that location's tables by itself;
the log line names it. When no experiment is set there (an app or a job), when the experiment cannot
be opened, or when `BOOKDESK_TRACING=off`, tracing is disabled rather than failing a request or the
app's start.

Every agent's trace carries the tags `bank` and `agent` and the user as `mlflow.trace.user`
(`tag_trace`), so the bank's experiment can be filtered by agent and by who asked.
"""

from __future__ import annotations

import logging
import os
import warnings

import mlflow
from mlflow.entities import Experiment
from mlflow.entities.trace_location import UnityCatalog

from bookdesk.config import DATA_OUT_DIR
from bookdesk.identity import current_identity
from bookdesk.state.actor import local_developer_email, normalise_email

log = logging.getLogger(__name__)
_configured = False


def configure_tracing() -> str:
    """Set the tracking destination once; returns a word for the health log."""
    global _configured
    if _configured:
        return "configured"
    _configured = True
    if os.environ.get("BOOKDESK_TRACING", "").lower() == "off":
        mlflow.tracing.disable()
        return "off"
    in_job = os.environ.get("DATABRICKS_RUNTIME_VERSION")
    if os.environ.get("MLFLOW_TRACKING_URI"):
        experiment_id = os.environ.get("MLFLOW_EXPERIMENT_ID")
        experiment_name = os.environ.get("MLFLOW_EXPERIMENT_NAME")
        if not experiment_id and not experiment_name:
            # a serverless job sets the tracking URI but no experiment, and so would an app without its
            # experiment resource: every span would warn and be lost
            mlflow.tracing.disable()
            log.warning("MLflow tracing disabled: MLFLOW_TRACKING_URI is set but no MLFLOW_EXPERIMENT_ID or _NAME")
            return "off"
        experiment = experiment_id or experiment_name
        try:
            if experiment_id:
                opened = mlflow.set_experiment(experiment_id=experiment_id)
            else:
                opened = mlflow.set_experiment(experiment_name)
        except Exception as err:  # fallback by design: no trace rather than no app (SYSTEM-PATTERNS, Exceptions)
            mlflow.tracing.disable()
            log.warning("MLflow tracing disabled: experiment %s cannot be opened (%s)", experiment, err)
            return "off"
        log.info(
            "MLflow tracing to experiment %s at %s, %s",
            experiment,
            os.environ["MLFLOW_TRACKING_URI"],
            trace_destination(opened),
        )
        return "env"
    # an app carries its host and credentials in the environment; a job's runtime sets DATABRICKS_RUNTIME_VERSION
    on_databricks = (
        os.environ.get("DATABRICKS_HOST")
        and (os.environ.get("DATABRICKS_CLIENT_ID") or os.environ.get("DATABRICKS_TOKEN"))
    ) or in_job
    if on_databricks:
        # on Databricks without an experiment to write to, traces have no home: do not fail requests
        mlflow.tracing.disable()
        log.warning("MLflow tracing disabled: set MLFLOW_TRACKING_URI and MLFLOW_EXPERIMENT_ID to keep traces")
        return "off"
    store = DATA_OUT_DIR / "mlruns"
    store.mkdir(parents=True, exist_ok=True)
    # mlflow-skinny ships no SQLAlchemy, so the local store is the file store; MLflow 3.17 refuses it unless
    # opted in (MLFLOW_ALLOW_FILE_STORE), and its deprecation note is noise here
    os.environ.setdefault("MLFLOW_ALLOW_FILE_STORE", "true")
    warnings.filterwarnings("ignore", message="The filesystem tracking backend", category=FutureWarning)
    mlflow.set_tracking_uri(store.as_uri())
    mlflow.set_experiment("book-desk")
    return "local"


def trace_destination(experiment: Experiment | None) -> str:
    """Where the experiment keeps its traces, for the log: the Unity Catalog table prefix it is bound to
    (`catalog.schema.prefix`), else the experiment's own store."""
    location = experiment.trace_location if experiment is not None else None
    if isinstance(location, UnityCatalog):
        return f"spans in Unity Catalog {location.full_table_prefix}_otel_spans"
    return "spans in the experiment"


def trace_user() -> str | None:
    """Who the trace is for: the signed-in user's address, else the developer's outside Apps, else nobody (a job)."""
    email = current_identity().email
    return normalise_email(email) if email else local_developer_email()


def tag_trace(bank: str, agent: str, user: str | None) -> None:
    """Tag the current trace with its bank and agent, and the user as `mlflow.trace.user`; nothing when tracing is off.
    Only names go in: never a prompt, a token or a key."""
    if mlflow.get_current_active_span() is None:  # tracing off, or no span open
        return
    mlflow.update_current_trace(tags={"bank": bank, "agent": agent}, user=user or None)
