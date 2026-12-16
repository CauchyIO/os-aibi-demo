"""Unit tests of ``scripts/setup_acc.py``.

The client is a ``MagicMock(spec=WorkspaceClient)`` whose services are autospecced from the SDK
classes and read and write one in-memory ``World``: a create is found by the next lookup, so a
second run over the same world is what "nothing to do" means. No network, no clock.
"""

from __future__ import annotations

from collections.abc import Container, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, create_autospec

import pytest
import setup_acc as setup
from databricks.sdk import WorkspaceClient
from databricks.sdk.errors import NotFound
from databricks.sdk.service import catalog, iam, sql, workspace
from google.protobuf.timestamp_pb2 import Timestamp

pytestmark = pytest.mark.unit

CALLER = "victor@cauchy.io"
SENDER = "f6f69c79-3235-4360-a7dc-1401c1e1b4be"  # the managed mail sender on acc (CAU-2211)
WAREHOUSE_ID = "13ee27ac339ceda7"
DEPLOYER = "045f7ce2-9364-418a-bc90-e782d7477f90"  # sp-deploy-aibi-demo-app-acc on acc (CAU-2179)
FILES = f"/Workspace/Users/{DEPLOYER}/.bundle/aibi-demo-app/acc/files"
ROOT = "abfss://unity-catalog-storage@dbstorage.dfs.core.windows.net/971256932836835"
KEY = "sk-ant-unit-test-value-that-must-never-be-printed"
STAMP = Timestamp()
STAMP.FromJsonString("2026-10-19T14:00:00Z")
EXPECTED_OBJECTS = [
    "catalog book_desk_cauchy",
    "schema book_desk_cauchy.cauchy",
    "volume book_desk_cauchy.cauchy.raw",
]


@dataclass
class World:
    """What the workspace holds, and every write made to it, in order."""

    catalogs: dict[str, catalog.CatalogInfo] = field(default_factory=dict)
    schemas: dict[str, catalog.SchemaInfo] = field(default_factory=dict)
    volumes: dict[str, catalog.VolumeInfo] = field(default_factory=dict)
    secrets: dict[str, catalog.Secret] = field(default_factory=dict)
    grants: dict[tuple[str, str, str], set[str]] = field(default_factory=dict)
    # workspace permissions: (object type, id) -> service principal -> levels
    acls: dict[tuple[str, str], dict[str, set[str]]] = field(default_factory=dict)
    folders: dict[str, int] = field(default_factory=lambda: {FILES: 42})
    log: list[str] = field(default_factory=list)


def client(world: World) -> MagicMock:
    w = MagicMock(spec=WorkspaceClient)
    w.config.host = "https://adb-1.azuredatabricks.net"
    w.current_user = create_autospec(iam.CurrentUserAPI, instance=True)
    w.current_user.me.return_value = iam.User(user_name=CALLER)
    w.service_principals = create_autospec(iam.ServicePrincipalsAPI, instance=True)
    w.service_principals.list.side_effect = lambda filter=None, **kw: (
        [iam.ServicePrincipal(application_id=DEPLOYER, display_name="sp-deploy-aibi-demo-app-acc")]
        if filter == 'displayName eq "sp-deploy-aibi-demo-app-acc"'
        else []
    )

    w.metastores = create_autospec(catalog.MetastoresAPI, instance=True)
    w.metastores.summary.return_value = catalog.GetMetastoreSummaryResponse(storage_root=None)
    w.metastores.current.return_value = catalog.MetastoreAssignment(
        default_catalog_name="cauchy_dev1", metastore_id="m", workspace_id=1
    )
    world.catalogs.setdefault("cauchy_dev1", catalog.CatalogInfo(name="cauchy_dev1", storage_root=ROOT))

    w.catalogs = create_autospec(catalog.CatalogsAPI, instance=True)

    def get_catalog(name: str, **_: Any) -> catalog.CatalogInfo:
        if name not in world.catalogs:
            raise NotFound(f"Catalog '{name}' does not exist.")
        return world.catalogs[name]

    def create_catalog(name: str, **kwargs: Any) -> catalog.CatalogInfo:
        world.log.append(f"create catalog {name} storage_root={kwargs.get('storage_root')}")
        world.catalogs[name] = catalog.CatalogInfo(name=name, comment=kwargs.get("comment"), owner=CALLER)
        return world.catalogs[name]

    def update_catalog(name: str, owner: str | None = None, **_: Any) -> catalog.CatalogInfo:
        world.log.append(f"owner catalog {name} {owner}")
        world.catalogs[name].owner = owner
        return world.catalogs[name]

    w.catalogs.get.side_effect = get_catalog
    w.catalogs.create.side_effect = create_catalog
    w.catalogs.update.side_effect = update_catalog

    w.schemas = create_autospec(catalog.SchemasAPI, instance=True)

    def get_schema(full_name: str, **_: Any) -> catalog.SchemaInfo:
        if full_name not in world.schemas:
            raise NotFound(f"Schema '{full_name}' does not exist.")
        return world.schemas[full_name]

    def create_schema(name: str, catalog_name: str, **_: Any) -> catalog.SchemaInfo:
        if catalog_name not in world.catalogs:
            raise NotFound(f"Catalog '{catalog_name}' does not exist.")
        full_name = f"{catalog_name}.{name}"
        world.log.append(f"create schema {full_name}")
        world.schemas[full_name] = catalog.SchemaInfo(name=name, catalog_name=catalog_name, full_name=full_name)
        return world.schemas[full_name]

    def update_schema(full_name: str, owner: str | None = None, **_: Any) -> catalog.SchemaInfo:
        world.log.append(f"owner schema {full_name} {owner}")
        world.schemas[full_name].owner = owner
        return world.schemas[full_name]

    w.schemas.get.side_effect = get_schema
    w.schemas.create.side_effect = create_schema
    w.schemas.update.side_effect = update_schema

    w.volumes = create_autospec(catalog.VolumesAPI, instance=True)

    def read_volume(name: str, **_: Any) -> catalog.VolumeInfo:
        if name not in world.volumes:
            raise NotFound(f"Volume '{name}' does not exist.")
        return world.volumes[name]

    def create_volume(catalog_name: str, schema_name: str, name: str, volume_type: Any, **_: Any) -> catalog.VolumeInfo:
        if f"{catalog_name}.{schema_name}" not in world.schemas:
            raise NotFound(f"Schema '{catalog_name}.{schema_name}' does not exist.")
        full_name = f"{catalog_name}.{schema_name}.{name}"
        world.log.append(f"create volume {full_name} {volume_type.value}")
        world.volumes[full_name] = catalog.VolumeInfo(full_name=full_name, name=name, volume_type=volume_type)
        return world.volumes[full_name]

    w.volumes.read.side_effect = read_volume
    w.volumes.create.side_effect = create_volume

    w.secrets_uc = create_autospec(catalog.SecretsUcAPI, instance=True)

    def get_secret(full_name: str, include_value: bool | None = None, **_: Any) -> catalog.Secret:
        assert not include_value, "the script never asks for the value"
        if full_name not in world.secrets:
            raise NotFound(f"Secret '{full_name}' does not exist.")
        found = world.secrets[full_name]
        return catalog.Secret(  # as the platform answers: metadata, no value
            name=found.name,
            catalog_name=found.catalog_name,
            schema_name=found.schema_name,
            value="",
            full_name=full_name,
            created_by=CALLER,
            updated_by=CALLER,
            create_time=STAMP,
            update_time=STAMP,
        )

    def create_secret(secret: catalog.Secret) -> catalog.Secret:
        if f"{secret.catalog_name}.{secret.schema_name}" not in world.schemas:
            raise NotFound(f"Schema '{secret.catalog_name}.{secret.schema_name}' does not exist.")
        full_name = f"{secret.catalog_name}.{secret.schema_name}.{secret.name}"
        world.log.append(f"create secret {full_name}")  # never the value
        world.secrets[full_name] = secret
        return metadata(secret, full_name)

    def update_secret(full_name: str, secret: catalog.Secret, update_mask: Any) -> catalog.Secret:
        assert list(update_mask.paths) == ["value"]
        world.log.append(f"rotate secret {full_name}")
        world.secrets[full_name] = secret
        return metadata(secret, full_name)

    def metadata(secret: catalog.Secret, full_name: str) -> catalog.Secret:
        return catalog.Secret(
            name=secret.name,
            catalog_name=secret.catalog_name,
            schema_name=secret.schema_name,
            value="",
            full_name=full_name,
        )

    w.secrets_uc.get_secret.side_effect = get_secret
    w.secrets_uc.create_secret.side_effect = create_secret
    w.secrets_uc.update_secret.side_effect = update_secret

    w.grants = create_autospec(catalog.GrantsAPI, instance=True)

    def securable_exists(securable_type: str, full_name: str) -> bool:
        store: dict[str, Container[str]] = {
            "catalog": world.catalogs,
            "schema": world.schemas,
            "volume": world.volumes,
            "secret": world.secrets,
        }
        return full_name in store[securable_type]

    def get_grants(securable_type: str, full_name: str, principal: str | None = None, **_: Any) -> Any:
        if not securable_exists(securable_type, full_name):
            raise NotFound(f"{securable_type} '{full_name}' does not exist.")
        held = world.grants.get((securable_type, full_name, principal or ""), set())
        # As the SDK parses the platform's answer: a privilege its enum cannot name is dropped.
        privileges = [catalog.Privilege(p) for p in held if p in catalog.Privilege.__members__]
        return catalog.GetPermissionsResponse(
            privilege_assignments=[catalog.PrivilegeAssignment(principal=principal, privileges=privileges)]
        )

    def update_grants(securable_type: str, full_name: str, changes: list[catalog.PermissionsChange], **_: Any) -> Any:
        for change in changes:
            names = [p.value for p in change.add or []]
            world.log.append(f"grant {', '.join(names)} on {securable_type} {full_name} to {change.principal}")
            world.grants.setdefault((securable_type, full_name, change.principal or ""), set()).update(names)
        return catalog.UpdatePermissionsResponse()

    w.grants.get.side_effect = get_grants
    w.grants.update.side_effect = update_grants

    def do(method: str, path: str, query: dict[str, str] | None = None, **_: Any) -> dict[str, Any]:
        assert method == "GET" and path.startswith("/api/2.1/unity-catalog/permissions/secret/")
        full_name = path.rsplit("/", 1)[1]
        if full_name not in world.secrets:
            raise NotFound(f"Secret '{full_name}' does not exist.")
        principal = (query or {}).get("principal", "")
        held = sorted(world.grants.get(("secret", full_name, principal), set()))
        return {"privilege_assignments": [{"principal": principal, "privileges": held}]} if held else {}

    w.api_client = MagicMock()
    w.api_client.do.side_effect = do

    def acl(kind: str, object_id: str) -> list[Any]:
        return [
            {"service_principal_name": sp, "all_permissions": [{"permission_level": level} for level in sorted(levels)]}
            for sp, levels in world.acls.get((kind, object_id), {}).items()
        ]

    def add(kind: str, object_id: str, requests: list[Any]) -> None:
        for request in requests:
            level = request.permission_level.value
            world.log.append(f"permit {level} on {kind} {object_id} to {request.service_principal_name}")
            world.acls.setdefault((kind, object_id), {}).setdefault(request.service_principal_name, set()).add(level)

    w.warehouses = create_autospec(sql.WarehousesAPI, instance=True)
    w.warehouses.list.return_value = [
        sql.EndpointInfo(id=WAREHOUSE_ID, name="_XXS_SQL_WAREHOUSE"),
        sql.EndpointInfo(id="other", name="Starter Warehouse"),
    ]
    w.warehouses.get_permissions.side_effect = lambda warehouse_id: sql.WarehousePermissions.from_dict(
        {"access_control_list": acl("warehouses", warehouse_id)}
    )
    w.warehouses.update_permissions.side_effect = lambda warehouse_id, access_control_list: add(
        "warehouses", warehouse_id, access_control_list
    )

    w.workspace = create_autospec(workspace.WorkspaceAPI, instance=True)

    def get_status(path: str) -> workspace.ObjectInfo:
        if path not in world.folders:
            raise NotFound(f"Path ({path}) doesn't exist.")
        return workspace.ObjectInfo(
            path=path, object_id=world.folders[path], object_type=workspace.ObjectType.DIRECTORY
        )

    w.workspace.get_status.side_effect = get_status
    w.workspace.get_permissions.side_effect = lambda kind, object_id: workspace.WorkspaceObjectPermissions.from_dict(
        {"access_control_list": acl(kind, object_id)}
    )
    w.workspace.update_permissions.side_effect = lambda kind, object_id, access_control_list: add(
        kind, object_id, access_control_list
    )
    return w


@pytest.fixture
def world() -> World:
    return World()


def setup_for(world: World, *, apply: bool, grants: tuple[str, ...] = (), key: str | None = KEY, **kw: Any) -> Any:
    printed: list[str] = []
    env = {setup.KEY_VARIABLE: key} if key else {}
    s = setup.Setup(client(world), apply=apply, grants=grants, env=env, out=printed.append, **kw)
    return s, printed


def states(s: setup.Setup, part: str | None = None) -> Iterator[tuple[str, str]]:
    for line in s.lines:
        if part is None or line.part == part:
            yield line.state, line.what


# --- The run as a whole ---------------------------------------------------------------------------


def test_a_dry_run_lists_every_object_and_writes_nothing(world: World) -> None:
    s, printed = setup_for(world, apply=False, grants=(CALLER,))
    setup.run(s)
    would = [what for state, what in states(s) if state == "would"]
    assert [
        w.removeprefix("create ").split(" (")[0].split(" from ")[0] for w in would[: len(EXPECTED_OBJECTS)]
    ] == EXPECTED_OBJECTS
    assert would[0] == f"create catalog book_desk_cauchy (managed location {ROOT})"
    assert sum(1 for w in would if w.startswith("grant ")) == 3
    assert world.log == [] and len(world.catalogs) == 1  # only the pre-existing default catalog
    assert "  nothing to do" not in printed[: printed.index("\n== secrets")]  # the catalogs part has work to do


def test_an_apply_builds_everything_and_a_second_has_nothing_to_do(world: World) -> None:
    s, _ = setup_for(world, apply=True, grants=(CALLER,))
    setup.run(s)
    writes = [entry for entry in world.log if not entry.startswith(("grant", "owner"))]
    created = [entry.split(" storage_root=")[0].split(" MANAGED")[0] for entry in writes]
    assert created == [f"create {name}" for name in EXPECTED_OBJECTS]
    assert world.log[0] == f"create catalog book_desk_cauchy storage_root={ROOT}"
    assert world.grants[("schema", "book_desk_cauchy.cauchy", CALLER)] == {"USE_SCHEMA", "SELECT"}
    assert not any(kind == "secret" for kind, _, _ in world.grants)  # no catalog keeps a model key (Unity Gateway)

    again, printed = setup_for(world, apply=True, grants=(CALLER,))
    before = list(world.log)
    setup.run(again)
    assert world.log == before
    # the bundle's own catalogs and schemas are not in this world, so their owners are skipped
    assert {state for state, _ in states(again)} <= {"exists", "info", "skipped"}
    assert printed.count("  nothing to do") == len(setup.PARTS)


# --- One test per part ----------------------------------------------------------------------------


def test_owners_go_to_the_group_once_and_a_missing_object_is_skipped(world: World) -> None:
    for name in setup.OWNED_CATALOGS[:1]:
        world.catalogs[name] = catalog.CatalogInfo(name=name, owner=CALLER)
    world.schemas["book_desk_cauchy.traces"] = catalog.SchemaInfo(full_name="book_desk_cauchy.traces", owner=CALLER)
    dry, _ = setup_for(world, apply=False)
    setup.run(dry, only=["owners"])
    assert list(states(dry, "owners")) == [
        ("would", "set owner of catalog book_desk_cauchy to grp-aibi-demo-app-acc (was victor@cauchy.io)"),
        ("skipped", "owner of catalog book_desk_cauchy_state: the catalog does not exist yet"),
        ("would", "set owner of schema book_desk_cauchy.traces to grp-aibi-demo-app-acc (was victor@cauchy.io)"),
    ]
    assert world.log == []
    s, _ = setup_for(world, apply=True)
    setup.run(s, only=["owners"])
    assert world.log == [
        "owner catalog book_desk_cauchy grp-aibi-demo-app-acc",
        "owner schema book_desk_cauchy.traces grp-aibi-demo-app-acc",
    ]
    again, printed = setup_for(world, apply=True)
    setup.run(again, only=["owners"])
    assert len(world.log) == 2 and printed.count("  nothing to do") == 1
    assert {state for state, _ in states(again, "owners")} == {"exists", "skipped"}


def test_catalogs_are_looked_up_before_they_are_created(world: World) -> None:
    s, _ = setup_for(world, apply=True)
    setup.run(s, only=["catalogs"])
    assert s.w.catalogs.get.call_count == 2  # the default catalog's storage root, then the bank's
    assert s.w.catalogs.create.call_count == 1
    again, _ = setup_for(world, apply=True)
    setup.run(again, only=["catalogs"])
    assert again.w.catalogs.create.call_count == 0 and again.w.schemas.create.call_count == 0
    assert again.w.volumes.create.call_count == 0
    assert list(states(again, "catalogs")) == [("exists", name) for name in EXPECTED_OBJECTS]


def test_a_given_storage_root_wins_and_the_metastore_root_means_none(world: World) -> None:
    s, _ = setup_for(world, apply=True, storage_root="abfss://mine@acct.dfs.core.windows.net/book")
    setup.run(s, only=["catalogs"])
    assert world.log[0].endswith("storage_root=abfss://mine@acct.dfs.core.windows.net/book")
    rooted = World()
    s2, _ = setup_for(rooted, apply=True)
    s2.w.metastores.summary.return_value = catalog.GetMetastoreSummaryResponse(storage_root="abfss://root@x/")
    setup.run(s2, only=["catalogs"])
    assert rooted.log[0] == "create catalog book_desk_cauchy storage_root=None"


def test_grants_are_looked_up_before_they_are_added(world: World) -> None:
    s, _ = setup_for(world, apply=True, grants=(CALLER,))
    setup.run(s)
    assert s.w.grants.update.call_count == 3
    assert s.w.grants.get.call_count == 3 and s.w.api_client.do.call_count == 0  # no secret, so no raw read
    world.grants[("schema", "book_desk_cauchy.cauchy", CALLER)].discard("SELECT")  # a privilege revoked by hand
    again, _ = setup_for(world, apply=True, grants=(CALLER,))
    setup.run(again, only=["grants"])
    assert again.w.grants.update.call_count == 1
    assert ("done", f"grant SELECT on schema book_desk_cauchy.cauchy to {CALLER}") in states(again, "grants")


def test_grants_without_a_principal_touch_nothing(world: World) -> None:
    s, _ = setup_for(world, apply=True)
    setup.run(s, only=["grants"])
    assert s.w.grants.update.call_count == 0 and s.w.grants.get.call_count == 0
    assert list(states(s, "grants")) == [("info", "no --grant principal: nothing to grant")]


def test_the_env_file_is_read_for_the_key_only_and_the_shell_wins(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text("# local\nexport OTHER=1\nANTHROPIC_API_KEY='from-file'\n", encoding="utf-8")
    monkeypatch.delenv(setup.KEY_VARIABLE, raising=False)
    assert setup.environment(env_file) == {setup.KEY_VARIABLE: "from-file"}
    monkeypatch.setenv(setup.KEY_VARIABLE, "from-shell")
    assert setup.environment(env_file) == {setup.KEY_VARIABLE: "from-shell"}
    assert setup.environment(tmp_path / "missing") == {setup.KEY_VARIABLE: "from-shell"}


def test_main_runs_a_dry_run(
    world: World, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    w = client(world)
    monkeypatch.setattr(setup, "WorkspaceClient", lambda profile: w)
    monkeypatch.setenv(setup.KEY_VARIABLE, KEY)
    assert setup.main(["--profile", "aibi-acc", "--env-file", str(tmp_path / "none")]) == 0
    out = capsys.readouterr().out
    assert "dry run, nothing is written" in out and world.log == []
    assert out.rstrip().endswith("3 changes to make, 0 in place, 0 not configured")


# --- The job principal (CAU-2211) -----------------------------------------------------------------

JOB_GRANTS = [
    f"grant USE_CATALOG on catalog book_desk_cauchy to {SENDER}",
    f"grant USE_SCHEMA, SELECT on schema book_desk_cauchy.cauchy to {SENDER}",
    f"grant CAN_USE on warehouse _XXS_SQL_WAREHOUSE ({WAREHOUSE_ID}) to {SENDER}",
    f"grant CAN_READ on directory {FILES} to {SENDER}",
]


def built(world: World) -> None:
    """The catalogs, schemas and secrets as the first parts make them."""
    s, _ = setup_for(world, apply=True)
    setup.run(s, only=["catalogs", "secrets"])
    world.log.clear()


def test_a_dry_run_for_the_job_principal_lists_exactly_its_grants_and_no_volume(world: World) -> None:
    built(world)
    s, _ = setup_for(world, apply=False, grants=(SENDER,), job_principal=True)
    setup.run(s, only=["grants"])
    assert list(states(s, "grants")) == [("would", line) for line in JOB_GRANTS]
    assert not any("VOLUME" in what or "volume" in what for _, what in states(s))
    assert world.log == []


def test_an_apply_for_the_job_principal_adds_its_grants_once(world: World) -> None:
    built(world)
    s, _ = setup_for(world, apply=True, grants=(SENDER,), job_principal=True)
    setup.run(s, only=["grants"])
    assert [what for state, what in states(s, "grants") if state == "done"] == JOB_GRANTS
    assert ("volume", "book_desk_cauchy.cauchy.raw", SENDER) not in world.grants
    assert world.acls[("warehouses", WAREHOUSE_ID)][SENDER] == {"CAN_USE"}
    assert world.acls[("directories", "42")][SENDER] == {"CAN_READ"}
    # update_permissions is the PATCH that adds; the replacing set_permissions is never called
    assert s.w.warehouses.set_permissions.call_count == 0 and s.w.workspace.set_permissions.call_count == 0
    again, printed = setup_for(world, apply=True, grants=(SENDER,), job_principal=True)
    before = list(world.log)
    setup.run(again, only=["grants"])
    assert world.log == before and {state for state, _ in states(again)} == {"exists"}
    assert printed[-1] == "  nothing to do"


def test_a_job_principal_is_an_application_id_and_the_folder_waits_for_a_deploy(world: World) -> None:
    built(world)
    s, _ = setup_for(world, apply=False, grants=(CALLER,), job_principal=True)
    with pytest.raises(setup.SetupError, match="application id"):
        setup.run(s, only=["grants"])
    world.folders.clear()  # before the first deploy
    s2, _ = setup_for(world, apply=True, grants=(SENDER,), job_principal=True)
    setup.run(s2, only=["grants"])
    assert list(states(s2, "grants"))[-1] == (
        "skipped",
        f"grant CAN_READ on directory {FILES} to {SENDER}: the folder does not exist; deploy the bundle first",
    )
    s3, _ = setup_for(world, apply=False, grants=(SENDER,), job_principal=True, warehouse="missing")
    with pytest.raises(setup.SetupError, match="one warehouse named 'missing'"):
        setup.run(s3, only=["grants"])


def test_the_files_folder_is_the_bundles_acc_root_path(
    world: World, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    bundle = (Path(__file__).resolve().parents[2] / "databricks.yml").read_text(encoding="utf-8")
    assert "name: aibi-demo-app" in bundle
    assert "root_path: /Workspace/Users/${var.deploy_application_id}/.bundle/${bundle.name}/${bundle.target}" in bundle
    assert "service_principal: sp-deploy-aibi-demo-app-acc" in bundle  # the name the script looks up too
    s, _ = setup_for(world, apply=False)
    assert s.bundle_files == FILES
    w = client(world)
    monkeypatch.setattr(setup, "WorkspaceClient", lambda profile: w)
    argv = ["--profile", "aibi-acc", "--part", "grants", "--grant", SENDER, "--job-principal", "--bundle-files", "/x"]
    assert setup.main(argv) == 0
    out = capsys.readouterr().out
    assert f"[would] grant CAN_READ on directory /x to {SENDER}" in out and world.log == []
    assert out.rstrip().endswith("4 changes to make, 0 in place, 0 not configured")
