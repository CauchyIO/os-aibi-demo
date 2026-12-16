# /// script
# requires-python = ">=3.11"
# dependencies = ["databricks-sdk==0.154.0"]
# ///
"""
The grants the two Book Desk apps' service principals need on acc, once the apps exist, and each
app's thumbnail on the Apps page.

Each app runs as its own service principal (`databricks apps get <name>` names it). The user's
queries run on their behalf, so the principal reads little: the catalog and the bank's schema for
the agents and the scheduler (USE CATALOG, USE SCHEMA, SELECT), the `secrets` schema and the
model key's secret (USE SCHEMA, READ SECRET; MANAGE as the fallback if the GET with
`include_value` is gated as the API reference says, docs/research/uc-secrets.md § 1). Lakebase
grants come from the bundle (the `postgres` app resource and the project's permissions).

Each app's thumbnail is `resources/thumbnails/<bank>.png`, written by `scripts/thumbnails.mjs` from the
bank's official file (CAU-2216), checked here against what the Apps page takes (a PNG, 640x360, under
250 KB) and uploaded through `PATCH /api/2.0/apps/{name}/thumbnail` (`w.apps.update_app_thumbnail`), the
bytes base64-encoded. The API cannot hand the bytes back to compare, so every `--apply` uploads both again.

A dry run first, always; `--apply` writes; a second `--apply` grants nothing and uploads the
thumbnails again. The companion of
`scripts/setup_acc.py` (CAU-2172), which imports nothing from it: that script makes the catalogs,
the schemas, the secret and Victor's grants; this one adds the app principals after a deploy.

    uv run scripts/setup_acc_apps.py --profile aibi-acc            # dry run
    uv run scripts/setup_acc_apps.py --profile aibi-acc --apply
    uv run scripts/setup_acc_apps.py --profile aibi-acc --apply --secret-privilege MANAGE
"""

from __future__ import annotations

import argparse
import struct
import sys
from base64 import b64encode
from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Any

from databricks.sdk import WorkspaceClient
from databricks.sdk.errors import NotFound
from databricks.sdk.service.apps import AppThumbnail
from databricks.sdk.service.catalog import PermissionsChange, Privilege

BANKS = ("cauchy",)
APP_NAME = "book-desk-{bank}"
CATALOG = "book_desk_{bank}"
SECRET = "anthropic_api_key"
THUMBNAILS = Path(__file__).resolve().parents[1] / "resources" / "thumbnails"
THUMBNAIL_SIZE = (640, 360)
THUMBNAIL_MAX_BYTES = 250 * 1024  # the Apps page: "PNG or JPEG, max 250KB, recommended 640 x 360 px"
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


class SecretPrivilege(StrEnum):
    """`databricks.sdk.service.catalog.Privilege` has no secret member (0.154.0); the API takes the name."""

    READ_SECRET = "READ_SECRET"
    MANAGE = "MANAGE"


@dataclass(frozen=True)
class Grant:
    securable_type: str
    full_name: str
    privileges: tuple[str, ...]


def grants_for(bank: str, secret_privilege: SecretPrivilege) -> list[Grant]:
    catalog = CATALOG.format(bank=bank)
    data_grants = [
        Grant("catalog", catalog, ("USE_CATALOG",)),
        Grant("schema", f"{catalog}.{bank}", ("USE_SCHEMA", "SELECT")),
    ]
    if bank == "cauchy":
        return data_grants
    return [
        *data_grants,
        Grant("schema", f"{catalog}.secrets", ("USE_SCHEMA",)),
        Grant("secret", f"{catalog}.secrets.{SECRET}", (secret_privilege.value,)),
    ]


def thumbnail_of(bank: str, directory: Path = THUMBNAILS) -> bytes:
    """The bank's thumbnail as `scripts/thumbnails.mjs` wrote it, refused unless the Apps page takes it."""
    path = directory / f"{bank}.png"
    data = path.read_bytes()
    if data[:8] != PNG_SIGNATURE:
        raise ValueError(f"{path} is not a PNG")
    size = struct.unpack(">II", data[16:24])
    if size != THUMBNAIL_SIZE:
        raise ValueError(f"{path} is {size[0]}x{size[1]}, not {THUMBNAIL_SIZE[0]}x{THUMBNAIL_SIZE[1]}")
    if len(data) >= THUMBNAIL_MAX_BYTES:
        raise ValueError(f"{path} is {len(data)} bytes, not under {THUMBNAIL_MAX_BYTES}")
    return data


def held_privileges(w: WorkspaceClient, grant: Grant, principal: str) -> set[str]:
    """What the principal holds on the securable now: one REST read, since the typed read drops secret privileges."""
    body: Any = w.api_client.do(
        "GET",
        f"/api/2.1/unity-catalog/permissions/{grant.securable_type}/{grant.full_name}",
        query={"principal": principal},
    )
    held: set[str] = set()
    for assignment in (body or {}).get("privilege_assignments", []) or []:
        if assignment.get("principal") == principal:
            held.update(str(p) for p in assignment.get("privileges", []) or [])
    return held


def _privilege(name: str) -> Privilege | SecretPrivilege:
    try:
        return Privilege(name)
    except ValueError:
        return SecretPrivilege(name)


class Setup:
    """The dry-run gate: every write goes through `write`, which prints and stops unless --apply."""

    def __init__(self, w: WorkspaceClient, apply: bool) -> None:
        self.w = w
        self.apply = apply
        self.changes = 0
        self.in_place = 0
        self.thumbnails = 0

    def principal_of(self, bank: str) -> str:
        name = APP_NAME.format(bank=bank)
        app = self.w.apps.get(name)
        client_id = app.service_principal_client_id
        if not client_id:
            raise NotFound(f"app {name} has no service principal yet")
        return client_id

    def upload_thumbnail(self, bank: str, data: bytes) -> None:
        """Every run lists the upload and every apply makes it: the API cannot return the bytes to compare."""
        name = APP_NAME.format(bank=bank)
        self.thumbnails += 1
        verb = "done   " if self.apply else "would  "
        print(f"  {verb} thumbnail {name}: upload resources/thumbnails/{bank}.png ({len(data)} bytes, 640x360)")
        if self.apply:
            encoded = b64encode(data).decode("ascii")
            self.w.apps.update_app_thumbnail(name, app_thumbnail=AppThumbnail(thumbnail=encoded))

    def ensure_grant(self, grant: Grant, principal: str) -> None:
        held = held_privileges(self.w, grant, principal)
        missing = [p for p in grant.privileges if p not in held]
        if not missing:
            self.in_place += 1
            print(f"  exists  {grant.securable_type} {grant.full_name}: {', '.join(grant.privileges)} to {principal}")
            return
        self.changes += 1
        verb = "done   " if self.apply else "would  "
        print(f"  {verb} {grant.securable_type} {grant.full_name}: grant {', '.join(missing)} to {principal}")
        if self.apply:
            add: list[Any] = [_privilege(p) for p in missing]  # the SDK's type lacks the secret privileges
            self.w.grants.update(
                securable_type=grant.securable_type,
                full_name=grant.full_name,
                changes=[PermissionsChange(principal=principal, add=add)],
            )


def run(
    w: WorkspaceClient,
    banks: Sequence[str],
    secret_privilege: SecretPrivilege,
    apply: bool,
    thumbnails: Path = THUMBNAILS,
) -> int:
    try:
        images = {bank: thumbnail_of(bank, thumbnails) for bank in banks}
    except (OSError, ValueError) as err:
        print(f"thumbnail: {err}: run `node scripts/thumbnails.mjs` (after `npm ci` in src/); nothing done")
        return 3
    setup = Setup(w, apply)
    missing_apps: list[str] = []
    for bank in banks:
        print(f"{APP_NAME.format(bank=bank)}:")
        try:
            principal = setup.principal_of(bank)
        except NotFound as err:
            print(f"  missing  {err}: deploy the bundle first (docs/RUNBOOK.md § Deploy)")
            missing_apps.append(bank)
            continue
        for grant in grants_for(bank, secret_privilege):
            setup.ensure_grant(grant, principal)
        setup.upload_thumbnail(bank, images[bank])
    if missing_apps:
        print(f"{len(missing_apps)} app(s) not deployed; nothing granted for them")
        return 2
    if apply:
        print(f"{setup.changes} changes made, {setup.in_place} in place" if setup.changes else "nothing to do")
    else:
        print(f"{setup.changes} changes to make, {setup.in_place} in place (dry run; add --apply)")
    print(f"{setup.thumbnails} thumbnails {'uploaded' if apply else 'to upload'}")
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Grant the Book Desk apps' service principals their reads on acc and set their thumbnails."
    )
    parser.add_argument("--profile", required=True, help="the Databricks CLI profile of the acc workspace")
    parser.add_argument("--bank", choices=BANKS, action="append", help="one bank only (default: both)")
    parser.add_argument(
        "--secret-privilege",
        choices=[p.value for p in SecretPrivilege],
        default=SecretPrivilege.READ_SECRET.value,
        help="READ_SECRET (default) or MANAGE if the secret GET is gated on it",
    )
    parser.add_argument("--apply", action="store_true", help="write and upload; without it the run only lists")
    args = parser.parse_args(argv)
    w = WorkspaceClient(profile=args.profile)
    return run(w, args.bank or BANKS, SecretPrivilege(args.secret_privilege), args.apply)


if __name__ == "__main__":
    sys.exit(main())
