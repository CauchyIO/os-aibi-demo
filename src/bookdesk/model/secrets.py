"""
The model key on Databricks: a Unity Catalog secret (`book_desk_<bank>.secrets.anthropic_api_key`),
read once as the app's service principal through the REST API with `include_value`, which works
on every SDK version (`docs/research/uc-secrets.md` § 2). In a job the read is
`dbutils.secrets.get(catalog=, schema=, key=)` (`read_uc_secret_in_job`, the OKR mail job of CAU-2155).
The value never reaches a log or an error message.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from bookdesk.model.model_service import ModelError

if TYPE_CHECKING:
    from databricks.sdk import WorkspaceClient


def read_uc_secret(full_name: str, client: WorkspaceClient | None = None) -> str:
    """The value of `catalog.schema.secret`; raises `ModelError` naming the secret, never the value."""
    if full_name.count(".") != 2:
        raise ModelError(f"A Unity Catalog secret name has three parts: {full_name}")
    try:
        if client is None:
            from databricks.sdk import WorkspaceClient

            client = WorkspaceClient()
        body: Any = client.api_client.do(
            "GET", f"/api/2.1/unity-catalog/secrets/{full_name}", query={"include_value": "true"}
        )
    except Exception as err:  # the SDK raises many types; none may carry the value
        raise ModelError(f"Unity Catalog secret {full_name} could not be read ({type(err).__name__})") from None
    value = body.get("effective_value") if isinstance(body, dict) else None
    if not isinstance(value, str) or not value:
        raise ModelError(f"Unity Catalog secret {full_name} returned no value")
    return value


def read_uc_secret_in_job(full_name: str, dbutils: Any = None) -> str:
    """In a job: `dbutils.secrets.get(catalog=, schema=, key=)` on `catalog.schema.secret`, as the job's
    run-as identity (`docs/research/uc-secrets.md` § 3); raises `ModelError` naming the secret, never the value."""
    parts = full_name.split(".")
    if len(parts) != 3 or not all(parts):
        raise ModelError(f"A Unity Catalog secret name has three parts: {full_name}")
    catalog, schema, key = parts
    try:
        if dbutils is None:
            from databricks.sdk.runtime import dbutils as runtime_dbutils

            dbutils = runtime_dbutils
        # the SDK's stub types `get` with a scope; the Unity Catalog form takes catalog, schema and key
        secrets: Any = dbutils.secrets
        value = secrets.get(catalog=catalog, schema=schema, key=key)
    except Exception as err:  # dbutils raises many types; none may carry the value
        raise ModelError(f"Unity Catalog secret {full_name} could not be read ({type(err).__name__})") from None
    if not isinstance(value, str) or not value:
        raise ModelError(f"Unity Catalog secret {full_name} returned no value")
    return value
