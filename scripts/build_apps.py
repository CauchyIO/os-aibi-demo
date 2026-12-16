"""
Build each bank's app folder (src/apps/<bank>/) in place before a bundle deploy.

A Databricks app deploys only its own folder (resources/apps.yml points each app at src/apps/<bank>),
so the shared code is packaged into every folder: the engine `src/bookdesk` as a wheel with the
shared queries inside (pyproject.toml), named by a `requirements.txt` that also pins every runtime
dependency at its uv.lock version, and the bank's client, built by Vite against src/ui/ into the
folder's `dist/`. The platform then runs `pip install -r requirements.txt` and the app.yaml command
in the folder; no package.json is there, so no Node step runs on the platform. What is built is
gitignored and named in databricks.yml `sync.include`. Replaces scripts/stage_apps.py (CAU-2158).

Run from the repo root after `npm ci` in src/: `uv run scripts/build_apps.py` (stdlib only);
`--skip-client` when the client was built already (`npm run build` in src/, as CI does).
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Callable, Sequence
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
APPS_DIR = REPO_ROOT / "src" / "apps"
WHEELS = "wheels"
REQUIREMENTS = "requirements.txt"
HEADER = (
    "# Built by scripts/build_apps.py; not in git. The engine's wheel, then every runtime dependency at\n"
    "# its uv.lock version (uv export --frozen --no-dev --no-emit-project).\n"
)

Run = Callable[[Sequence[str], Path], str]


def run(command: Sequence[str], cwd: Path) -> str:
    """Run a command, fail on a non-zero exit, return what it printed."""
    return subprocess.run(list(command), cwd=cwd, check=True, capture_output=True, text=True).stdout


def app_folders(apps_dir: Path = APPS_DIR) -> list[Path]:
    """Every bank folder: the ones with an app.yaml, the manifest the platform starts."""
    return sorted(d for d in apps_dir.iterdir() if (d / "app.yaml").is_file()) if apps_dir.is_dir() else []


def build(root: Path = REPO_ROOT, *, client: bool = True, runner: Run = run) -> list[Path]:
    """Build the client (unless told it is built), the wheel, and each folder's wheels/ and requirements.txt."""
    folders = app_folders(root / "src" / "apps")
    if not folders:
        raise FileNotFoundError(f"no app folder with an app.yaml under {root / 'src' / 'apps'}")
    if client:
        runner(["npm", "run", "build"], root / "src")
    missing = [f.name for f in folders if not (f / "dist" / "index.html").is_file()]
    if missing:
        raise FileNotFoundError(f"src/apps/<bank>/dist/index.html missing for {', '.join(missing)}: build the client")
    locked = runner(
        ["uv", "export", "--frozen", "--no-dev", "--no-emit-project", "--no-hashes", "--no-header", "--no-annotate"],
        root,
    )
    with tempfile.TemporaryDirectory() as tmp:
        runner(["uv", "build", "--wheel", "--out-dir", tmp], root)
        wheels = sorted(Path(tmp).glob("bookdesk-*.whl"))
        if len(wheels) != 1:
            raise FileNotFoundError(f"expected one bookdesk wheel, found {[w.name for w in wheels]}")
        wheel = wheels[0]
        for folder in folders:
            target = folder / WHEELS
            if target.exists():
                shutil.rmtree(target)
            target.mkdir()
            shutil.copy2(wheel, target / wheel.name)
            text = f"{HEADER}./{WHEELS}/{wheel.name}\n{locked.strip()}\n"
            launcher = folder / "launcher-requirements.txt"
            if launcher.is_file():
                text += launcher.read_text(encoding="utf-8")
            (folder / REQUIREMENTS).write_text(text, encoding="utf-8")
    return folders


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument(
        "--skip-client", action="store_true", help="the client is built already (npm run build in src/)"
    )
    args = parser.parse_args(argv)
    try:
        for folder in build(client=not args.skip_client):
            wheel = next((folder / WHEELS).glob("*.whl")).name
            print(f"built {folder.relative_to(REPO_ROOT)}: dist/, {WHEELS}/{wheel}, {REQUIREMENTS}")
    except (FileNotFoundError, subprocess.CalledProcessError) as err:
        detail = getattr(err, "stderr", None) or ""
        print(f"error: {err}{f': {detail.strip()}' if detail else ''}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
