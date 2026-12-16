"""Puts ``scripts/`` on ``sys.path`` so the tests import ``setup_acc`` and ``publish_data`` in either
import mode (the repo root has no pytest config, so the documented command runs in ``prepend`` mode;
``src/bankgen/pyproject.toml`` sets ``importlib``); the scripts are PEP 723 files, not a package, until the
Python port folds them in (CAU-2165).

``--profile`` and ``--warehouse`` are for the integration tests (the dialect check of CAU-2160): a run
without ``--profile`` skips every test marked ``integration``, so the unit command never touches a
workspace."""

import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1]
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption("--profile", default=None, help="Databricks CLI profile for the integration tests; never guessed")
    parser.addoption("--warehouse", default=None, help="serverless SQL warehouse id or name (default: as the script)")


def pytest_configure(config: pytest.Config) -> None:
    """The markers `src/bankgen/pyproject.toml` registers, for a run without that config."""
    config.addinivalue_line("markers", "unit: fast, deterministic, no network, no files outside tmp_path")
    config.addinivalue_line("markers", "integration: needs a workspace; run by hand with --profile")


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    if config.getoption("--profile"):
        return
    skip = pytest.mark.skip(reason="integration test: pass --profile <PROFILE> to run it against a workspace")
    for item in items:
        if "integration" in item.keywords:
            item.add_marker(skip)
