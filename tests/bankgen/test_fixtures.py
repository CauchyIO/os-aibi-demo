from __future__ import annotations

import json
from pathlib import Path

import pytest

from bankgen.context import Context
from bankgen.fixtures import QUERIES, export_fixtures

pytestmark = pytest.mark.unit


def test_fixtures_export_one_json_and_sql_per_query(
    generated: tuple[str, Context, Path], out_root: Path, tmp_path: Path
) -> None:
    key, _, _ = generated
    n = export_fixtures(key, out_root, dest=tmp_path)
    assert n == len(QUERIES["common"]) + len(QUERIES[key])
    for f in tmp_path.glob("*.json"):
        assert isinstance(json.loads(f.read_text()), list)
        assert f.with_suffix(".sql").exists()
