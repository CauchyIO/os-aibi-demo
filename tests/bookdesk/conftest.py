"""Fixtures of the package tests; tests/conftest.py pins the environment (no model, no traces, no workspace)."""

from pathlib import Path

import pytest

# the environment (no model, no traces, no workspace) is pinned by tests/conftest.py

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
def fixtures_dir() -> Path:
    return FIXTURES


@pytest.fixture
def have_data() -> bool:
    """The generated DuckDB files exist (data/out/<bank>.duckdb); end-to-end tests skip otherwise."""
    from bookdesk.config import DATA_OUT_DIR

    return (DATA_OUT_DIR / "cauchy.duckdb").is_file()
