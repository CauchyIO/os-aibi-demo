"""
The offline comparison of CAU-2218: CAU-2210's twelve recorded questions (`tests/fixtures/dashboard_team/routing/`)
through both answerers on acc, the app's own Ask and Genie One, with the engine's own comparison
(bookdesk/genie/compare.py), and one Markdown table per run into `docs/research/genie-vs-ask.md`.

Per question: the expected figure from the local DuckDB file (one of the bank's saved queries, reduced as
`scripts/genie_vs_ask.yaml` says), whether each answer holds it (in its rows or its summary, within 1%; a share
also as a percentage), each answer's time, its number guard and its catalog check, and Genie One's status.
The mode (the bank's preamble, or the question alone with `--no-preamble`) is recorded with the date.

Run from the repo root after the deploy, as the profile's user (the session's step, never a test):

    uv run scripts/genie_vs_ask.py --profile aibi-acc [--bank cauchy] [--no-preamble] [--deadline 300]

It reads the data on the bank's warehouse as that user and asks Genie One as that user: each Genie One question
opens a conversation and runs warehouse queries; the app's Ask calls the model named by `.env` (none: the
curated answers). It writes the output file and nothing else; the token goes into the Authorization header only.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import re
import sys
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
ROUTING = REPO_ROOT / "tests" / "fixtures" / "dashboard_team" / "routing"
FIGURES = Path(__file__).resolve().parent / "genie_vs_ask.yaml"
OUT = REPO_ROOT / "docs" / "research" / "genie-vs-ask.md"
WAREHOUSE_NAME = "_XXS_SQL_WAREHOUSE"  # databricks.yml `var.warehouse_id`
TOLERANCE = 0.01
_NUMBER = re.compile(r"(\d[\d.,\u00a0]*\d|\d)\s*(%|billion|bn|mld|million|mln|m\b|thousand|k\b)?", re.IGNORECASE)
_SCALE = {"billion": 1e9, "bn": 1e9, "mld": 1e9, "million": 1e6, "mln": 1e6, "m": 1e6, "thousand": 1e3, "k": 1e3}


@dataclass(frozen=True)
class Question:
    name: str
    bank: str
    question: str


@dataclass(frozen=True)
class Expected:
    value: float
    label: str | None
    says: str


def load_questions(folder: Path = ROUTING) -> list[Question]:
    """CAU-2210's recorded questions, in file order."""
    out = []
    for path in sorted(folder.glob("*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        out.append(Question(path.stem, str(data["bank"]), str(data["question"])))
    return out


def load_figures(path: Path = FIGURES) -> dict[str, dict[str, Any]]:
    figures: dict[str, dict[str, Any]] = yaml.safe_load(path.read_text(encoding="utf-8"))["figures"]
    return figures


def _matches(value: object, wanted: object) -> bool:
    if isinstance(wanted, dict) and "prefix" in wanted:
        return str(value).startswith(str(wanted["prefix"]))
    if isinstance(wanted, list):
        return str(value) in {str(w) for w in wanted}
    return str(value) == str(wanted)


def reduce_rows(rows: Sequence[Mapping[str, Any]], spec: Mapping[str, Any]) -> tuple[float, str | None]:
    """The figure a spec names, from a saved query's rows: filter, then sum or ratio, per group when asked."""
    kept = [r for r in rows if all(_matches(r.get(k), v) for k, v in (spec.get("where") or {}).items())]
    if not kept:
        raise ValueError(f"no row is left after {spec.get('where')}")

    def figure(group: Sequence[Mapping[str, Any]]) -> float:
        if "ratio" in spec:
            num, den = spec["ratio"]
            total = sum(float(r.get(den) or 0) for r in group)
            return sum(float(r.get(num) or 0) for r in group) / total if total else 0.0
        return sum(float(r.get(spec["sum"]) or 0) for r in group)

    if "group_by" not in spec:
        return figure(kept), None
    groups: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
    for r in kept:
        groups[str(r.get(spec["group_by"]))].append(r)
    label, value = max(((k, figure(g)) for k, g in groups.items()), key=lambda kv: kv[1])
    return value, label


def numbers_in(text: str) -> list[float]:
    """Every number of a text read both ways (1,234.5 and 1.234,5), scaled by million, bn, k and the like."""
    out: list[float] = []
    for raw, unit in _NUMBER.findall(text.replace("\u202f", "\u00a0")):
        scale = _SCALE.get(unit.lower().rstrip("."), 1.0) if unit and unit != "%" else 1.0
        compact = raw.replace("\u00a0", "")
        for thousands, decimal in ((",", "."), (".", ",")):
            candidate = compact.replace(thousands, "").replace(decimal, ".")
            try:
                out.append(float(candidate) * scale)
            except ValueError:
                continue
    return out


def _close(a: float, b: float, tolerance: float) -> bool:
    if b == 0:
        return a == 0
    return abs(a - b) <= abs(b) * tolerance


def figure_found(
    expected: float, rows: Sequence[Mapping[str, Any]], summary: str, tolerance: float = TOLERANCE
) -> bool:
    """The expected figure is in a numeric cell or in the summary, within the tolerance; a share also as percent."""
    targets = [expected] + ([expected * 100] if 0 < abs(expected) < 1 else [])
    cells: list[float] = []
    for row in rows:
        for value in row.values():
            if isinstance(value, bool):
                continue
            if isinstance(value, int | float):
                cells.append(float(value))
            elif isinstance(value, str):
                with contextlib.suppress(ValueError):
                    cells.append(float(value))
    found = cells + numbers_in(summary)
    return any(_close(n, t, tolerance) for n in found for t in targets)


def settled(comparison: Any, compared: Any, timeout: float) -> Any:
    """The compared answer with Genie One's side as it ended: the app returns it running and goes on in the
    background (bookdesk/genie/answers.py); the script waits for it, up to `timeout` seconds."""
    side = comparison.answers.wait(compared.comparison.genie_answer_id, timeout)
    if side is None:
        raise TimeoutError(f"Genie One's side did not end within {timeout:g} s")
    return compared.model_copy(update={"comparison": compared.comparison.model_copy(update={"genie": side})})


def _side_cells(side: Any, expected: float) -> list[str]:
    found = "yes" if side.status == "answered" and figure_found(expected, side.rows, side.summary) else "no"
    if side.number_guard is None or side.catalog_check is None:
        return [side.status, found, f"{side.seconds:.1f}", "n/a", "n/a"]
    guard = "pass" if side.number_guard.passed else f"fail ({', '.join(side.number_guard.invented[:3])})"
    catalog = side.catalog_check.status
    if side.catalog_check.outside:
        catalog += f" ({', '.join(side.catalog_check.outside)})"
    return [side.status, found, f"{side.seconds:.1f}", guard, catalog]


def render(rows: Sequence[tuple[Question, Expected, Any]], meta: Mapping[str, str]) -> str:
    """One run as Markdown: the conditions, the table, then each answer's summary and Genie One's reasons."""
    lines = [f"## Run of {meta['date']} ({meta['mode']})", ""]
    lines += [f"- {key}: {value}" for key, value in meta.items() if key not in ("date", "mode")]
    lines += [
        "",
        "| # | Bank | Question | Expected (DuckDB) | Book Desk | found | s | guard | catalog "
        "| Genie One | found | s | guard | catalog |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    totals = {"book_desk": 0, "genie": 0}
    for i, (q, expected, compared) in enumerate(rows, start=1):
        ours = _side_cells(compared.comparison.book_desk, expected.value)
        genie = _side_cells(compared.comparison.genie, expected.value)
        totals["book_desk"] += ours[1] == "yes"
        totals["genie"] += genie[1] == "yes"
        figure = f"{expected.value:,.4g}" if abs(expected.value) < 1 else f"{expected.value:,.0f}"
        label = f" ({expected.label})" if expected.label else ""
        lines.append(" | ".join([f"| {i}", q.bank, q.question, f"{figure}{label}", *ours, *genie]) + " |")
    lines += [
        "",
        f"Expected figure found: Book Desk {totals['book_desk']} of {len(rows)}, "
        f"Genie One {totals['genie']} of {len(rows)}.",
        "",
    ]
    lines += ["### The answers", ""]
    for i, (q, expected, compared) in enumerate(rows, start=1):
        lines.append(f"{i}. **{q.question}** ({q.bank}; expected: {expected.says})")
        for name, side in (("Book Desk", compared.comparison.book_desk), ("Genie One", compared.comparison.genie)):
            text = " ".join(side.summary.split())[:400] or "(no summary)"
            reason = f" Reason: {side.reason}" if side.reason else ""
            lines.append(f"   - {name}: {text}{reason}")
    return "\n".join(lines) + "\n"


def write(out: Path, section: str) -> None:
    """Append the run under the file's heading (a new file gets one)."""
    head = (
        "# Genie One beside the Book Desk's Ask\n\n"
        "The offline comparison of CAU-2218, written by `scripts/genie_vs_ask.py`: CAU-2210's twelve recorded "
        "questions through both answerers on acc, each against its expected figure from DuckDB "
        "(`scripts/genie_vs_ask.yaml`). Newest run last.\n\n"
    )
    existing = out.read_text(encoding="utf-8") if out.is_file() else head
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(existing.rstrip("\n") + "\n\n" + section, encoding="utf-8")


def main(argv: Sequence[str] | None = None) -> int:  # pragma: no cover - the session's run on acc
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--profile", required=True, help="the Databricks CLI profile; on acc aibi-acc")
    parser.add_argument("--bank", choices=["cauchy"], help="one bank only; every bank by default")
    parser.add_argument("--no-preamble", action="store_true", help="ask Genie One the question alone")
    parser.add_argument("--deadline", type=float, default=300.0, help="seconds per Genie One turn (default 300)")
    parser.add_argument("--warehouse", help=f"the warehouse id; else the one named {WAREHOUSE_NAME}")
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args(argv)

    import os

    from databricks.sdk import WorkspaceClient

    from bookdesk.app import warehouse_locations
    from bookdesk.banks import banks, query_catalog
    from bookdesk.config import DATA_OUT_DIR
    from bookdesk.data import DuckDbQueryService, WarehouseQueryService, default_duckdb_paths, user_token
    from bookdesk.genie import CuratedGenie, ModelGenie, effective_settings
    from bookdesk.genie.compare import AskComparison
    from bookdesk.genie.genie_one import GenieOneClient, genie_one_url
    from bookdesk.model import create_model_service

    os.environ.setdefault("BOOKDESK_TRACING", "off")
    w = WorkspaceClient(profile=args.profile)
    token = w.config.authenticate().get("Authorization", "").removeprefix("Bearer ")
    warehouse = args.warehouse or next(x.id for x in w.warehouses.list() if x.name == WAREHOUSE_NAME and x.id)
    served = banks()
    queries = query_catalog()
    catalogs, schemas = warehouse_locations(os.environ)
    service = WarehouseQueryService(warehouse, catalogs, queries, schemas, client=w)
    model = create_model_service()
    ask = ModelGenie(service, model, CuratedGenie(service, {k: b.questions for k, b in served.items()}))
    settings = {
        k: effective_settings(
            b.genie_one, {"GENIE_ONE_COMPARE": "on", "GENIE_ONE_PREAMBLE": "off" if args.no_preamble else "on"}
        )
        for k, b in served.items()
    }
    client = GenieOneClient(genie_one_url(w.config.host or ""), warehouse_id=warehouse, deadline_s=args.deadline)
    comparison = AskComparison(ask, client, settings, catalogs)
    duckdb = DuckDbQueryService(default_duckdb_paths(DATA_OUT_DIR), queries)
    figures = load_figures()
    results = []
    reset = user_token.set(token)
    try:
        for q in load_questions():
            if args.bank and q.bank != args.bank:
                continue
            spec = figures[q.name]
            value, label = reduce_rows(duckdb.run_query(q.bank, spec["query"], spec.get("parameters") or {}), spec)
            print(f"{q.name}: expected {value:,.4g}; asking both", file=sys.stderr)
            compared = settled(comparison, comparison.ask(q.bank, q.question), args.deadline + 60)
            results.append((q, Expected(value, label, str(spec["says"])), compared))
    finally:
        user_token.reset(reset)
    mode = "no preamble" if args.no_preamble else "preamble"
    meta = {
        "date": datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC"),
        "mode": mode,
        "workspace": f"{w.config.host} (profile {args.profile}), warehouse {warehouse}",
        "Book Desk": f"the engine's Ask run from this laptop on the warehouse above ({model.provider} {model.model})",
        "Genie One": "Unity Gateway's MCP server on the workspace above, as the profile's user",
        "Genie One deadline": f"{args.deadline:g} s per question",
    }
    write(args.out, render(results, meta))
    print(f"wrote {args.out}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
