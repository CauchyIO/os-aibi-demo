"""
Records what every key result of every bank evaluates to, the baseline CAU-2251 holds its rewrite to.
Run once, at c32504c (main before CAU-2251), over the generated DuckDB files, from the repository root:

    uv run python tests/bookdesk/okr/record_overview_baseline.py

It writes `tests/fixtures/okr_overview/baseline-c32504c.json`: per bank, per as-of month (2026-09, the
window's end; 2026-06, the baseline month every key result names) and per domain, how many times the
evaluation ran a saved query and, per key result, its value, series, judged months, status and error.
`test_overview_runs.py` compares today's evaluation with it. Do not run it again after CAU-2251: the
point of the file is that it was written by the code before the change.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

from bookdesk.banks import okr_configs, query_catalog
from bookdesk.config import DATA_OUT_DIR
from bookdesk.data import DuckDbQueryService, default_duckdb_paths
from bookdesk.jsonish import plain
from bookdesk.okr import evaluate_domain

ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "tests" / "fixtures" / "okr_overview" / "baseline-c32504c.json"
AS_OF = ["2026-09", "2026-06"]
KEPT = ("key", "value", "series", "judged", "status", "error")


def main() -> None:
    commit = subprocess.run(
        ["git", "rev-parse", "--short=7", "HEAD"], cwd=ROOT, capture_output=True, text=True, check=True
    ).stdout.strip()
    queries = query_catalog()
    configs = okr_configs(queries)
    service = DuckDbQueryService(default_duckdb_paths(DATA_OUT_DIR), queries)
    banks: dict[str, Any] = {}
    try:
        for bank, config in configs.items():
            banks[bank] = {}
            for as_of in AS_OF:
                domains: dict[str, Any] = {}
                for d in config.domains:
                    runs: list[str] = []

                    def run(key: str, p: dict[str, Any], bank: str = bank, runs: list[str] = runs) -> Any:
                        runs.append(key)
                        return service.run_query(bank, key, p)

                    result = plain(evaluate_domain(config, d, as_of, run))
                    domains[d.domain] = {
                        "runs": len(runs),
                        "key_results": [{k: kr[k] for k in KEPT if k in kr} for kr in result["key_results"]],
                    }
                banks[bank][as_of] = domains
    finally:
        service.close()
    OUT.parent.mkdir(parents=True, exist_ok=True)
    meta = {"commit": commit, "by": "CAU-2251", "as_of": AS_OF, "data": "data/out/<bank>.duckdb"}
    OUT.write_text(json.dumps({"meta": meta, "banks": banks}, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"wrote {OUT.relative_to(ROOT)} at {commit}")
    for bank, by_month in banks.items():
        for as_of, domains in by_month.items():
            per = {d: v["runs"] for d, v in domains.items()}
            print(bank, as_of, sum(per.values()), per)


if __name__ == "__main__":
    main()
