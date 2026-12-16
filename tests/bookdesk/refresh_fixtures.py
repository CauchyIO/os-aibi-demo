"""
Refreshes the fixtures the parity tests read, from the Python modules over the generated DuckDB files,
when a figure moves on purpose (CAU-2180: the data observed at the window end). The TypeScript oracles
that first wrote them (`scripts/parity-oracle.ts` at 9457750, `okr/fixtures/capture_oracle.mjs` at
2167673) are gone with the TypeScript server; the Python modules were held equal to them on the old
data, so from here on the fixtures are the Python output, refreshed only together with the reason.

    uv run python tests/bookdesk/refresh_fixtures.py baselines   # rewrite moved baselines in src/apps/*/okr.yaml
    uv run python tests/bookdesk/refresh_fixtures.py fixtures    # parity/*.json, okr-2026-09.json, baselines.json
    uv run python tests/bookdesk/refresh_fixtures.py resolutions # parity/resolutions.json (CAU-2195)

`baselines` rewrites a key result's `baseline: { value: ... }` only where the recomputed value leaves the
slack `okr/test_baselines.py` allows, so a baseline that did not move keeps the figure its document states.
Then the page's own strings are re-rendered from the refreshed okr-2026-09.json, from the repository root:

    npx --prefix src tsx --tsconfig src/tsconfig.json tests/bookdesk/okr/fixtures/capture_page_figures.mjs \
        tests/bookdesk/okr/fixtures
"""

from __future__ import annotations

import json
import re
import sys
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

from bookdesk.agents import BookDeskAgent
from bookdesk.agents.resolve import latest_resolution_month
from bookdesk.app import create_context
from bookdesk.banks import okr_configs, query_catalog
from bookdesk.config import DATA_OUT_DIR
from bookdesk.data import DuckDbQueryService, default_duckdb_paths
from bookdesk.jsonish import plain
from bookdesk.okr import domain_summaries, evaluate_domain, evaluate_key_result
from bookdesk.okr.compute import shift_month

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = Path(__file__).parent / "fixtures"
OKR_FIXTURES = Path(__file__).parent / "okr" / "fixtures"
RUNS = [
    ("cauchy", "2026-01"),
    ("cauchy", "2026-06"),
    ("cauchy", "2026-09"),
]
REFRESHED = {
    "by": "CAU-2197",
    "date": "2026-10-20",
    "reason": "the 2026 ECB and Fed moves, story events, counterparties and the agents' wording (over CAU-2196)",
}


def _runner(service: DuckDbQueryService, bank: str) -> Callable[[str, dict[str, Any]], list[dict[str, Any]]]:
    def run(key: str, params: dict[str, Any]) -> list[dict[str, Any]]:
        return service.run_query(bank, key, params)

    return run


def _rounded(value: float, unit: str) -> float | int:
    """The baseline as a document states it: whole money and counts, enough decimals for the test's slack."""
    if unit in ("money", "count"):
        return round(value)
    return round(value, {"share": 4, "points": 3, "per_1000": 2, "bps": 1}.get(unit, 3))


def baselines() -> None:
    queries = query_catalog()
    configs = okr_configs(queries)
    service = DuckDbQueryService(default_duckdb_paths(DATA_OUT_DIR), queries)
    try:
        for bank in ("cauchy",):
            path = ROOT / "src" / "apps" / bank / "okr.yaml"
            text = path.read_text(encoding="utf-8")
            for d in configs[bank].domains:
                for k in d.key_results:
                    r = evaluate_key_result(k, k.baseline.as_of, _runner(service, bank))
                    value = r["value"]
                    if value is None:
                        raise SystemExit(f"{bank} {d.domain} {k.key}: no value at {k.baseline.as_of}")
                    if abs(value - k.baseline.value) <= max(abs(k.baseline.value) * 0.002, 0.00005):
                        continue
                    new = _rounded(value, k.unit)
                    # the key result's own block: from its `- key: krN` line to its baseline line
                    block = re.compile(
                        rf"(- domain: {re.escape(d.domain)}\b.*?- key: {re.escape(k.key)}\b.*?"
                        rf"baseline: \{{ value: )([-0-9.e]+)(, as_of: \"{k.baseline.as_of}\" \}})",
                        re.S,
                    )
                    text, hits = block.subn(rf"\g<1>{new}\g<3>", text, count=1)
                    if hits != 1:
                        raise SystemExit(f"{bank} {d.domain} {k.key}: baseline line not found")
                    print(f"{bank} {d.domain} {k.key}: baseline {k.baseline.value} -> {new} ({k.baseline.as_of})")
            path.write_text(text, encoding="utf-8")
    finally:
        service.close()


def _finding(f: Any) -> dict[str, Any]:
    return {
        "title": f.title,
        "severity": f.severity,
        "threadKey": f.thread_key,
        "asOfMonth": f.as_of_month,
        "evidence": [e.model_dump() for e in f.evidence],
        "proposal": f.proposal,
        "explanation": f.explanation,
        "queryKeys": f.query_keys,
        "rowCount": len(f.rows),
        "rows": plain(f.rows),
    }


def fixtures() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        ctx = create_context(state_db=Path(tmp) / "state.duckdb", reports_dir=Path(tmp) / "reports")
        try:
            for profile, month in RUNS:
                out = []
                for agent in ctx.runner.agents_for(profile):
                    result = BookDeskAgent(ctx.runner, agent.key).run(profile, month)
                    out.append(
                        {
                            "agentKey": agent.key,
                            "error": result.error,
                            "findings": [_finding(f) for f in result.findings],
                        }
                    )
                path = FIXTURES / "parity" / f"{profile}-{month}.json"
                path.write_text(json.dumps(out, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
                print(f"wrote {path.relative_to(ROOT)}")
        finally:
            ctx.close()

    queries = query_catalog()
    configs = okr_configs(queries)
    service = DuckDbQueryService(default_duckdb_paths(DATA_OUT_DIR), queries)
    try:
        wire_path = OKR_FIXTURES / "okr-2026-09.json"
        wire = json.loads(wire_path.read_text(encoding="utf-8"))
        wire["meta"]["refreshed"] = REFRESHED
        for bank in ("cauchy",):
            config = configs[bank]
            wire["banks"][bank]["summary"] = plain(domain_summaries(config))
            for d in config.domains:
                wire["banks"][bank]["domains"][d.domain] = plain(
                    evaluate_domain(config, d, "2026-09", _runner(service, bank))
                )
        wire_path.write_text(json.dumps(wire, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
        print(f"wrote {wire_path.relative_to(ROOT)}")

        base_path = OKR_FIXTURES / "baselines.json"
        base = json.loads(base_path.read_text(encoding="utf-8"))
        base["meta"]["refreshed"] = REFRESHED
        for row in base["baselines"]:
            bank = row["bank"]
            k = next(
                k
                for d in configs[bank].domains
                if d.domain == row["domain"]
                for k in d.key_results
                if k.key == row["key"]
            )

            def run(key: str, p: dict[str, Any], bank: str = bank) -> list[dict[str, Any]]:
                return service.run_query(bank, key, p)

            r = evaluate_key_result(k, k.baseline.as_of, run)
            row["baseline"] = {"value": k.baseline.value, "as_of": k.baseline.as_of}
            row["value"], row["status"], row["error"] = r["value"], r["status"], r.get("error")
            if "next" in row:
                n = evaluate_key_result(k, shift_month(k.baseline.as_of, 1), run)
                row["next"] = {"as_of": n["as_of"], "value": n["value"], "status": n["status"]}
        base_path.write_text(json.dumps(base, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
        print(f"wrote {base_path.relative_to(ROOT)}")
    finally:
        service.close()


def story_sequence(runner: Any) -> dict[str, Any]:
    """The story months of each bank run in order on one store: what each run resolved, and the threads
    left open at the end (agent, subject, latest month, severity). `test_resolutions.py` runs the same."""
    resolved: list[dict[str, Any]] = []
    for profile, month in RUNS:
        for agent in runner.agents_for(profile):
            for f in BookDeskAgent(runner, agent.key).run(profile, month).resolved:
                if f.resolution is None:
                    continue
                r = f.resolution.model_dump(by_alias=True, exclude={"resolved_at"})
                resolved.append(
                    {"profile": profile, "agentKey": agent.key, "threadKey": f.thread_key, "raised": f.as_of_month, **r}
                )
    left: dict[str, list[list[Any]]] = {}
    for profile in dict.fromkeys(p for p, _ in RUNS):
        left[profile] = []
        for agent in runner.agents_for(profile):
            threads: dict[str, list[Any]] = {}
            for f in runner.store.for_agent(profile, agent.key):
                threads.setdefault(f.thread_key, []).append(f)
            for key, items in threads.items():
                latest = max(items, key=lambda f: f.as_of_month or "")
                if latest_resolution_month(items) <= (latest.as_of_month or ""):
                    left[profile].append([agent.key, key, latest.as_of_month, latest.severity])
    return {"resolved": resolved, "open": left}


def resolutions() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        ctx = create_context(state_db=Path(tmp) / "state.duckdb", reports_dir=Path(tmp) / "reports")
        try:
            out = {
                "meta": {"refreshed": REFRESHED},
                **story_sequence(ctx.runner),
            }
        finally:
            ctx.close()
    path = FIXTURES / "parity" / "resolutions.json"
    path.write_text(json.dumps(out, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"wrote {path.relative_to(ROOT)}")


if __name__ == "__main__":
    {"baselines": baselines, "fixtures": fixtures, "resolutions": resolutions}[sys.argv[1]]()
