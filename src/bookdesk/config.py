"""
Where things live. Run from a checkout, every path is relative to the repo root; installed as the
wheel in a bank's app folder (`scripts/build_apps.py`), relative to the folder the platform starts in.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from pathlib import Path

PACKAGE_DIR = Path(__file__).resolve().parent
# src/bookdesk -> the repo root, when the package runs from a checkout (the laptop, the tests, a job's synced files)
REPO_ROOT = PACKAGE_DIR.parents[1]
APPS_DIR = REPO_ROOT / "src" / "apps"
FROM_CHECKOUT = APPS_DIR.is_dir()
# the wheel runs in the bank's app folder, which the platform starts the command in
BASE_DIR = REPO_ROOT if FROM_CHECKOUT else Path.cwd()


def load_dotenv(path: Path) -> None:
    """Read KEY=value lines into the environment; variables already set win. No value is ever logged."""
    if not path.is_file():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip("'\"")
        if key and key not in os.environ:
            os.environ[key] = value


# .env (gitignored) carries the developer's keys; without it the app runs without a model.
load_dotenv(BASE_DIR / ".env")


def app_dirs(env: Mapping[str, str] | None = None, cwd: Path | None = None) -> list[Path]:
    """
    The bank app folders this process serves, each holding the bank's declaration (`profile.json`
    and what sits beside it). `BOOKDESK_APP_DIR` names one; a process started inside an app folder
    (a deployed app, `databricks apps run-local`) serves that one; from a checkout every folder under
    `src/apps/` is served (the laptop's one API for both clients, the tests, the jobs).
    """
    e = os.environ if env is None else env
    explicit = e.get("BOOKDESK_APP_DIR")
    if explicit:
        return [Path(explicit).resolve()]
    here = Path.cwd() if cwd is None else cwd
    if (here / "profile.json").is_file():
        return [here.resolve()]
    if not APPS_DIR.is_dir():
        return []
    return sorted((d for d in APPS_DIR.iterdir() if (d / "profile.json").is_file()), key=lambda d: d.name)


APP_DIRS = app_dirs()
# The queries every bank shares: inside the wheel when installed, config/queries/ in a checkout.
QUERIES_DIR = PACKAGE_DIR / "queries" if (PACKAGE_DIR / "queries").is_dir() else REPO_ROOT / "config" / "queries"
DATA_OUT_DIR = Path(os.environ.get("BANK_DATA_DIR") or BASE_DIR / "data" / "out")
REPORTS_DIR = Path(os.environ.get("REPORTS_DIR") or DATA_OUT_DIR / "reports")
APP_STATE_DB = Path(os.environ.get("APP_STATE_DB") or DATA_OUT_DIR / "app-state.duckdb")
# Databricks Apps route traffic to DATABRICKS_APP_PORT; locally the client proxies to 8000.
PORT = int(os.environ.get("DATABRICKS_APP_PORT") or os.environ.get("PORT") or 8000)
