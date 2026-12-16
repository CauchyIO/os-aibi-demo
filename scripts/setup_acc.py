# /// script
# requires-python = ">=3.12"
# dependencies = ["databricks-sdk==0.154.0"]
# ///
"""Prepare the acc workspace for the Book Desk: the catalogs, the secret and the grants (CAU-2172).

Run as ``uv run scripts/setup_acc.py --profile aibi-acc [--apply] [--part <name>] [--grant <principal>]
[--job-principal]``.
A dry run (the default) prints every object it would create or change and writes nothing;
``--apply`` writes; a second apply finds everything in place and prints "nothing to do". Parts, in
order, each an ``ensure_*`` function whose docstring names the lookup, the create and the grant:

1. ``catalogs``: ``book_desk_cauchy`` with its data schema ``cauchy`` and the managed volume ``raw`` in it
   (and the schema ``secrets`` for a catalog in ``LEGACY_SECRET_CATALOGS``, none today);
2. ``secrets``: the Unity Catalog secret ``anthropic_api_key`` in each ``secrets`` schema, from the
   environment variable ``ANTHROPIC_API_KEY`` (the environment, else ``--env-file``, by default the
   repo's ``.env``). The value is never logged, never echoed and never written anywhere but the
   create or rotate call; created when absent, updated only with ``--rotate``;
3. ``grants``: for every ``--grant`` principal (an email, a group, a service principal's
   application id): ``USE CATALOG``; ``USE SCHEMA`` and ``SELECT`` on the data schema; ``READ
   VOLUME`` on ``raw``; ``USE SCHEMA`` on ``secrets``; ``READ SECRET`` on the secret. With
   ``--job-principal`` each ``--grant`` is a job's run-as service principal (the managed mail
   sender, CAU-2211) and gets what the mail jobs read, nothing else: the same catalog, schema and
   secret grants without the volume, ``CAN_USE`` on the warehouse (``--warehouse``, by name) and
   ``CAN_READ`` on the bundle's synced files folder (``--bundle-files``, by default the deploy
   principal's ``<root_path>/files`` of ``databricks.yml``, CAU-2179), where the jobs' code is;
4. ``owners``: the Unity Catalog objects the bundle deploys into or manages, owned by the group
   ``grp-aibi-demo-app-acc`` (CauchyIO/databricks; the deploy principal, Victor and Arie), so the
   deploy principal of CAU-2179 can read and change them: the two data catalogs, the two Lakebase
   catalogs ``book_desk_<bank>_state`` and the two schemas ``book_desk_<bank>.traces``. An object
   the bundle has not created yet is skipped; members keep every right through the group;
5. ``probe``: as the profile's identity, the secret's metadata in both catalogs (name, created,
   updated, by whom); never the value.

Databricks SDK only. The one REST call is the read-back of a secret's grants, because the SDK's
``Privilege`` enum (0.154.0) has no ``READ_SECRET`` and ``grants.get`` drops a privilege it cannot
name. The metastore of acc has no storage root, so a catalog is created with a ``storage_root``:
``--storage-root`` when given, else the one of the metastore's default catalog, the external
location the workspace was created with (probe of 2026-10-19, the slice's Functional concerns).
"""

from __future__ import annotations

import argparse
import enum
import os
import re
import sys
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, TypeVar

from databricks.sdk import WorkspaceClient
from databricks.sdk.common.types.fieldmask import FieldMask
from databricks.sdk.errors import NotFound
from databricks.sdk.service import catalog
from databricks.sdk.service.catalog import Privilege, VolumeType
from databricks.sdk.service.sql import WarehouseAccessControlRequest, WarehousePermissionLevel
from databricks.sdk.service.workspace import WorkspaceObjectAccessControlRequest, WorkspaceObjectPermissionLevel

CATALOGS: dict[str, str] = {
    "book_desk_cauchy": "cauchy",
}  # catalog -> data schema
CATALOG_COMMENT = "Book Desk demo, synthetic data only"
SECRETS_SCHEMA = "secrets"
# The owner of every Unity Catalog object the bundle touches (part ``owners``, CAU-2179); the bundle's
# own catalogs and schemas: resources/lakebase.yml (`postgres_catalogs`), resources/experiments.yml
OWNER_GROUP = "grp-aibi-demo-app-acc"
# Only the original deployments use the legacy secret setup. Cauchy uses Unity Gateway.
LEGACY_SECRET_CATALOGS: tuple[str, ...] = ()
OWNED_CATALOGS = (*CATALOGS, *(f"{name}_state" for name in CATALOGS))
OWNED_SCHEMAS = tuple(f"{name}.traces" for name in CATALOGS)
VOLUME = "raw"
SECRET_NAME = "anthropic_api_key"
KEY_VARIABLE = "ANTHROPIC_API_KEY"
SECRET_COMMENT = "The Anthropic API key the apps and the jobs call Claude with (scripts/setup_acc.py)"
DEFAULT_ENV_FILE = Path(__file__).resolve().parents[1] / ".env"
# The warehouse the jobs query (databricks.yml `warehouse_id` looks it up by the same name)
WAREHOUSE = "_XXS_SQL_WAREHOUSE"
# databricks.yml's acc `root_path` plus `/files`, where the bundle syncs the jobs' code: the deploy
# principal's home, whoever deploys (CAU-2179); the principal is found by display name, as the bundle's
# `deploy_application_id` lookup finds it
BUNDLE_FILES = "/Workspace/Users/{principal}/.bundle/aibi-demo-app/acc/files"
DEPLOY_PRINCIPAL = "sp-deploy-aibi-demo-app-acc"
# Levels that already give what the job principal needs; a held one is never downgraded or replaced
WAREHOUSE_USE = {"CAN_USE", "CAN_MONITOR", "CAN_MANAGE", "IS_OWNER"}
FOLDER_READ = {"CAN_READ", "CAN_RUN", "CAN_EDIT", "CAN_MANAGE"}
APPLICATION_ID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")

T = TypeVar("T")


class SecretPrivilege(enum.Enum):
    """``READ_SECRET``, which ``databricks.sdk.service.catalog.Privilege`` lacks at 0.154.0.

    ``PermissionsChange.as_dict`` sends ``.value``, so the grants API takes it; reading grants back,
    the SDK drops the privilege it cannot name (``held_privileges`` reads the secret's raw).
    """

    READ_SECRET = "READ_SECRET"


class SetupError(RuntimeError):
    """The setup cannot go on: a missing prerequisite, an object a dry run has not created."""


@dataclass(frozen=True)
class Line:
    """One thing the run found, did or would do, as printed."""

    part: str
    state: str  # exists, done, would, not configured, skipped, info
    what: str


class Setup:
    """The client, the mode, the inputs, and what the run has printed so far.

    Every write goes through ``write``, which in a dry run only prints what it would do: that one
    gate is what makes the dry run read-only.
    """

    def __init__(
        self,
        w: WorkspaceClient,
        *,
        apply: bool,
        grants: Sequence[str],
        env: Mapping[str, str],
        rotate: bool = False,
        storage_root: str | None = None,
        job_principal: bool = False,
        warehouse: str = WAREHOUSE,
        bundle_files: str | None = None,
        out: Callable[[str], None] = print,
    ) -> None:
        self.w = w
        self.apply = apply
        self.grants = list(grants)
        self.env = env
        self.rotate = rotate
        self._storage_root = storage_root
        self.job_principal = job_principal
        self.warehouse = warehouse
        self._bundle_files = bundle_files
        self.out = out
        self.part = ""
        self.lines: list[Line] = []

    def note(self, state: str, what: str) -> None:
        self.lines.append(Line(self.part, state, what))
        self.out(f"  [{state}] {what}")

    def exists(self, what: str) -> None:
        self.note("exists", what)

    def write(self, what: str, call: Callable[..., T], *args: Any, **kwargs: Any) -> T | None:
        """Make the SDK call ``call(*args, **kwargs)`` and print ``what``; a dry run only prints."""
        if not self.apply:
            self.note("would", what)
            return None
        result = call(*args, **kwargs)
        self.note("done", what)
        return result

    def would(self, what: str) -> None:
        """Something that waits on an object a dry run has not created; with ``--apply``, an error."""
        if self.apply:
            raise SetupError(f"cannot {what}: what it needs does not exist")
        self.note("would", what)

    def changes_in(self, part: str) -> int:
        return sum(1 for line in self.lines if line.part == part and line.state in ("done", "would"))

    def count(self, state: str) -> int:
        return sum(1 for line in self.lines if line.state == state)

    @property
    def caller(self) -> str:
        return self.w.current_user.me().user_name or ""

    @property
    def bundle_files(self) -> str:
        return self._bundle_files or BUNDLE_FILES.format(principal=self.deploy_principal())

    def deploy_principal(self) -> str:
        """The application id of ``DEPLOY_PRINCIPAL``, the user name its home folder carries."""
        found = [
            sp.application_id
            for sp in self.w.service_principals.list(filter=f'displayName eq "{DEPLOY_PRINCIPAL}"')
            if sp.application_id
        ]
        if len(found) != 1:
            raise SetupError(f"expected one service principal named {DEPLOY_PRINCIPAL!r}, found {len(found)}")
        return found[0]

    def storage_root(self) -> str | None:
        """Where a new catalog keeps its managed data: ``--storage-root``, else nothing when the
        metastore has a root, else the root of the metastore's default catalog (``cauchy_dev1`` on
        acc, the external location the workspace was created with)."""
        if self._storage_root is not None:
            return self._storage_root
        if self.w.metastores.summary().storage_root:
            return None
        default_catalog = self.w.metastores.current().default_catalog_name
        if not default_catalog:
            raise SetupError("the metastore has no storage root and no default catalog: pass --storage-root")
        root = self.w.catalogs.get(name=default_catalog).storage_root
        if not root:
            raise SetupError(f"the metastore has no storage root and {default_catalog} has none: pass --storage-root")
        self._storage_root = root
        return root


# --- 1. The catalogs ------------------------------------------------------------------------------


def ensure_catalogs(s: Setup) -> None:
    """Each catalog looked up with ``catalogs.get`` and created with ``catalogs.create`` (the
    comment and, on a metastore without a storage root, the ``storage_root``); each schema with
    ``schemas.get`` and ``schemas.create``; the volume with ``volumes.read`` and ``volumes.create``
    (managed). Grants are the part ``grants``'s."""
    for name, data_schema in CATALOGS.items():
        catalog_exists = ensure_catalog(s, name)
        for schema in (data_schema, SECRETS_SCHEMA) if name in LEGACY_SECRET_CATALOGS else (data_schema,):
            ensure_schema(s, name, schema, catalog_exists=catalog_exists)
        ensure_volume(s, name, data_schema, catalog_exists=catalog_exists)


def ensure_catalog(s: Setup, name: str) -> bool:
    """True when the catalog exists after this call (found, or created by an apply)."""
    try:
        s.w.catalogs.get(name=name)
        s.exists(f"catalog {name}")
        return True
    except NotFound:
        pass
    root = s.storage_root()
    where = f" (managed location {root})" if root else ""
    s.write(
        f"create catalog {name}{where}",
        s.w.catalogs.create,
        name=name,
        comment=CATALOG_COMMENT,
        storage_root=root,
    )
    return s.apply


def ensure_schema(s: Setup, catalog_name: str, schema: str, *, catalog_exists: bool) -> None:
    full_name = f"{catalog_name}.{schema}"
    if not catalog_exists:
        s.would(f"create schema {full_name}")
        return
    try:
        s.w.schemas.get(full_name=full_name)
        s.exists(f"schema {full_name}")
    except NotFound:
        s.write(f"create schema {full_name}", s.w.schemas.create, name=schema, catalog_name=catalog_name)


def ensure_volume(s: Setup, catalog_name: str, schema: str, *, catalog_exists: bool) -> None:
    full_name = f"{catalog_name}.{schema}.{VOLUME}"
    if not catalog_exists:
        s.would(f"create volume {full_name}")
        return
    try:
        s.w.volumes.read(name=full_name)
        s.exists(f"volume {full_name}")
    except NotFound:
        s.write(
            f"create volume {full_name} (managed)",
            s.w.volumes.create,
            catalog_name=catalog_name,
            schema_name=schema,
            name=VOLUME,
            volume_type=VolumeType.MANAGED,
        )


# --- 2. The secret --------------------------------------------------------------------------------


def secret_full_name(catalog_name: str) -> str:
    return f"{catalog_name}.{SECRETS_SCHEMA}.{SECRET_NAME}"


def ensure_secrets(s: Setup) -> None:
    """The secret looked up with ``secrets_uc.get_secret`` (metadata only: the value is never asked
    for back) and created with ``secrets_uc.create_secret`` from ``ANTHROPIC_API_KEY``; with
    ``--rotate`` an existing one is updated with ``secrets_uc.update_secret`` and the mask
    ``value``. The value is held in memory and sent in that one call; nothing prints it. Without
    the variable the part reports ``not configured`` and writes nothing."""
    value = s.env.get(KEY_VARIABLE)
    for catalog_name in LEGACY_SECRET_CATALOGS:
        full_name = secret_full_name(catalog_name)
        try:
            s.w.secrets_uc.get_secret(full_name=full_name)
            found = True
        except NotFound:
            found = False
        if found and not s.rotate:
            s.exists(f"secret {full_name}")
            continue
        if not value:
            s.note("not configured", f"secret {full_name}: set {KEY_VARIABLE} to the Anthropic API key")
            continue
        secret = catalog.Secret(
            name=SECRET_NAME,
            catalog_name=catalog_name,
            schema_name=SECRETS_SCHEMA,
            value=value,
            comment=SECRET_COMMENT,
        )
        if found:
            s.write(
                f"rotate secret {full_name} from {KEY_VARIABLE}",
                s.w.secrets_uc.update_secret,
                full_name=full_name,
                secret=secret,
                update_mask=FieldMask(["value"]),  # type: ignore[no-untyped-call]
            )
        else:
            s.write(f"create secret {full_name} from {KEY_VARIABLE}", s.w.secrets_uc.create_secret, secret=secret)


# --- 3. The grants --------------------------------------------------------------------------------


def _privilege_name(privilege: Privilege | SecretPrivilege) -> str:
    return str(privilege.value)


def held_privileges(s: Setup, securable_type: str, full_name: str, principal: str) -> set[str] | None:
    """What ``principal`` holds on a securable directly, by name; None when the securable is missing.

    A secret's grants are read raw (``GET /api/2.1/unity-catalog/permissions/secret/<name>``): the
    SDK's typed read drops ``READ_SECRET``, a privilege its enum cannot name (``SecretPrivilege``).
    """
    try:
        if securable_type == "secret":
            raw = s.w.api_client.do(
                "GET",
                f"/api/2.1/unity-catalog/permissions/secret/{full_name}",
                query={"principal": principal},
            )
            assignments = raw.get("privilege_assignments", []) if isinstance(raw, dict) else []
            return {
                str(privilege)
                for assignment in assignments
                if assignment.get("principal") == principal
                for privilege in assignment.get("privileges", [])
            }
        response = s.w.grants.get(securable_type=securable_type, full_name=full_name, principal=principal)
    except NotFound:
        return None
    return {
        _privilege_name(privilege)
        for assignment in response.privilege_assignments or []
        if assignment.principal == principal
        for privilege in assignment.privileges or []
    }


def ensure_grant(
    s: Setup, securable_type: str, full_name: str, principal: str, privileges: Sequence[Privilege | SecretPrivilege]
) -> None:
    """Grant what is missing of ``privileges``: ``grants.get`` (or the raw read for a secret) to see
    what is held, ``grants.update`` to add, never to replace. ``securable_type`` is a string, which
    ``grants.update`` takes as is (``"secret"`` is not in the SDK's ``SecurableType``). A securable
    that is not there is a ``would`` in a dry run and a ``skipped`` line in an apply."""
    names = ", ".join(_privilege_name(p) for p in privileges)
    target = f"{securable_type} {full_name} to {principal}"
    held = held_privileges(s, securable_type, full_name, principal)
    if held is None and s.apply:  # the secret is not configured, say: the run goes on and reports
        s.note("skipped", f"grant {names} on {target}: {securable_type} {full_name} does not exist")
        return
    if held is None:
        s.would(f"grant {names} on {target}")
        return
    missing = [p for p in privileges if _privilege_name(p) not in held]
    if not missing:
        s.exists(f"{names} on {target}")
        return
    s.write(
        f"grant {', '.join(_privilege_name(p) for p in missing)} on {target}",
        s.w.grants.update,
        securable_type=securable_type,
        full_name=full_name,
        changes=[catalog.PermissionsChange(principal=principal, add=missing)],  # type: ignore[arg-type]
    )


def ensure_grants(s: Setup) -> None:
    """For every ``--grant`` principal and both catalogs: ``USE CATALOG`` on the catalog, ``USE
    SCHEMA`` and ``SELECT`` on the data schema, ``READ VOLUME`` on ``raw``, ``USE SCHEMA`` on
    ``secrets`` and ``READ SECRET`` on the secret, each looked up before it is added
    (``ensure_grant``). Without a principal the part reports itself skipped."""
    if not s.grants:
        s.note("info", "no --grant principal: nothing to grant")
        return
    if s.job_principal:
        for principal in s.grants:
            ensure_job_grants(s, principal)
        return
    for principal in s.grants:
        for name, data_schema in CATALOGS.items():
            ensure_grant(s, "catalog", name, principal, [Privilege.USE_CATALOG])
            ensure_grant(s, "schema", f"{name}.{data_schema}", principal, [Privilege.USE_SCHEMA, Privilege.SELECT])
            ensure_grant(s, "volume", f"{name}.{data_schema}.{VOLUME}", principal, [Privilege.READ_VOLUME])
            if name in LEGACY_SECRET_CATALOGS:
                ensure_grant(s, "schema", f"{name}.{SECRETS_SCHEMA}", principal, [Privilege.USE_SCHEMA])
                ensure_grant(s, "secret", secret_full_name(name), principal, [SecretPrivilege.READ_SECRET])


def ensure_job_grants(s: Setup, principal: str) -> None:
    """What a job's run-as service principal needs and nothing else (CAU-2211): per catalog ``USE
    CATALOG``, ``USE SCHEMA`` and ``SELECT`` on the data schema, ``USE SCHEMA`` on ``secrets`` and ``READ
    SECRET`` on the key (no volume); then ``CAN_USE`` on the warehouse and ``CAN_READ`` on the bundle's
    synced files folder, each looked up before it is added and added by a PATCH, which never removes
    another principal's permission."""
    if not APPLICATION_ID.fullmatch(principal):
        raise SetupError(f"--job-principal takes a service principal's application id, not {principal!r}")
    for name, data_schema in CATALOGS.items():
        ensure_grant(s, "catalog", name, principal, [Privilege.USE_CATALOG])
        ensure_grant(s, "schema", f"{name}.{data_schema}", principal, [Privilege.USE_SCHEMA, Privilege.SELECT])
        if name in LEGACY_SECRET_CATALOGS:
            ensure_grant(s, "schema", f"{name}.{SECRETS_SCHEMA}", principal, [Privilege.USE_SCHEMA])
            ensure_grant(s, "secret", secret_full_name(name), principal, [SecretPrivilege.READ_SECRET])
    ensure_warehouse_use(s, principal)
    ensure_folder_read(s, principal)


def ensure_warehouse_use(s: Setup, principal: str) -> None:
    """The warehouse found by name with ``warehouses.list``, its permissions read with
    ``warehouses.get_permissions``, ``CAN_USE`` added with ``warehouses.update_permissions``."""
    found = [wh for wh in s.w.warehouses.list() if wh.name == s.warehouse]
    if len(found) != 1 or not found[0].id:
        raise SetupError(f"expected one warehouse named {s.warehouse!r}, found {len(found)}: pass --warehouse")
    warehouse_id = found[0].id
    target = f"warehouse {s.warehouse} ({warehouse_id}) to {principal}"
    acl = s.w.warehouses.get_permissions(warehouse_id).access_control_list or []
    held = {
        str(p.permission_level.value)
        for entry in acl
        if entry.service_principal_name == principal
        for p in entry.all_permissions or []
        if p.permission_level is not None
    }
    if held & WAREHOUSE_USE:
        s.exists(f"{', '.join(sorted(held & WAREHOUSE_USE))} on {target}")
        return
    s.write(
        f"grant CAN_USE on {target}",
        s.w.warehouses.update_permissions,
        warehouse_id=warehouse_id,
        access_control_list=[
            WarehouseAccessControlRequest(
                service_principal_name=principal, permission_level=WarehousePermissionLevel.CAN_USE
            )
        ],
    )


def ensure_folder_read(s: Setup, principal: str) -> None:
    """The bundle's files folder found with ``workspace.get_status``, its permissions read with
    ``workspace.get_permissions``, ``CAN_READ`` added with ``workspace.update_permissions``. Before the
    first deploy the folder is not there: a ``would`` in a dry run, a ``skipped`` line in an apply."""
    path = s.bundle_files
    target = f"directory {path} to {principal}"
    try:
        status = s.w.workspace.get_status(path)
    except NotFound:
        if s.apply:
            s.note("skipped", f"grant CAN_READ on {target}: the folder does not exist; deploy the bundle first")
        else:
            s.would(f"grant CAN_READ on {target}")
        return
    object_id = str(status.object_id)
    acl = s.w.workspace.get_permissions("directories", object_id).access_control_list or []
    held = {
        str(p.permission_level.value)
        for entry in acl
        if entry.service_principal_name == principal
        for p in entry.all_permissions or []
        if p.permission_level is not None
    }
    if held & FOLDER_READ:
        s.exists(f"{', '.join(sorted(held & FOLDER_READ))} on {target}")
        return
    s.write(
        f"grant CAN_READ on {target}",
        s.w.workspace.update_permissions,
        "directories",
        object_id,
        access_control_list=[
            WorkspaceObjectAccessControlRequest(
                service_principal_name=principal, permission_level=WorkspaceObjectPermissionLevel.CAN_READ
            )
        ],
    )


# --- 4. The probe ---------------------------------------------------------------------------------


def probe(s: Setup) -> None:
    """As the profile's identity, ``secrets_uc.get_secret`` with ``include_value=False`` for both
    catalogs: name, created and by whom, updated and by whom. The value is not requested and not
    printed; a missing secret is reported, not created."""
    for catalog_name in LEGACY_SECRET_CATALOGS:
        full_name = secret_full_name(catalog_name)
        try:
            found = s.w.secrets_uc.get_secret(full_name=full_name, include_value=False)
        except NotFound:
            s.note("info", f"secret {full_name} is not there yet")
            continue
        s.note(
            "info",
            f"secret {found.full_name or full_name}: created {_when(found.create_time)} by {found.created_by},"
            f" updated {_when(found.update_time)} by {found.updated_by}",
        )


def _when(stamp: Any) -> str:
    """A protobuf ``Timestamp`` as the API sent it (RFC 3339), or ``?`` when absent."""
    return str(stamp.ToJsonString()) if stamp is not None else "?"


# --- 4. The owners ------------------------------------------------------------------------------


def ensure_owners(s: Setup) -> None:
    """Each catalog read with ``catalogs.get`` and each schema with ``schemas.get``; one not owned by
    ``OWNER_GROUP`` gets it with ``catalogs.update`` or ``schemas.update`` (``owner``). The caller must
    own the object or be a metastore admin; an object that does not exist yet is skipped."""
    for name in OWNED_CATALOGS:
        try:
            owner = s.w.catalogs.get(name=name).owner
        except NotFound:
            s.note("skipped", f"owner of catalog {name}: the catalog does not exist yet")
            continue
        if owner == OWNER_GROUP:
            s.exists(f"catalog {name} owned by {OWNER_GROUP}")
        else:
            s.write(
                f"set owner of catalog {name} to {OWNER_GROUP} (was {owner})",
                s.w.catalogs.update,
                name=name,
                owner=OWNER_GROUP,
            )
    for full_name in OWNED_SCHEMAS:
        try:
            owner = s.w.schemas.get(full_name=full_name).owner
        except NotFound:
            s.note("skipped", f"owner of schema {full_name}: the schema does not exist yet")
            continue
        if owner == OWNER_GROUP:
            s.exists(f"schema {full_name} owned by {OWNER_GROUP}")
        else:
            s.write(
                f"set owner of schema {full_name} to {OWNER_GROUP} (was {owner})",
                s.w.schemas.update,
                full_name=full_name,
                owner=OWNER_GROUP,
            )


# --- The run --------------------------------------------------------------------------------------

PARTS: dict[str, Callable[[Setup], None]] = {
    "catalogs": ensure_catalogs,
    "secrets": ensure_secrets,
    "grants": ensure_grants,
    "owners": ensure_owners,
    "probe": probe,
}


def run(s: Setup, only: Sequence[str] = ()) -> None:
    """Every part in order, or only those named; an error stops the run where it happened."""
    for name, part in PARTS.items():
        if only and name not in only:
            continue
        s.part = name
        s.out(f"\n== {name}")
        part(s)
        if s.changes_in(name) == 0:
            s.out("  nothing to do")


def read_env_file(path: Path) -> dict[str, str]:
    """``KEY=VALUE`` lines of a dotenv file, comments and blanks skipped, surrounding quotes removed.
    Only ``ANTHROPIC_API_KEY`` is taken; the value goes nowhere but the returned mapping."""
    found: dict[str, str] = {}
    if not path.is_file():
        return found
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.removeprefix("export ").strip()
        if key == KEY_VARIABLE:
            found[key] = value.strip().strip("'\"")
    return found


def environment(env_file: Path | None) -> dict[str, str]:
    """The process environment over the env file: a variable set in the shell wins."""
    merged = read_env_file(env_file) if env_file else {}
    merged.update({k: v for k, v in os.environ.items() if k == KEY_VARIABLE})
    return merged


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--profile", required=True, help="the CLI profile of the acc workspace; never guessed")
    parser.add_argument("--apply", action="store_true", help="create what is missing (default: dry run)")
    parser.add_argument("--part", action="append", default=[], choices=sorted(PARTS), help="run only this part")
    parser.add_argument(
        "--grant", action="append", default=[], metavar="PRINCIPAL", help="an email, a group or an application id"
    )
    parser.add_argument("--rotate", action="store_true", help="update an existing secret from the variable")
    parser.add_argument(
        "--job-principal",
        action="store_true",
        help="each --grant is a job's run-as service principal: the job grant set (no volume; warehouse, code folder)",
    )
    parser.add_argument("--warehouse", default=WAREHOUSE, help=f"the jobs' warehouse, by name (default {WAREHOUSE})")
    parser.add_argument(
        "--bundle-files", help="the bundle's synced files folder (default: the deploy principal's acc root_path/files)"
    )
    parser.add_argument(
        "--env-file",
        type=Path,
        default=DEFAULT_ENV_FILE,
        help=f"dotenv file read for {KEY_VARIABLE} when the shell does not set it (default: the repo's .env)",
    )
    parser.add_argument(
        "--storage-root", help="managed location for a new catalog (default: the metastore's default catalog's)"
    )
    args = parser.parse_args(argv)

    w = WorkspaceClient(profile=args.profile)
    s = Setup(
        w,
        apply=args.apply,
        grants=args.grant,
        env=environment(args.env_file),
        rotate=args.rotate,
        storage_root=args.storage_root,
        job_principal=args.job_principal,
        warehouse=args.warehouse,
        bundle_files=args.bundle_files,
    )
    mode = "apply" if args.apply else "dry run, nothing is written"
    print(f"workspace {w.config.host}, profile {args.profile}, signed in as {s.caller}; {mode}")
    try:
        run(s, only=args.part)
    except Exception as error:
        message = str(error)
        if value := s.env.get(KEY_VARIABLE):  # an error must never echo the key back
            message = message.replace(value, "<redacted>")
        print(f"\nSTOPPED in {s.part}: {type(error).__name__}: {message}")
        return 2
    changes = s.count("done") + s.count("would")
    print(
        f"\n{changes} changes {'made' if args.apply else 'to make'}, {s.count('exists')} in place,"
        f" {s.count('not configured')} not configured"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
