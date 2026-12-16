"""
Build each bank's AI/BI dashboard and Genie space files from its app folder (CAU-2183).

For every folder `src/apps/<bank>/` with an `aibi/dashboard.yaml`, writes:

- `aibi/dashboard.lvdash.json`: the serialized AI/BI (Lakeview) dashboard `resources/aibi.yml`
  deploys. Each dataset is one of the bank's saved queries (`config/queries/` or the folder's
  `queries/`) with its parameters bound to the values the declaration gives, unqualified, so the
  dashboard's `dataset_catalog` and `dataset_schema` resolve it as the app's statement does. A
  query with a `month` column is wrapped to add `month_date`, the date the charts' time axis needs,
  and any label or derived column the declaration names; the query itself is never edited. The
  widget JSON follows the `databricks-aibi-dashboards` skill (counter and table version 2, bar and
  line version 3, text without a spec, a 12-column grid with every row full). Colours come from the
  bank's `profile.json` (its primary colour is "ours") and its `ui/skin.css` chart tokens; money is
  formatted in the profile's currency.
- `aibi/genie.geniespace.json`: the Genie space's `serialized_space` (version 2): the bank's tables
  qualified to `book_desk_<bank>.<bank>` (the generator's `story_events` left out), one text
  instruction (the Ask conventions of `bookdesk/genie/model_genie.py` written for Databricks SQL,
  plus the lines of the folder's `aibi/genie.yaml`), and the bank's curated Ask questions
  (`ask.py`) as sample questions and example SQL, qualified the same way. Ids are derived from the
  content, so a rebuild without a change writes the same bytes.

The script names no bank: it reads the folders. Run from the repo root: `uv run scripts/build_aibi.py`
to write, `uv run scripts/build_aibi.py --check` to fail when a committed file is stale (the test
in tests/apps/test_aibi.py runs the same comparison).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from bookdesk.banks import Bank, banks, query_catalog
from bookdesk.data.sql_files import QueryCatalog, SavedQuery
from bookdesk.genie.model_genie import VALUE_HINTS

REPO_ROOT = Path(__file__).resolve().parent.parent
SHARED_CSS = REPO_ROOT / "src" / "ui" / "index.css"
AIBI = "aibi"
DASHBOARD_SPEC = "dashboard.yaml"
GENIE_SPEC = "genie.yaml"
DASHBOARD_FILE = "dashboard.lvdash.json"
GENIE_FILE = "genie.geniespace.json"

# The bank schema's tables and views (one schema for every bank, `docs/TECHNICAL-DESIGN.md` § Data);
# `story_events` lists the generator's planted stories by name and stays out of the space.
GENIE_TABLES = (
    "account_balances_monthly",
    "accounts",
    "customers",
    "fraud_cases",
    "insurance_policies",
    "interest_rates",
    "loan_balances_monthly",
    "loans",
    "merchants",
    "partners",
    "regions",
    "transactions",
    "v_customer_products",
    "v_monthly_deposits",
    "v_monthly_loans",
)
HIDDEN_TABLES = ("story_events",)

MONTHS = (
    "January",
    "February",
    "March",
    "April",
    "May",
    "June",
    "July",
    "August",
    "September",
    "October",
    "November",
    "December",
)
GRID = 12
WIDGET_NAME = re.compile(r"^[A-Za-z0-9_-]{1,60}$")
TOKEN = re.compile(r"\{window\.(from|to)(?:-(\d+))?(:month)?\}")


class SpecError(ValueError):
    """A declaration the build cannot turn into a dashboard or a space."""


@dataclass(frozen=True)
class Theme:
    """What the dashboard takes from the bank's profile and skin."""

    ours: str
    background: str
    foreground: str
    border: str
    palette: list[str]
    bad: str


def stable_id(*parts: str) -> str:
    """A 32-hex id derived from its content: the Genie API wants lowercase hex, the build wants the same bytes twice."""
    return hashlib.md5(":".join(parts).encode("utf-8"), usedforsecurity=False).hexdigest()


def month_name(month: str) -> str:
    year, number = month.split("-")
    return f"{MONTHS[int(number) - 1]} {year}"


def months_before(month: str, count: int) -> str:
    year, number = (int(p) for p in month.split("-"))
    index = year * 12 + number - 1 - count
    return f"{index // 12}-{index % 12 + 1:02d}"


def fill(text: str, bank: Bank) -> str:
    """Replace `{window.from}` and `{window.to}` with the profile's window: `{window.to-2}` is two months
    before the end, `:month` writes "September 2026"."""
    window = {"from": bank.profile.window_from, "to": bank.profile.window_to}

    def one(match: re.Match[str]) -> str:
        value = months_before(window[match.group(1)], int(match.group(2) or 0))
        return month_name(value) if match.group(3) else value

    return TOKEN.sub(one, text)


def css_tokens(text: str) -> dict[str, str]:
    """`--name: #hex;` pairs from a stylesheet; the last declaration of a name wins, as in the cascade."""
    return {m.group(1): m.group(2).lower() for m in re.finditer(r"--([\w-]+):\s*(#[0-9a-fA-F]{6})\b", text)}


def theme_for(bank: Bank) -> Theme:
    skin = css_tokens((bank.app_dir / "ui" / "skin.css").read_text(encoding="utf-8"))
    shared = css_tokens(SHARED_CSS.read_text(encoding="utf-8"))
    ours = bank.profile.brand.primary.lower()
    names = ("chart-ink", "chart-muted", "chart-faint", "chart-cat-4", "chart-cat-5", "chart-cat-6", "chart-cat-8")
    missing = [n for n in (*names, "background", "foreground", "border") if n not in skin]
    if missing:
        raise SpecError(f"{bank.app_dir / 'ui' / 'skin.css'} lacks {', '.join(missing)}")
    return Theme(
        ours=ours,
        background=skin["background"],
        foreground=skin["foreground"],
        border=skin["border"],
        palette=[ours, *(skin[n] for n in names)],
        bad=shared["chart-bad"],
    )


# ---------------------------------------------------------------------------------------------- datasets


def sql_literal(value: object, type_name: str) -> str:
    """A parameter value as SQL: strings quoted (no quote allowed inside), numbers as they are."""
    if type_name in {"INT", "INTEGER", "BIGINT"}:
        return str(int(str(value)))
    if type_name in {"DOUBLE", "FLOAT", "DECIMAL", "NUMERIC"}:
        return str(float(str(value)))
    text = str(value)
    if "'" in text:
        raise SpecError(f"parameter value {text!r} holds a quote")
    return f"'{text}'"


def bind(query: SavedQuery, values: Mapping[str, object]) -> str:
    """The query's SQL without its comment lines, each `:name` replaced by the literal of its value."""
    declared = {p.name: p for p in query.params}
    unknown = sorted(set(values) - set(declared))
    if unknown:
        raise SpecError(f"{query.key} has no parameter {', '.join(unknown)}")
    missing = sorted(set(declared) - set(values))
    if missing:
        raise SpecError(f"{query.key} needs {', '.join(missing)}: bind every parameter to the value the page passes")
    lines = [line for line in query.sql.splitlines() if not line.lstrip().startswith("--")]
    sql = "\n".join(lines).strip()
    for name, param in declared.items():
        sql = re.sub(rf":{name}\b", sql_literal(values[name], param.type), sql)
    return sql


def label_case(column: str, labels: Mapping[str, str]) -> str:
    whens = " ".join(f"WHEN '{value}' THEN '{label}'" for value, label in labels.items())
    return f"CASE q.{column} {whens} ELSE q.{column} END"


def dataset_sql(spec: Mapping[str, Any], query: SavedQuery, bank: Bank) -> str:
    """The saved query bound; wrapped only to add the month date, labels and derived columns."""
    params = {k: fill(str(v), bank) for k, v in (spec.get("params") or {}).items()}
    inner = bind(query, params)
    extra: list[str] = []
    if spec.get("month", False):
        extra.append("CAST(q.month || '-01' AS DATE) AS month_date")
    for column, labels in (spec.get("labels") or {}).items():
        extra.append(f"{label_case(column, labels)} AS {column}_label")
    for name, expression in (spec.get("derived") or {}).items():
        extra.append(f"{expression} AS {name}")
    if not extra:
        return inner
    return "SELECT q.*,\n       " + ",\n       ".join(extra) + "\nFROM (\n" + inner + "\n) q"


def query_lines(sql: str) -> list[str]:
    """`queryLines` are joined verbatim, so every line keeps its newline (the skill's rule)."""
    return [line + "\n" for line in sql.splitlines()]


def build_datasets(spec: Mapping[str, Any], bank: Bank, catalog: QueryCatalog) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for name, ds in spec["datasets"].items():
        query = catalog.get(bank.key, ds["query"])
        if query is None:
            raise SpecError(f"{bank.key} has no saved query {ds['query']}")
        entry: dict[str, Any] = {
            "name": name,
            "displayName": ds.get("title", ds["query"]),
            "queryLines": query_lines(dataset_sql(ds, query, bank)),
        }
        measures = ds.get("measures") or {}
        if measures:
            entry["columns"] = [
                {"displayName": m, "description": v["description"], "expression": v["expression"]}
                for m, v in measures.items()
            ]
        out.append(entry)
    return out


# ---------------------------------------------------------------------------------------------- widgets


def number_format(kind: str, currency: str) -> dict[str, Any]:
    if kind == "money":
        return {
            "type": "number-currency",
            "currencyCode": currency,
            "abbreviation": "compact",
            "decimalPlaces": {"type": "max", "places": 1},
        }
    if kind == "money_full":
        return {"type": "number-currency", "currencyCode": currency, "decimalPlaces": {"type": "exact", "places": 0}}
    if kind == "percent":
        return {"type": "number-percent", "decimalPlaces": {"type": "max", "places": 1}}
    if kind in {"rate", "pp"}:
        # a rate in percent per year (1.20 is 1.20%) or a gap in percentage points
        return {"type": "number-plain", "decimalPlaces": {"type": "exact", "places": 2}}
    if kind == "count":
        return {"type": "number-plain", "decimalPlaces": {"type": "exact", "places": 0}}
    raise SpecError(f"unknown format {kind}")


def field(value: Mapping[str, Any]) -> tuple[str, str]:
    """A widget field (name, expression) from `{agg: sum|min|max|avg|count, column}` or `{measure: name}`."""
    if "measure" in value:
        return f"measure({value['measure']})", f"MEASURE(`{value['measure']}`)"
    agg = value.get("agg")
    column = value["column"]
    if agg is None:
        return column, f"`{column}`"
    if agg not in {"sum", "min", "max", "avg", "count"}:
        raise SpecError(f"unknown aggregation {agg}")
    return f"{agg}({column})", f"{agg.upper()}(`{column}`)"


def frame(widget: Mapping[str, Any], bank: Bank) -> dict[str, Any]:
    out: dict[str, Any] = {"showTitle": True, "title": fill(widget["title"], bank)}
    if widget.get("description"):
        out["showDescription"] = True
        out["description"] = fill(widget["description"], bank)
    return out


def query_block(
    dataset: str, fields: list[tuple[str, str]], widget: Mapping[str, Any], bank: Bank, *, disaggregated: bool
) -> dict[str, Any]:
    query: dict[str, Any] = {
        "datasetName": dataset,
        "fields": [{"name": n, "expression": e} for n, e in fields],
        "disaggregated": disaggregated,
    }
    if widget.get("filter"):
        query["filters"] = [{"expression": fill(widget["filter"], bank)}]
    return {"name": "main_query", "query": query}


def counter(widget: Mapping[str, Any], bank: Bank) -> dict[str, Any]:
    name, expression = field(widget["value"])
    value: dict[str, Any] = {"fieldName": name, "displayName": fill(widget["title"], bank)}
    value["format"] = number_format(widget["format"], bank.profile.currency)
    if widget["format"] == "rate":
        value["formatTemplate"] = "{{ @formatted }}%"
    elif widget["format"] == "pp":
        value["formatTemplate"] = "{{ @formatted }} pp"
    return {
        "queries": [query_block(widget["dataset"], [(name, expression)], widget, bank, disaggregated=False)],
        "spec": {"version": 2, "widgetType": "counter", "encodings": {"value": value}, "frame": frame(widget, bank)},
    }


def color_scale(widget: Mapping[str, Any], theme: Theme) -> dict[str, Any]:
    """Series colours by the chart rules (`memory-bank/SYSTEM-PATTERNS.md` § The app as built): `highlight`,
    the bank's own series, gets its accent and nothing else does; `bad`, the series whose money is late or
    lost, gets the red; every value in `others` gets the ink and greys, in that order. A value no mapping
    names falls back to the theme's first colour, the accent, so a coloured widget names every value its
    filter can yield (tests/apps/test_aibi.py checks the mappings against the data when the files exist)."""
    color = widget["color"]
    scale: dict[str, Any] = {"type": "categorical"}
    mappings: list[dict[str, str]] = []
    if color.get("highlight") is not None:
        mappings.append({"value": color["highlight"], "color": theme.ours})
    if color.get("bad") is not None:
        mappings.append({"value": color["bad"], "color": theme.bad})
    neutrals = theme.palette[1:]
    others = [v for v in color.get("others") or [] if v not in {color.get("highlight"), color.get("bad")}]
    mappings += [{"value": v, "color": neutrals[i % len(neutrals)]} for i, v in enumerate(others)]
    if mappings:
        scale["mappings"] = mappings
    return {"fieldName": color["column"], "scale": scale, "displayName": color.get("label", color["column"])}


def chart(widget: Mapping[str, Any], bank: Bank, theme: Theme) -> dict[str, Any]:
    kind = widget["type"]
    fmt = number_format(widget["format"], bank.profile.currency)
    ys = widget["y"] if isinstance(widget["y"], list) else [widget["y"]]
    fields: list[tuple[str, str]] = []
    if kind == "bar" and widget.get("x"):
        category = widget["x"]
        fields.append((category, f"`{category}`"))
        dimension: dict[str, Any] = {
            "fieldName": category,
            "scale": {"type": "categorical"},
            "displayName": widget.get("x_label", category),
        }
        if widget.get("x_order"):
            dimension["scale"]["sort"] = {"by": "custom-order", "orderedValues": list(widget["x_order"])}
    else:
        fields.append(("month_date", "`month_date`"))
        dimension = {"fieldName": "month_date", "scale": {"type": "temporal"}, "displayName": "Month"}
    measures: list[dict[str, Any]] = []
    for y in ys:
        name, expression = field(y)
        fields.append((name, expression))
        measures.append({"fieldName": name, "displayName": y.get("label", name)})
    # the format sits on the axis encoding (the skill's "Add `format` to any encoding"); several measures
    # are `fields` of fieldName and displayName only, as the skill's multi-series example has them
    quantitative: dict[str, Any] = {"scale": {"type": "quantitative"}, "format": fmt}
    if len(measures) == 1:
        quantitative.update(measures[0])
    else:
        quantitative["fields"] = measures
    encodings: dict[str, Any] = {}
    if kind == "bar" and widget.get("horizontal"):
        encodings = {"x": quantitative, "y": dimension}
    else:
        encodings = {"x": dimension, "y": quantitative}
    if widget.get("color"):
        if len(measures) != 1:
            raise SpecError(f"{widget['title']}: a colour split takes one measure")
        fields.append((widget["color"]["column"], f"`{widget['color']['column']}`"))
        encodings["color"] = color_scale(widget, theme)
    spec: dict[str, Any] = {"version": 3, "widgetType": kind, "encodings": encodings, "frame": frame(widget, bank)}
    if kind == "bar" and widget.get("group"):
        spec["mark"] = {"layout": "group"}
    return {
        "queries": [query_block(widget["dataset"], fields, widget, bank, disaggregated=False)],
        "spec": spec,
    }


def table(widget: Mapping[str, Any], bank: Bank) -> dict[str, Any]:
    columns: list[dict[str, Any]] = []
    fields: list[tuple[str, str]] = []
    for col in widget["columns"]:
        fields.append((col["column"], f"`{col['column']}`"))
        entry: dict[str, Any] = {"fieldName": col["column"], "displayName": col.get("label", col["column"])}
        if col.get("format"):
            entry["format"] = number_format(col["format"], bank.profile.currency)
        columns.append(entry)
    return {
        "queries": [query_block(widget["dataset"], fields, widget, bank, disaggregated=True)],
        "spec": {"version": 2, "widgetType": "table", "encodings": {"columns": columns}, "frame": frame(widget, bank)},
    }


def text_lines(text: str) -> list[str]:
    """Markdown lines, each ending in a newline: `lines` are concatenated verbatim (the skill's rule)."""
    return [line + "\n" for line in text.rstrip("\n").split("\n")]


DEFAULT_SIZE = {"counter": (4, 3), "line": (6, 5), "bar": (12, 6), "table": (12, 7), "text": (12, 3)}


def build_page(page: Mapping[str, Any], bank: Bank, theme: Theme) -> dict[str, Any]:
    layout: list[dict[str, Any]] = []
    widgets: list[Mapping[str, Any]] = []
    if page.get("text"):
        widgets.append({"type": "text", "text": page["text"], "height": page.get("text_height", 3)})
    widgets += page["widgets"]
    x = y = row_height = 0
    for index, widget in enumerate(widgets):
        kind = widget["type"]
        width, height = DEFAULT_SIZE[kind]
        width = int(widget.get("width", width))
        height = int(widget.get("height", height))
        name = f"{page['name']}-{index:02d}-{kind}"
        if not WIDGET_NAME.match(name):
            raise SpecError(f"widget name {name} is not alphanumeric with hyphens and underscores")
        if x + width > GRID:
            raise SpecError(f"{name}: the row before it does not fill {GRID} columns")
        if kind == "text":
            body: dict[str, Any] = {"multilineTextboxSpec": {"lines": text_lines(fill(widget["text"], bank))}}
        elif kind == "counter":
            body = counter(widget, bank)
        elif kind in {"line", "bar"}:
            body = chart(widget, bank, theme)
        elif kind == "table":
            body = table(widget, bank)
        else:
            raise SpecError(f"unknown widget type {kind}")
        layout.append(
            {"widget": {"name": name, **body}, "position": {"x": x, "y": y, "width": width, "height": height}}
        )
        x += width
        row_height = max(row_height, height)
        if x == GRID:
            x, y, row_height = 0, y + row_height, 0
    if x != 0:
        raise SpecError(f"page {page['name']}: the last row does not fill {GRID} columns")
    return {
        "name": page["name"],
        "displayName": page["title"],
        "pageType": "PAGE_TYPE_CANVAS",
        "layoutVersion": "GRID_V1",
        "layout": layout,
    }


def build_dashboard(bank: Bank, catalog: QueryCatalog) -> dict[str, Any]:
    spec = yaml.safe_load((bank.app_dir / AIBI / DASHBOARD_SPEC).read_text(encoding="utf-8"))
    theme = theme_for(bank)
    datasets = build_datasets(spec, bank, catalog)
    names = {d["name"] for d in datasets}
    pages = [build_page(page, bank, theme) for page in spec["pages"]]
    for page in pages:
        for item in page["layout"]:
            for q in item["widget"].get("queries", []):
                if q["query"]["datasetName"] not in names:
                    raise SpecError(f"{item['widget']['name']} reads an undeclared dataset {q['query']['datasetName']}")
    return {
        "datasets": datasets,
        "pages": pages,
        "uiSettings": {
            "theme": {
                "canvasBackgroundColor": {"light": theme.background, "dark": "#1f272d"},
                "widgetBackgroundColor": {"light": "#ffffff", "dark": "#11171c"},
                "widgetBorderColor": {"light": theme.border, "dark": "#11171c"},
                "fontColor": {"light": theme.foreground, "dark": "#e8ecf0"},
                "selectionColor": {"light": theme.ours, "dark": theme.ours},
                "visualizationColors": theme.palette,
                "widgetHeaderAlignment": "LEFT",
            }
        },
    }


# ---------------------------------------------------------------------------------------------- Genie


def qualify(sql: str, catalog_schema: str) -> str:
    """Prefix every table after FROM or JOIN with the bank's catalog and schema; Genie runs with no default."""
    tables = "|".join(sorted((*GENIE_TABLES, *HIDDEN_TABLES), key=len, reverse=True))
    return re.sub(rf"\b(FROM|JOIN)\s+({tables})\b", rf"\1 {catalog_schema}.\2", sql, flags=re.IGNORECASE)


def instructions(bank: Bank, extra: list[str]) -> list[str]:
    """The Ask conventions of `bookdesk/genie/model_genie.py`, in Databricks SQL, then the bank's own lines."""
    p = bank.profile
    lines = [
        f"This is {p.bank_name}'s book ({p.country}, amounts in {p.currency}). The data is synthetic and covers "
        f"{p.window_from} to {p.window_to}.",
        "Month columns are strings like '2026-09'; the month of a DATE or TIMESTAMP d is "
        "substr(CAST(d AS STRING), 1, 7).",
        "Balances are month-end: account_balances_monthly.end_balance for deposits and "
        "loan_balances_monthly.outstanding_balance for loans; 'the book' at a month is the sum over that month.",
        "A loan is delinquent when loan_balances_monthly.days_past_due >= 30. An account is open in a month when "
        "opened_date is on or before the month end and closed_date is null or after it.",
        "transactions.amount is signed from the customer's view: negative leaves the account; transactions.category "
        "'outflow_to_competitor' is money moved to another bank.",
        "customers.churned_date is set when the customer left; customers.origin and loans.origin say which acquired "
        "bank a customer or loan came from ('acquired:<bank>'), 'legacy' or 'new'.",
        "v_monthly_deposits and v_monthly_loans are pre-aggregated by month; prefer them for series by product, "
        "region, segment or origin.",
        "Round money to whole units, name output columns in snake_case and order series by month.",
    ]
    return lines + extra


def column_configs() -> dict[str, list[dict[str, Any]]]:
    """Entity matching on the categorical columns the Ask surface hints values for (`VALUE_HINTS`)."""
    by_table: dict[str, list[dict[str, Any]]] = {}
    for table_name, column in VALUE_HINTS:
        by_table.setdefault(table_name, []).append(
            {"column_name": column, "enable_entity_matching": True, "enable_format_assistance": True}
        )
    return {t: sorted(cols, key=lambda c: str(c["column_name"])) for t, cols in by_table.items()}


def build_genie(bank: Bank) -> dict[str, Any]:
    spec = yaml.safe_load((bank.app_dir / AIBI / GENIE_SPEC).read_text(encoding="utf-8")) or {}
    schema = f"book_desk_{bank.key}.{bank.key}"
    configs = column_configs()
    tables = []
    for name in sorted(GENIE_TABLES):
        entry: dict[str, Any] = {"identifier": f"{schema}.{name}"}
        if name in configs:
            entry["column_configs"] = configs[name]
        tables.append(entry)
    samples = [{"id": stable_id(bank.key, "sample", q.question), "question": [q.question]} for q in bank.questions]
    examples = [
        {
            "id": stable_id(bank.key, "example", q.question),
            "question": [q.question],
            "sql": [line + "\n" for line in qualify(q.sql.strip(), schema).splitlines()],
        }
        for q in bank.questions
    ]
    text = instructions(bank, [fill(line, bank) for line in spec.get("instructions", [])])
    return {
        "version": 2,
        "config": {"sample_questions": sorted(samples, key=lambda s: str(s["id"]))},
        "data_sources": {"tables": tables},
        "instructions": {
            "text_instructions": [
                {"id": stable_id(bank.key, "instructions"), "content": [line + "\n" for line in text]}
            ],
            "example_question_sqls": sorted(examples, key=lambda e: str(e["id"])),
        },
    }


# ---------------------------------------------------------------------------------------------- files


def render(document: Mapping[str, Any]) -> str:
    return json.dumps(document, indent=2, ensure_ascii=False) + "\n"


def built_files(selected: Mapping[str, Bank] | None = None) -> dict[Path, str]:
    """Every file the build writes, by path, with its content."""
    catalog = query_catalog()
    out: dict[Path, str] = {}
    for bank in (selected or banks()).values():
        folder = bank.app_dir / AIBI
        if not (folder / DASHBOARD_SPEC).is_file():
            continue
        out[folder / DASHBOARD_FILE] = render(build_dashboard(bank, catalog))
        out[folder / GENIE_FILE] = render(build_genie(bank))
    return out


def stale(files: Mapping[Path, str]) -> list[Path]:
    return [p for p, text in files.items() if not p.is_file() or p.read_text(encoding="utf-8") != text]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--check", action="store_true", help="fail when a committed file differs from the build")
    args = parser.parse_args(argv)
    files = built_files()
    if args.check:
        behind = stale(files)
        for path in behind:
            print(f"stale: {path.relative_to(REPO_ROOT)} (run uv run scripts/build_aibi.py)")
        return 1 if behind else 0
    for path, text in files.items():
        path.write_text(text, encoding="utf-8")
        print(f"wrote {path.relative_to(REPO_ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
