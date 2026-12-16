"""scripts/build_apps.py over a fake repository: each app folder gets the wheel and a requirements.txt naming it."""

from __future__ import annotations

import sys
from collections.abc import Sequence
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # scripts/, so the script imports as a module
import build_apps

pytestmark = pytest.mark.unit

LOCKED = "fastapi==0.136.3\npydantic==2.13.3\n"


def _repo(root: Path, banks: tuple[str, ...] = ("cauchy",), built: tuple[str, ...] = ("cauchy",)) -> Path:
    for bank in banks:
        folder = root / "src" / "apps" / bank
        folder.mkdir(parents=True)
        (folder / "app.yaml").write_text("command: [python, -m, bookdesk]\n")
        if bank in built:
            (folder / "dist").mkdir()
            (folder / "dist" / "index.html").write_text(f"<html>{bank}</html>")
    (root / "src" / "apps" / "not-an-app").mkdir()  # no app.yaml: not built
    return root


class FakeRunner:
    """Records the commands and plays npm, uv export and uv build."""

    def __init__(self) -> None:
        self.commands: list[list[str]] = []

    def __call__(self, command: Sequence[str], cwd: Path) -> str:
        self.commands.append(list(command))
        if command[:2] == ["uv", "export"]:
            return LOCKED
        if command[:2] == ["uv", "build"]:
            out = Path(command[command.index("--out-dir") + 1])
            (out / "bookdesk-0.1.0-py3-none-any.whl").write_bytes(b"PK")
        return ""


def test_each_app_folder_gets_the_wheel_and_a_requirements_file_naming_it(tmp_path: Path) -> None:
    root = _repo(tmp_path)
    runner = FakeRunner()
    folders = build_apps.build(root, runner=runner)
    assert [f.name for f in folders] == ["cauchy"]
    assert runner.commands[0] == ["npm", "run", "build"]
    assert runner.commands[-1][:3] == ["uv", "build", "--wheel"]
    for folder in folders:
        assert (folder / "wheels" / "bookdesk-0.1.0-py3-none-any.whl").read_bytes() == b"PK"
        lines = [line for line in (folder / "requirements.txt").read_text().splitlines() if not line.startswith("#")]
        assert lines == ["./wheels/bookdesk-0.1.0-py3-none-any.whl", "fastapi==0.136.3", "pydantic==2.13.3"]
    assert not (root / "src" / "apps" / "not-an-app" / "requirements.txt").exists()


def test_rebuilds_from_a_clean_wheels_folder_and_refuses_without_a_client_build(tmp_path: Path) -> None:
    root = _repo(tmp_path)
    build_apps.build(root, client=False, runner=FakeRunner())
    stale = root / "src" / "apps" / "cauchy" / "wheels" / "bookdesk-0.0.9-py3-none-any.whl"
    stale.write_bytes(b"old")
    runner = FakeRunner()
    build_apps.build(root, client=False, runner=runner)
    assert not stale.exists()
    assert ["npm", "run", "build"] not in runner.commands  # --skip-client
    root2 = _repo(tmp_path / "two", banks=("cauchy", "other"), built=("cauchy",))
    with pytest.raises(FileNotFoundError, match="other"):
        build_apps.build(root2, client=False, runner=FakeRunner())
    assert not (root2 / "src" / "apps" / "cauchy" / "requirements.txt").exists()


def test_no_app_folder_is_an_error(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError, match="no app folder"):
        build_apps.build(tmp_path, runner=FakeRunner())
