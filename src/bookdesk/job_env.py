"""
What a mail job's task takes from where it runs (the OKR mail of CAU-2155, the dashboard refresh of
CAU-2164): the queries on the SQL warehouse as the job's run-as identity (or, on a laptop, a named CLI
profile's), DuckDB without a warehouse; and the model: in a job Databricks-hosted Claude through Unity
Gateway as the same run-as identity (CAU-2386; no key is read), on a laptop what the environment (or
`.env`) configures. Each reports where it came from, so the task's first line names it.
"""

from __future__ import annotations

import os

from bookdesk.adapters.graph_mail import JOB_ENV
from bookdesk.config import DATA_OUT_DIR
from bookdesk.data import (
    DuckDbQueryService,
    QueryCatalog,
    QueryService,
    WarehouseQueryService,
    default_duckdb_paths,
)
from bookdesk.model import ModelError, ModelService, NoModel, gateway_model
from bookdesk.model import create_model_service as create_local_model_service
from bookdesk.profiles import PROFILE_KEYS, ProfileKey


def in_job() -> bool:
    return bool(os.environ.get(JOB_ENV))


def query_service(warehouse_id: str, queries: QueryCatalog, profile: str = "") -> QueryService:
    """The warehouse as the job's identity (or, on a laptop, the named CLI profile's), DuckDB without one."""
    if warehouse_id:
        catalogs: dict[ProfileKey, str] = {key: f"book_desk_{key}" for key in PROFILE_KEYS}
        client = None
        if profile:
            from databricks.sdk import WorkspaceClient

            client = WorkspaceClient(profile=profile)
        return WarehouseQueryService(warehouse_id, catalogs, queries, client=client)
    return DuckDbQueryService(default_duckdb_paths(DATA_OUT_DIR), queries)


def model_service(bank: ProfileKey) -> tuple[ModelService, str, str]:
    """The model, where it came from, and why it is off when it is: the writer then keeps the rules
    text and the mail names that reason. `bank` names the job's bank in that line."""
    if not in_job():
        model = create_local_model_service()
        if model.provider == "none":
            return model, "none configured", "no model configured"
        if model.provider == "databricks":
            return model, f"Unity Gateway {model.model} as the Databricks CLI profile", ""
        return model, "the environment (.env)", ""
    try:
        model = gateway_model()
    except ModelError as err:
        # fallback by design: the mail goes out with the rules text and names it
        return NoModel(), f"none ({err})", "the model's Databricks credentials could not be resolved"
    return model, f"Unity Gateway {model.model} as the job's run-as identity ({bank})", ""
