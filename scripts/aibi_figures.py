"""
The figure-match table of CAU-2183: every counter of each bank's AI/BI dashboard, computed two ways.

- **Dashboard**: as the dashboard computes it, from the built `dashboard.lvdash.json`: the counter's
  dataset SQL, its widget filters and its field expression (a `MEASURE()` replaced by the dataset's
  measure), run as one statement.
- **App**: as the app's page computes it: the counter's saved query run through the app's own query
  service with the parameters the page passes, then reduced in Python by the counter's `app` block
  in `src/apps/<bank>/aibi/dashboard.yaml` (equality, `ne`, `gt`, `prefix` and `not_prefix` filters;
  `sum`, `min`, `max`, `count` or `ratio`), the reduction the page's client code does.

Every dataset is also run once on its own, so a dataset that fails to parse fails here first.

Run from the repo root: `uv run scripts/aibi_figures.py --profile aibi-acc` (the warehouse
`_XXS_SQL_WAREHOUSE`, read-only, as the profile's user) or `uv run scripts/aibi_figures.py --duckdb`
(the files under data/out/). Prints one Markdown row per counter and exits 1 on a mismatch.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

import yaml

from bookdesk.banks import Bank, banks, query_catalog
from bookdesk.config import DATA_OUT_DIR
from bookdesk.data.duckdb_query_service import DuckDbQueryService, default_duckdb_paths
from bookdesk.data.query_service import QueryService
from bookdesk.data.warehouse_query_service import WarehouseQueryService

sys.path.insert(0, str(Path(__file__).resolve().parent))
from build_aibi import AIBI, DASHBOARD_FILE, DASHBOARD_SPEC, fill

WAREHOUSE = "_XXS_SQL_WAREHOUSE"
TOLERANCE = 1e-5  # relative: a ratio of two whole-unit sums moves by one part in 10^5 with one unit (below)


def number(value: object) -> float | None:
    return None if value is None else float(str(value))


def matches(row: Mapping[str, Any], where: Mapping[str, Any], bank: Bank) -> bool:
    for column, rule in where.items():
        value = row.get(column)
        if isinstance(rule, dict):
            if "ne" in rule and str(value) == str(rule["ne"]):
                return False
            if "in" in rule and str(value) not in {str(v) for v in rule["in"]}:
                return False
            if "gt" in rule and not (value is not None and float(str(value)) > float(rule["gt"])):
                return False
            if "gte" in rule and not str(value) >= fill(str(rule["gte"]), bank):
                return False
            if "prefix" in rule and not str(value).startswith(rule["prefix"]):
                return False
            if "not_prefix" in rule and str(value).startswith(rule["not_prefix"]):
                return False
        elif str(value) != fill(str(rule), bank):
            return False
    return True


def aggregate(rows: Sequence[Mapping[str, Any]], agg: str, columns: list[str], factor: float = 1.0) -> float | None:
    if agg == "count":
        return float(len(rows))
    if agg == "ratio":
        num, den = columns
        bottom = sum(number(r.get(den)) or 0.0 for r in rows)
        return None if bottom == 0 else factor * sum(number(r.get(num)) or 0.0 for r in rows) / bottom
    values = [v for v in (number(r.get(columns[0])) for r in rows) if v is not None]
    if not values:
        return None
    if agg == "sum":
        return sum(values)
    if agg == "avg":
        return sum(values) / len(values)
    if agg == "min":
        return min(values)
    if agg == "max":
        return max(values)
    raise ValueError(f"unknown aggregation {agg}")


def app_counter(rows: Sequence[Mapping[str, Any]], app: Mapping[str, Any], bank: Bank) -> float | None:
    """The page's figure: its rows filtered as the page filters them, then summed, counted or divided."""
    kept = [r for r in rows if matches(r, app.get("where") or {}, bank)]
    return aggregate(kept, app["agg"], app.get("columns") or [app["column"]], float(app.get("factor", 1)))


def series_of(row: Mapping[str, Any], rule: Any, labels: Mapping[str, str], bank: Bank) -> str:
    if isinstance(rule, dict):
        for case in rule.get("cases", []):
            if matches(row, case["where"], bank):
                return str(case["value"])
        return str(row.get(rule["column"]))
    raw = str(row.get(rule))
    return labels.get(raw, raw)


Points = dict[tuple[str, str], float | None]


def app_chart(
    rows: Sequence[Mapping[str, Any]],
    app: Mapping[str, Any],
    widget: Mapping[str, Any],
    spec: Mapping[str, Any],
    bank: Bank,
) -> Points:
    """The page's series: rows filtered, keyed by month (or category) and series, reduced per key as `pivot` does."""
    kept = [r for r in rows if matches(r, app.get("where") or {}, bank)]
    dataset = spec["datasets"][widget["dataset"]]
    ys = widget["y"] if isinstance(widget["y"], list) else [widget["y"]]
    groups: dict[tuple[str, str], list[Mapping[str, Any]]] = {}
    for row in kept:
        x = str(row.get(app["x"]))
        if app.get("series") is not None:
            labels = (dataset.get("labels") or {}).get(app["series"], {}) if isinstance(app["series"], str) else {}
            groups.setdefault((x, series_of(row, app["series"], labels, bank)), []).append(row)
        elif len(ys) == 1:
            groups.setdefault((x, ys[0].get("label", "")), []).append(row)
        else:  # several measures, one column each: the series is the measure's label
            for y, column in zip(ys, app["columns"], strict=True):
                groups.setdefault((x, y.get("label", column)), []).append({**row, "_value": row.get(column)})
    if app.get("keep"):
        last = max(x for x, _ in groups)
        keep = {
            s
            for (x, s), rs in groups.items()
            if x == last and sum(number(r.get(app["keep"]["column"])) or 0 for r in rs) >= app["keep"]["min"]
        }
        groups = {k: v for k, v in groups.items() if k[1] in keep}
    factor = float(app.get("factor", 1))
    columns = app["columns"] if app.get("series") is not None or len(ys) == 1 else ["_value"]
    return {key: aggregate(rs, app["agg"], columns, factor) for key, rs in groups.items()}


def dataset_of(dashboard: Mapping[str, Any], widget: Mapping[str, Any]) -> Mapping[str, Any]:
    name = widget["queries"][0]["query"]["datasetName"]
    return next(d for d in dashboard["datasets"] if d["name"] == name)


def expand(expression: str, dataset: Mapping[str, Any]) -> str:
    for column in dataset.get("columns", []):
        expression = expression.replace(f"MEASURE(`{column['displayName']}`)", f"({column['expression']})")
    return expression


def where_of(widget: Mapping[str, Any]) -> str:
    return " AND ".join(f"({f['expression']})" for f in widget["queries"][0]["query"].get("filters", [])) or "TRUE"


def dashboard_sql(dashboard: Mapping[str, Any], widget: Mapping[str, Any]) -> str:
    """A counter as the dashboard runs it: its field over its dataset, under its filters."""
    dataset = dataset_of(dashboard, widget)
    expression = expand(widget["queries"][0]["query"]["fields"][0]["expression"], dataset)
    return f"SELECT {expression} AS value FROM (\n{''.join(dataset['queryLines'])}) d WHERE {where_of(widget)}"


def chart_sql(dashboard: Mapping[str, Any], widget: Mapping[str, Any]) -> tuple[str, list[str], list[str]]:
    """A chart as the dashboard runs it: its measures grouped by its dimension and colour fields."""
    dataset = dataset_of(dashboard, widget)
    encodings = widget["spec"]["encodings"]
    fields = widget["queries"][0]["query"]["fields"]
    dims = [f for f in fields if not re.match(r"^(SUM|MIN|MAX|AVG|COUNT|MEASURE)\(", f["expression"])]
    measures = [f for f in fields if f not in dims]
    labels = [m["name"] for m in measures]
    quantitative = encodings["x"] if encodings["x"]["scale"]["type"] == "quantitative" else encodings["y"]
    names = {m["fieldName"]: m.get("displayName", m["fieldName"]) for m in quantitative.get("fields", [quantitative])}
    select = [f"{d['expression']} AS d{i}" for i, d in enumerate(dims)]
    select += [f"{expand(m['expression'], dataset)} AS m{i}" for i, m in enumerate(measures)]
    group = ", ".join(d["expression"] for d in dims)
    body = "".join(dataset["queryLines"])
    sql = f"SELECT {', '.join(select)} FROM (\n{body}) d WHERE {where_of(widget)} GROUP BY {group}"
    return sql, [d["name"] for d in dims], [names[n] for n in labels]


def board_chart(
    service: QueryService,
    bank: Bank,
    dashboard: Mapping[str, Any],
    widget: Mapping[str, Any],
    translate: Callable[[str], str],
) -> Points:
    sql, dims, measures = chart_sql(dashboard, widget)
    out: Points = {}
    for row in service.run_sql(bank.key, translate(sql)):
        x = row["d0"]
        x_key = str(x)[:7] if dims[0] == "month_date" else str(x)
        for i, label in enumerate(measures):
            series = str(row["d1"]) if len(dims) > 1 else label
            out[(x_key, series)] = number(row[f"m{i}"])
    return out


def for_duckdb(sql: str) -> str:
    """DuckDB quotes identifiers with double quotes where Databricks SQL takes backticks."""
    return re.sub(r"`([^`]+)`", r'"\1"', sql)


def same(a: float | None, b: float | None) -> bool:
    """Equal up to float noise, far below what the dashboard shows (two decimals, compact money). A whole-unit
    sum may differ by one unit: DuckDB adds floats in parallel, so `ROUND(SUM(x))` of the same query can land
    on either side of a half between runs (seen on the CD balance of 2026-09: 144,040,550 and 144,040,551),
    and a ratio of two such sums moves with it."""
    if a is None or b is None:
        return a is None and b is None
    if abs(a - b) <= TOLERANCE * max(1.0, abs(b)):
        return True
    return a.is_integer() and b.is_integer() and abs(a) >= 1000 and abs(a - b) <= 1


def widgets(dashboard: Mapping[str, Any], spec: Mapping[str, Any]) -> list[tuple[Mapping[str, Any], Mapping[str, Any]]]:
    """Each built widget with its declaration, text left out."""
    built = [item["widget"] for page in dashboard["pages"] for item in page["layout"] if "spec" in item["widget"]]
    declared = [w for page in spec["pages"] for w in page["widgets"]]
    return list(zip(built, declared, strict=True))


Result = tuple[str, str, str, str, bool]


def check(bank: Bank, service: QueryService, translate: Callable[[str], str]) -> list[Result]:
    folder = bank.app_dir / AIBI
    spec = yaml.safe_load((folder / DASHBOARD_SPEC).read_text(encoding="utf-8"))
    dashboard = json.loads((folder / DASHBOARD_FILE).read_text(encoding="utf-8"))
    for dataset in dashboard["datasets"]:
        rows = service.run_sql(bank.key, translate("".join(dataset["queryLines"])))
        print(f"  dataset {bank.key}.{dataset['name']}: {len(rows)} rows", file=sys.stderr)
    out: list[Result] = []
    for widget, declared in widgets(dashboard, spec):
        source = spec["datasets"][declared["dataset"]]
        params = {k: fill(str(v), bank) for k, v in (source.get("params") or {}).items()}
        rows = service.run_query(bank.key, source["query"], params)
        kind = widget["spec"]["widgetType"]
        title = widget["spec"]["frame"]["title"]
        app = declared["app"]
        if kind == "counter":
            shown = service.run_sql(bank.key, translate(dashboard_sql(dashboard, widget)))
            board = number(shown[0]["value"]) if shown else None
            mirror = app_counter(rows, app, bank)
            out.append((title, source["query"], repr(board), repr(mirror), same(board, mirror)))
        elif kind == "table":
            columns = [c["fieldName"] for c in widget["spec"]["encodings"]["columns"]]
            dataset = dataset_of(dashboard, widget)
            body = "".join(dataset["queryLines"])
            shown_rows = service.run_sql(bank.key, translate(f"SELECT * FROM (\n{body}) d WHERE {where_of(widget)}"))
            as_tuples = sorted(tuple(str(r.get(c)) for c in columns) for r in shown_rows)
            kept = [r for r in rows if matches(r, app.get("where") or {}, bank)]
            app_tuples = sorted(tuple(str(r.get(c)) for c in columns) for r in kept)
            out.append(
                (title, source["query"], f"{len(as_tuples)} rows", f"{len(app_tuples)} rows", as_tuples == app_tuples)
            )
        else:
            board_points = board_chart(service, bank, dashboard, widget, translate)
            app_points = app_chart(rows, app, declared, spec, bank)
            equal = board_points.keys() == app_points.keys() and all(
                same(board_points[k], app_points[k]) for k in app_points
            )
            last = max(x for x, _ in app_points)
            at_last = "; ".join(
                f"{s} {v:.6g}" for (x, s), v in sorted(app_points.items()) if x == last and v is not None
            )
            board_last = "; ".join(
                f"{s} {v:.6g}" for (x, s), v in sorted(board_points.items()) if x == last and v is not None
            )
            out.append(
                (
                    title,
                    source["query"],
                    f"{len(board_points)} points; {last}: {board_last}",
                    f"{len(app_points)} points; {last}: {at_last}",
                    equal,
                )
            )
    return out


def service_for(args: argparse.Namespace) -> tuple[QueryService, Callable[[str], str]]:
    catalog = query_catalog()
    if args.duckdb:
        return DuckDbQueryService(default_duckdb_paths(DATA_OUT_DIR), catalog), for_duckdb
    from databricks.sdk import WorkspaceClient

    client = WorkspaceClient(profile=args.profile)
    warehouse = next(w for w in client.warehouses.list() if w.name == WAREHOUSE)
    catalogs = {key: f"book_desk_{key}" for key in banks()}
    return WarehouseQueryService(str(warehouse.id), catalogs, catalog, client=client), lambda sql: sql


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    where = parser.add_mutually_exclusive_group(required=True)
    where.add_argument("--profile", help="the Databricks CLI profile of the acc workspace (aibi-acc)")
    where.add_argument("--duckdb", action="store_true", help="the DuckDB files under data/out/")
    args = parser.parse_args(argv)
    service, translate = service_for(args)
    failed = 0
    print("| Bank | Widget | Query | Dashboard | App | Equal |")
    print("|---|---|---|---|---|---|")
    for bank in banks().values():
        if not (bank.app_dir / AIBI / DASHBOARD_SPEC).is_file():
            continue
        for title, query, board, mirror, equal in check(bank, service, translate):
            failed += 0 if equal else 1
            print(f"| {bank.key} | {title} | `{query}` | {board} | {mirror} | {'yes' if equal else 'NO'} |")
    service.close()
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
