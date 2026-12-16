"""
scripts/setup_acc_apps.py over a fake workspace: the app principals are looked up, the grants are
listed before they are made, a dry run writes nothing, an apply writes once and a second apply
has nothing to do, and a missing app stops the run with the runbook pointer. The thumbnails
(CAU-2216): listed on a dry run, uploaded base64-encoded on every apply, refused before anything is
read or written when a file is missing or not what the Apps page takes.

Run: uv run --no-project --with pytest --with databricks-sdk==0.154.0 pytest scripts/tests/test_setup_acc_apps.py
"""

from __future__ import annotations

import base64
import struct
import sys
import zlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest
from databricks.sdk.errors import NotFound

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # scripts/, so the script imports as a module
import setup_acc_apps as script

pytestmark = pytest.mark.unit


@dataclass
class _App:
    service_principal_client_id: str | None


class _Apps:
    def __init__(self, apps: dict[str, _App]) -> None:
        self._apps = apps
        self.reads = 0
        self.thumbnails: list[tuple[str, str]] = []

    def get(self, name: str) -> _App:
        self.reads += 1
        if name not in self._apps:
            raise NotFound(f"App {name} does not exist")
        return self._apps[name]

    def update_app_thumbnail(self, name: str, app_thumbnail: Any) -> None:
        self.thumbnails.append((name, app_thumbnail.thumbnail))


class _ApiClient:
    def __init__(self, world: _World) -> None:
        self.world = world
        self.reads: list[str] = []

    def do(self, method: str, path: str, query: dict[str, str] | None = None) -> dict[str, Any]:
        assert method == "GET" and query and "principal" in query
        self.reads.append(path)
        key = path.removeprefix("/api/2.1/unity-catalog/permissions/")
        held = self.world.grants.get((key, query["principal"]), set())
        return (
            {"privilege_assignments": [{"principal": query["principal"], "privileges": sorted(held)}]} if held else {}
        )


class _Grants:
    def __init__(self, world: _World) -> None:
        self.world = world
        self.updates: list[tuple[str, str, str, list[str]]] = []

    def update(self, securable_type: str, full_name: str, changes: list[Any]) -> None:
        for change in changes:
            names = [p.value for p in change.add]
            self.updates.append((securable_type, full_name, change.principal, names))
            self.world.grants.setdefault((f"{securable_type}/{full_name}", change.principal), set()).update(names)


@dataclass
class _World:
    apps: dict[str, _App]
    grants: dict[tuple[str, str], set[str]] = field(default_factory=dict)


class _Workspace:
    def __init__(self, world: _World) -> None:
        self.apps = _Apps(world.apps)
        self.api_client = _ApiClient(world)
        self.grants = _Grants(world)


def _world() -> _World:
    return _World(apps={"book-desk-cauchy": _App("sp-cauchy")})


def test_a_dry_run_lists_every_grant_and_writes_nothing(capsys: pytest.CaptureFixture[str]) -> None:
    w = _Workspace(_world())
    assert script.run(w, script.BANKS, script.SecretPrivilege.READ_SECRET, apply=False) == 0  # type: ignore[arg-type]
    out = capsys.readouterr().out
    assert out.count("would") == 3 and w.grants.updates == [] and w.apps.thumbnails == []
    assert "schema book_desk_cauchy.cauchy: grant USE_SCHEMA, SELECT to sp-cauchy" in out
    assert "secret" not in out  # the app calls the model through Unity Gateway: no key to read
    assert "2 changes to make, 0 in place (dry run; add --apply)" in out
    assert "would   thumbnail book-desk-cauchy: upload resources/thumbnails/cauchy.png (" in out
    assert "1 thumbnails to upload" in out


def test_an_apply_grants_once_and_a_second_apply_has_nothing_to_do(capsys: pytest.CaptureFixture[str]) -> None:
    w = _Workspace(_world())
    assert script.run(w, script.BANKS, script.SecretPrivilege.READ_SECRET, apply=True) == 0  # type: ignore[arg-type]
    assert len(w.grants.updates) == 2
    assert ("catalog", "book_desk_cauchy", "sp-cauchy", ["USE_CATALOG"]) in w.grants.updates
    assert "2 changes made, 0 in place" in capsys.readouterr().out
    assert script.run(w, script.BANKS, script.SecretPrivilege.READ_SECRET, apply=True) == 0  # type: ignore[arg-type]
    out = capsys.readouterr().out
    assert len(w.grants.updates) == 2 and out.count("exists") == 2 and "nothing to do" in out
    assert "1 thumbnails uploaded" in out and len(w.apps.thumbnails) == 2  # every apply uploads them again


def test_only_the_missing_privileges_are_added() -> None:
    world = _world()
    world.grants[("schema/book_desk_cauchy.cauchy", "sp-cauchy")] = {"USE_SCHEMA"}
    w = _Workspace(world)
    assert script.run(w, ["cauchy"], script.SecretPrivilege.MANAGE, apply=True) == 0  # type: ignore[arg-type]
    assert ("schema", "book_desk_cauchy.cauchy", "sp-cauchy", ["SELECT"]) in w.grants.updates
    assert all(update[2] == "sp-cauchy" for update in w.grants.updates) and len(w.grants.updates) == 2


def test_a_missing_app_stops_with_the_runbook_pointer(capsys: pytest.CaptureFixture[str]) -> None:
    w = _Workspace(_World(apps={"book-desk-cauchy": _App(None)}))
    assert script.run(w, script.BANKS, script.SecretPrivilege.READ_SECRET, apply=True) == 2  # type: ignore[arg-type]
    out = capsys.readouterr().out
    assert "has no service principal yet" in out and "RUNBOOK.md" in out
    assert w.grants.updates == [] and "1 app(s) not deployed" in out
    gone = _Workspace(_World(apps={}))
    assert script.run(gone, script.BANKS, script.SecretPrivilege.READ_SECRET, apply=True) == 2  # type: ignore[arg-type]
    assert "does not exist" in capsys.readouterr().out


def test_the_grant_list_is_what_the_issue_names() -> None:
    grants = script.grants_for("cauchy", script.SecretPrivilege.READ_SECRET)
    assert [(g.securable_type, g.full_name, g.privileges) for g in grants] == [
        ("catalog", "book_desk_cauchy", ("USE_CATALOG",)),
        ("schema", "book_desk_cauchy.cauchy", ("USE_SCHEMA", "SELECT")),
    ]
    assert script._privilege("USE_CATALOG").value == "USE_CATALOG"
    assert script._privilege("READ_SECRET") is script.SecretPrivilege.READ_SECRET


def test_an_apply_uploads_each_committed_thumbnail_base64_encoded() -> None:
    w = _Workspace(_world())
    assert script.run(w, script.BANKS, script.SecretPrivilege.READ_SECRET, apply=True) == 0  # type: ignore[arg-type]
    assert [name for name, _ in w.apps.thumbnails] == ["book-desk-cauchy"]
    for name, encoded in w.apps.thumbnails:
        bank = name.removeprefix("book-desk-")
        assert base64.b64decode(encoded, validate=True) == (script.THUMBNAILS / f"{bank}.png").read_bytes()


def _png(width: int, height: int, padding: int = 0) -> bytes:
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    chunk = struct.pack(">I", len(ihdr)) + b"IHDR" + ihdr + struct.pack(">I", zlib.crc32(b"IHDR" + ihdr))
    return script.PNG_SIGNATURE + chunk + b"\0" * padding


@pytest.mark.parametrize(
    ("content", "reason"),
    [
        (None, "No such file"),
        (b"GIF89a" + b"\0" * 40, "is not a PNG"),
        (_png(1280, 720), "is 1280x720, not 640x360"),
        (_png(640, 360, padding=250 * 1024), "not under 256000"),
    ],
)
def test_a_thumbnail_the_apps_page_would_refuse_stops_the_run_first(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], content: bytes | None, reason: str
) -> None:
    if content is not None:
        (tmp_path / "cauchy.png").write_bytes(content)
    w = _Workspace(_world())
    assert script.run(w, script.BANKS, script.SecretPrivilege.READ_SECRET, apply=True, thumbnails=tmp_path) == 3  # type: ignore[arg-type]
    out = capsys.readouterr().out
    assert reason in out and "node scripts/thumbnails.mjs" in out
    assert w.apps.reads == 0 and w.grants.updates == [] and w.apps.thumbnails == []
