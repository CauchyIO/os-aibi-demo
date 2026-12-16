"""
AC2 of CAU-2165: the Python agents produce the same findings as the TypeScript runner on the same
DuckDB files. The fixtures under fixtures/parity/ are the TypeScript runner's output for the six
story months, written at 9457750 by `scripts/parity-oracle.ts` with MODEL_PROVIDER=none, before
the server was removed. CAU-2180 moved the data on purpose (the book observed at the window end) and
reworded four finding templates, so the fixtures were refreshed from the Python runner, which had been
held equal to the TypeScript one on the old data, by `tests/bookdesk/refresh_fixtures.py fixtures`.
CAU-2187 then made `outflow_customers` list every bank a mover paid (`moved_to`) and count them
(`banks_moved_to`), and the explanation's sentence on the banks counts every mover per bank. CAU-2189 filtered
it to the finding's product, ranked it by the balance kept, added the relationship owner, and the finding now
carries every mover (the Cauchy January 2026 savings finding: 1,024 rows) and routes them in its proposal; after the
reviews it counts what they kept once per account and names the partner kind (`owner_kind`).
Skipped when the generated data is absent.
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

import pytest

from bookdesk.agents import BookDeskAgent
from bookdesk.app import create_context

pytestmark = pytest.mark.unit

RUNS = [
    ("cauchy", "2026-01"),
    ("cauchy", "2026-06"),
    ("cauchy", "2026-09"),
]


def same(a: Any, b: Any) -> bool:
    """Equal as JSON values; an integral double and an integer are the same number."""
    if isinstance(a, bool) or isinstance(b, bool):
        return a is b
    if isinstance(a, int | float) and isinstance(b, int | float):
        return math.isclose(float(a), float(b), rel_tol=1e-9, abs_tol=1e-9)
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(same(a[k], b[k]) for k in a)
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(same(x, y) for x, y in zip(a, b, strict=True))
    return bool(a == b)


TIED_ROWS = {"primary_bank_watch"}


def sorted_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return sorted(rows, key=lambda r: json.dumps(r, sort_keys=True, default=str))


@pytest.mark.parametrize(("profile", "month"), RUNS)
def test_python_agents_match_the_typescript_runner(
    profile: str, month: str, fixtures_dir: Path, tmp_path: Path, have_data: bool
) -> None:
    if not have_data:
        pytest.skip("no generated data under data/out")
    expected = json.loads((fixtures_dir / "parity" / f"{profile}-{month}.json").read_text())
    ctx = create_context(state_db=tmp_path / "state.duckdb", reports_dir=tmp_path / "reports")
    try:
        agents = ctx.runner.agents_for(profile)
        assert [a.key for a in agents] == [e["agentKey"] for e in expected]
        for agent, oracle in zip(agents, expected, strict=True):
            result = BookDeskAgent(ctx.runner, agent.key).run(profile, month)
            assert result.error == oracle["error"], agent.key
            assert len(result.findings) == len(oracle["findings"]), agent.key
            for got, want in zip(result.findings, oracle["findings"], strict=True):
                where = f"{profile} {month} {agent.key}"
                assert got.title == want["title"], where
                assert got.severity == want["severity"], where
                assert got.thread_key == want["threadKey"], where
                assert got.as_of_month == want["asOfMonth"], where
                assert [e.model_dump() for e in got.evidence] == want["evidence"], where
                assert got.proposal == want["proposal"], where
                assert got.explanation == want["explanation"], where
                assert got.query_keys == want["queryKeys"], where
                assert len(got.rows) == want["rowCount"], where
                if agent.key in TIED_ROWS:
                    # `candidates_by_partner` orders on a tied column with LIMIT 10: two runs of the TypeScript
                    # runner itself return different rows there (2026-10-19), so only the shape is compared
                    assert [set(r) for r in got.rows] == [set(r) for r in want["rows"]], where
                else:
                    assert same(sorted_rows(got.rows), sorted_rows(want["rows"])), f"{where}: rows differ"
                assert got.authored_by == "rules"
    finally:
        ctx.close()
