/**
 * A dashboard as its specification says (CAU-2163): one tile per existing component (a KPI in a KPI
 * row, month line, month bars, stacked month area, horizontal category bars, a table), drawn from the
 * rows a run stored. Every tile says which month its data is as of and which saved query it ran, keeps
 * its SQL behind a disclosure, and carries the number guard's note when the guard rewrote its title. The
 * chart rules are the wrappers' (`charts.tsx`); units go through the bank's formatters.
 */

import { CategoryBars, keyed, MonthArea, MonthBars, MonthLine, type Palette } from "@/components/charts";
import { Kpi } from "@/components/kpi";
import { Panel } from "@/components/panel";
import { TileProvenance } from "@/components/dashboard-provenance";
import { RowsList, RowsTable } from "@/components/rows-table";
import { EmptyState, ErrorState } from "@/components/states";
import { type Fmt, useFmt } from "@/hooks/use-fmt";
import { rowColumns } from "@/lib/dashboards";
import { label, labelLower, moneyScale, perThousand, seriesLabel, valueLabel } from "@/lib/format";
import { ident, pivot } from "@/lib/pivot";
import { formatUnit } from "@/pages/okr";
import type { Row } from "@/types/api-types";
import type { TileResult, TileUnit, TileView } from "@/types/dashboard-types";

/** A value in the tile's unit: the OKR vocabulary through the page's own formatter, plus text and months. */
export function formatTileValue(f: Fmt, unit: TileUnit, value: unknown, digits?: number | null): string {
  if (value === null || value === undefined || value === "") return "n/a";
  if (unit === "text") return typeof value === "string" ? value : String(value);
  if (unit === "month") return f.month(value);
  const v = Number(value);
  if (!Number.isFinite(v)) return String(value);
  return formatUnit(f, unit, v, digits ?? undefined);
}

/** Series named by a yes/no column read as words: "With Positive Pay" and "Without Positive Pay", or "Business: yes". */
function seriesLabels(column: string, labels: Record<string, string>, original: Record<string, string>): Record<string, string> {
  const out: Record<string, string> = {};
  for (const [k, l] of Object.entries(labels)) {
    const v = (original[k] ?? "").toLowerCase();
    if (v !== "true" && v !== "false") out[k] = l;
    else if (column.startsWith("has_")) out[k] = `${v === "true" ? "With" : "Without"} ${label(column)}`;
    else out[k] = `${label(column)}: ${v === "true" ? "yes" : "no"}`;
  }
  return out;
}

/** The category ramp without the bank's accent, for series none of which is the bank's own. */
const withoutAccent: Palette = (t, keys) => {
  const ramp = t.palette.filter((c) => c.toLowerCase() !== t.accent.toLowerCase());
  const colours = ramp.length > 0 ? ramp : [t.ink, t.muted, t.faint];
  return keys.map((_, i) => colours[i % colours.length]!);
};

/** Series by their total over the window, largest first, so a stack's order stays put from run to run. */
function seriesBySize(rows: Row[], series: string, value: string): string[] {
  const size = new Map<string, number>();
  for (const r of rows) {
    const k = String(r[series]);
    size.set(k, (size.get(k) ?? 0) + Math.abs(Number(r[value] ?? 0)));
  }
  return [...size.entries()].sort((a, b) => b[1] - a[1]).map(([k]) => k);
}

function withoutAbsentPoints(rows: Row[], x: string, series: string, wideRows: Row[], keys: string[]): Row[] {
  const present = new Set(rows.map((r) => `${String(r[x])}|${ident(r[series])}`));
  return wideRows.map((w) => {
    const out: Row = { ...w };
    // ECharts' own missing-value marker: AppKit turns null into 0 but passes a string through
    for (const k of keys) if (!present.has(`${String(w[x])}|${k}`)) out[k] = "-";
    return out;
  });
}

/** The axis and tooltip form: money compact, so an axis never reads "€ 221.673.820". */
function axisFormat(f: Fmt, unit: TileUnit, digits: number | null): (v: number) => string {
  // a missing point ("-") reaches the tooltip as NaN: it says "no row", not a figure
  const guard = (fmt: (v: number) => string) => (v: number) => (Number.isFinite(v) ? fmt(v) : "no row");
  if (unit === "money") return guard((v) => f.money(v, "compact"));
  if (unit === "per_1000" || unit === "bps") return guard((v) => f.num(v, digits ?? 1));
  return guard((v) => formatTileValue(f, unit, v, digits));
}

/** The eyebrow over a chart names the unit only where its ticks do not (money, shares and percents carry theirs). */
function subjectOf(f: Fmt, tile: TileView): string | undefined {
  const per = perThousand(f.locale);
  const words: Partial<Record<TileUnit, string>> = {
    count: "Count",
    per_1000: `${per.charAt(0).toUpperCase()}${per.slice(1)} accounts`,
    bps: "Basis points",
    number: "Value",
  };
  if (tile.chart === "table") return undefined;
  return words[tile.unit];
}

const SNAPSHOT = "A snapshot of the book";
/** A measure of money lost or late, the only one the red is for (`charts.tsx`), when its unit is money. */
const LOSS = /(loss|charge_?off|written_off|past_due|delinquen|fraud_amount)/i;
const ISO_DATE = /^\d{4}-\d{2}-\d{2}$/;
const DPD = /^(\d+)dpd$/;

function tableFormats(f: Fmt, tile: TileView, rows: Row[], columns: string[]): Record<string, (v: unknown, r: Row) => string> {
  const formats: Record<string, (v: unknown, r: Row) => string> = {};
  for (const c of columns) {
    const unit = tile.columnUnits[c] ?? tile.unit;
    // a 1/0 flag ("has_mortgage") reads as yes or no, not as a count
    if (c.startsWith("has_") && rows.every((r) => r[c] == null || r[c] === 0 || r[c] === 1 || typeof r[c] === "boolean")) {
      formats[c] = (v) => (v == null ? "" : v === 1 || v === true ? "Yes" : "No");
      continue;
    }
    if (unit === "money") {
      const mode = moneyScale(rows.map((r) => r[c]));
      formats[c] = (v) => f.money(v, mode);
    } else if (unit === "text") {
      // dates in the bank's order, a delinquency bucket ("120dpd") in words; other strings keep the table's labelling
      if (rows.some((r) => typeof r[c] === "string" && ISO_DATE.test(String(r[c]))))
        formats[c] = (v) => (ISO_DATE.test(String(v)) ? f.date(v) : String(v ?? ""));
      else if (rows.some((r) => typeof r[c] === "string" && DPD.test(String(r[c]))))
        formats[c] = (v) => {
          const m = DPD.exec(String(v ?? ""));
          return m ? `${m[1]} days past due` : valueLabel(v);
        };
    } else formats[c] = (v) => (v == null ? "" : formatTileValue(f, unit, v, tile.digits)); // an empty cell, not "n/a"
  }
  return formats;
}

/** A phone list stops at ten rows; the table on a wider screen shows the tile's own limit. */
const PHONE_ROWS = 10;

function TileBody({ tile, result, asOf }: { tile: TileView; result: TileResult | undefined; asOf: string | null }) {
  const f = useFmt();
  if (!result) return <EmptyState title="Not run yet" hint="Refresh now runs every tile against the latest closed month." />;
  if (!result.ok) return <ErrorState message={`${result.errorClass ?? "Error"}: ${result.error ?? "the query failed"}`} />;
  if (result.rows.length === 0) return <EmptyState title={`The query returned no rows${asOf ? ` for ${f.month(asOf)}` : ""}`} />;
  const rows = result.rows;
  const format = axisFormat(f, tile.unit, tile.digits);
  const aria = tile.title;
  if (tile.chart === "table") {
    const columns = tile.columns.length > 0 ? tile.columns : Object.keys(rows[0] ?? {});
    const formats = tableFormats(f, tile, rows, columns);
    return (
      <div className="space-y-2">
        <div className="hidden @5xl/page:block">
          <RowsTable rows={rows} columns={columns} format={formats} limit={tile.maxRows} total={tile.queryKey ? result.rowCount : undefined} />
        </div>
        <div className="@5xl/page:hidden">
          <RowsList rows={rows} columns={columns} formats={formats} limit={Math.min(tile.maxRows, PHONE_ROWS)} />
          {rows.length > PHONE_ROWS && (
            <p className="text-xs text-muted-foreground">
              The first {f.int(PHONE_ROWS)} of {f.int(rows.length)} rows; a wider screen shows them all.
            </p>
          )}
        </div>
        {result.truncated && <p className="text-xs text-muted-foreground">The query returned more rows than the {f.int(tile.maxRows)} shown.</p>}
      </div>
    );
  }
  const x = tile.x ?? "month";
  if (tile.chart !== "category_bars" && !tile.series) {
    // one line through rows that repeat a month, or a series cut at the row cap, would draw what the data is not
    const xs = rows.map((r) => String(r[x]));
    if (new Set(xs).size !== xs.length)
      return <ErrorState message="The query returns several rows per month and the chart names no series to split them by; it is not drawn." />;
    if (result.truncated)
      return (
        <ErrorState
          message={`The query returned more rows than the ${f.int(tile.maxRows)} the tile keeps, so its latest months are missing; it is not drawn.`}
        />
      );
  }
  if (tile.chart === "category_bars") {
    // largest first, so the ranking reads top down whatever order the query returned
    const sorted = [...rows].sort((a, b) => Number(b[tile.y[0] ?? ""] ?? 0) - Number(a[tile.y[0] ?? ""] ?? 0));
    // cohorts or categories are none of them "ours"; a loss measure is the one red
    const barPalette: Palette = tile.unit === "money" && LOSS.test(tile.y[0] ?? "") ? "bad" : "categories";
    return (
      <CategoryBars
        rows={sorted}
        x={x}
        keys={tile.y}
        labels={Object.fromEntries(tile.y.map((k) => [k, seriesLabel(k)]))}
        format={format}
        palette={barPalette}
        ariaLabel={aria}
      />
    );
  }
  // series by their size in the latest month, largest first: it takes the first colour and the base of a stack
  // a stack puts its largest part at the base; compared series keep the order the query returns them in
  const seriesOrder = !tile.series
    ? undefined
    : tile.chart === "month_area"
      ? seriesBySize(rows, tile.series, tile.y[0] ?? "value")
      : [...new Set(rows.map((r) => String(r[tile.series ?? ""])))];
  const wide = tile.series ? pivot(rows, x, tile.series, tile.y[0] ?? "value", { seriesOrder }) : null;
  const keys = wide ? wide.keys : tile.y;
  const labels = wide ? seriesLabels(tile.series ?? "", wide.labels, wide.original) : Object.fromEntries(tile.y.map((k) => [k, seriesLabel(k)]));
  // a line has no point for a month its series has no row in (a group before it existed), not a zero
  // a column without a value in a month is a gap, never a zero: AppKit draws null as 0, but passes "-" through
  const data =
    wide && tile.chart === "month_line"
      ? withoutAbsentPoints(rows, x, tile.series ?? "", wide.rows, keys)
      : wide
        ? wide.rows
        : rows.map((r) => (keys.some((k) => r[k] == null) ? { ...r, ...Object.fromEntries(keys.filter((k) => r[k] == null).map((k) => [k, "-"])) } : r));
  // the bank's accent is the first of the tile's own columns ("ours"); a pivot's series, parts of a whole and
  // many series get the category ramp, since none of them is "ours" by position
  // no pivoted series is "ours" by position, so a comparison of series never takes the bank's accent
  // series take the desk's colour per key, in the series' own order (a product keeps its colour across
  // two charts); a single measure of money lost or late takes the red; else up to three columns, "ours" first
  const palette: Palette = wide
    ? keyed([...wide.keys].sort())
    : keys.length === 1 && tile.unit === "money" && LOSS.test(keys[0] ?? "")
      ? "bad"
      : tile.chart === "month_area" || keys.length > 3
        ? withoutAccent
        : "ours";
  // a single series is named too: a title need not say which column it draws
  // a line comparing levels close to each other starts at the data, not at zero, so the gap its title names shows
  const levels = data.flatMap((r) => keys.map((k) => r[k])).filter((v): v is number => typeof v === "number" && Number.isFinite(v));
  const top = Math.max(...levels);
  const close = tile.chart === "month_line" && levels.length > 1 && Math.min(...levels) > 0 && (top - Math.min(...levels)) / top < 0.25;
  const props = { rows: data, x, keys, labels, format, palette, ariaLabel: aria, legend: true, ...(close ? { yMin: "dataMin" as const } : {}) };
  const chart = tile.chart === "month_bars" ? <MonthBars {...props} /> : tile.chart === "month_area" ? <MonthArea {...props} /> : <MonthLine {...props} />;
  return (
    <div className="space-y-2">
      {chart}
      {result.truncated && (
        <p className="text-xs text-muted-foreground">
          The chart shows the first {f.int(rows.length)} rows the query returned; it returned {tile.queryKey ? f.int(result.rowCount) : "more"}.
        </p>
      )}
    </div>
  );
}

/** A declared comparison column as a reader names its baseline: "a year earlier", "before the cut", else its label. */
export function baselineWords(column: string): string {
  if (/year_?earlier|prior_year|last_year|_ly$/i.test(column)) return "a year earlier";
  const before = /before_(.+)$/i.exec(column);
  if (before) return `before the ${labelLower(before[1]).replace(/^the /, "")}`;
  if (/(ceiling|floor|target|threshold|limit)/i.test(column)) return `(the ${labelLower(column)})`;
  return `(${labelLower(column)})`;
}

/**
 * A KPI's figure is its query's last row; its period is that row's month when the rows carry one (else the
 * run's month), and its comparison the column its encoding names in `y` (a baseline in the same row, such as
 * `net_flow_before_cut`), else the row's `_year_earlier` column, else the row before it, so a KPI is never a
 * bare number. Only a snapshot query (one row, no month, no comparison column) says "A snapshot of the book";
 * a dated row with nothing earlier says so instead (CAU-2203). Comparing runs is CAU-2175's.
 */
export function kpiFigures(
  f: Fmt,
  tile: TileView,
  result: TileResult | undefined,
  asOf: string | null,
): { value: string; period?: string; comparison: string } | null {
  if (!result?.ok || result.rows.length === 0) return null;
  const column = tile.value ?? "";
  const show = (v: unknown) => (tile.unit === "money" ? f.money(v, "headline") : formatTileValue(f, tile.unit, v, tile.digits));
  const monthOf = (r: Row) => (typeof r["month"] === "string" ? String(r["month"]) : null);
  // the latest month last, whatever order the query returned
  const rows = [...result.rows].sort((a, b) => String(monthOf(a) ?? "").localeCompare(String(monthOf(b) ?? "")));
  const last = rows[rows.length - 1]!;
  // a month column dates the figure; else a query run as of the run's month; else the data window it reads
  const runDated = Object.values(tile.parameters).some((v) => typeof v === "string" && v.includes("{as_of"));
  const period = monthOf(last) ? f.month(monthOf(last)) : runDated && asOf ? f.month(asOf) : asOf ? `Data to ${f.month(asOf)}` : undefined;
  // a KPI is one row, or one row per month: rows of products, segments or repeated months are not a figure
  const months = rows.map(monthOf);
  const onePerMonth = months.every((m) => m !== null) && new Set(months).size === rows.length;
  if (result.truncated) return { value: "n/a", comparison: `The query returns more rows than the tile keeps; a KPI needs one figure` };
  if (rows.length > 1 && !onePerMonth)
    return { value: "n/a", comparison: `The query returns ${f.int(result.rowCount)} rows, not one per month; a KPI needs one figure` };
  // the comparison the tile declares (its first y column, a baseline in the same row); else a year-earlier column
  // on the row; else the earlier month before it
  const declared = tile.y.find((c) => c !== column);
  const yearEarlier = last[`${column}_year_earlier`];
  const lastMonth = monthOf(last);
  const before = rows.length > 1 ? rows[rows.length - 2]! : undefined;
  const prev: Row | undefined =
    declared && last[declared] != null
      ? { [column]: last[declared], month: null }
      : yearEarlier != null
        ? { [column]: yearEarlier, month: lastMonth ? `${Number(lastMonth.slice(0, 4)) - 1}${lastMonth.slice(4)}` : null }
        : before && String(monthOf(before)) < String(lastMonth)
          ? before
          : undefined;
  if (!prev || prev[column] == null || last[column] == null) {
    const snapshot = rows.length === 1 && !lastMonth && !declared;
    return { value: show(last[column]), period, comparison: snapshot ? SNAPSHOT : "No earlier figure in the rows to compare with" };
  }
  const delta = Number(last[column]) - Number(prev[column]);
  const sign = delta > 0 ? "+" : "";
  const deltaText =
    tile.unit === "money"
      ? f.money(delta, "compact")
      : tile.unit === "share"
        ? `${sign}${f.num(delta * 100, 1)} points`
        : tile.unit === "points"
          ? `${sign}${f.num(delta, tile.digits ?? 2)} points`
          : `${sign}${show(delta)}`;
  const text = `${delta > 0 && tile.unit === "money" ? "+" : ""}${deltaText}`;
  if (declared && prev[column] === last[declared]) {
    // against the declared baseline, said as a reader says it and with its level: "−€ 27,6 mln. from € 45,2 mln.
    // before the cut", "+$820.5K from $103.2M a year earlier" (CAU-2203)
    const base = `${show(prev[column])} ${baselineWords(declared)}`;
    if (!/[1-9]/.test(text)) return { value: show(last[column]), period, comparison: `Level with ${base}` };
    return { value: show(last[column]), period, comparison: `${text} from ${base}` };
  }
  const when = monthOf(prev) ? f.month(monthOf(prev)) : yearEarlier != null ? "a year earlier" : "the row before";
  // a change that rounds to nothing is "unchanged", never a signed zero
  if (!/[1-9]/.test(text)) return { value: show(last[column]), period, comparison: `Unchanged from ${when}` };
  return { value: show(last[column]), period, comparison: `${text} from ${when}` };
}

/** A row of KPIs is one surface: each figure is its query's last row, the period the run's data month. */
function KpiRowTile({ rows, results, asOf }: { rows: TileView[][]; results: Map<string, TileResult>; asOf: string | null }) {
  const f = useFmt();
  const panelMonth = asOf ? f.month(asOf) : undefined;
  // "The figures for September 2026" only when every KPI is of that month (its last row's, or the run's)
  const dated = rows.flat().every((t) => Object.values(t.parameters).some((v) => typeof v === "string" && v.includes("{as_of")));
  return (
    <Panel message={asOf && dated ? `The figures for ${f.month(asOf, "long")}` : "The figures"}>
      <div className="space-y-6">
        {rows.map((tiles) => (
          <KpiGrid key={tiles.map((t) => t.tileId).join(":")} tiles={tiles} results={results} asOf={asOf} panelMonth={panelMonth} />
        ))}
      </div>
    </Panel>
  );
}

function KpiGrid({ tiles, results, asOf, panelMonth }: { tiles: TileView[]; results: Map<string, TileResult>; asOf: string | null; panelMonth?: string }) {
  const f = useFmt();
  const columns = { 1: "sm:grid-cols-1", 2: "sm:grid-cols-2", 3: "sm:grid-cols-3", 4: "sm:grid-cols-2 @3xl/page:grid-cols-4" }[Math.min(tiles.length, 4)];
  // a row of KPIs that read one query says where they come from once
  const first = tiles[0];
  const source = (t: TileView) => `${t.queryKey ?? ""}|${t.sql}|${JSON.stringify(t.parameters)}`;
  const shared = tiles.length > 1 && first !== undefined && tiles.every((t) => source(t) === source(first));
  return (
    <div className={`grid grid-cols-1 gap-x-8 gap-y-6 ${columns}`}>
      {tiles.map((tile) => {
        const result = results.get(tile.tileId);
        const k = kpiFigures(f, tile, result, asOf);
        return (
          <div key={tile.tileId} className="min-w-0 space-y-2">
            {k ? (
              <Kpi
                label={tile.title}
                value={k.value}
                period={k.period === panelMonth || k.comparison === SNAPSHOT ? undefined : k.period}
                comparison={k.comparison}
              />
            ) : (
              <div className="rule space-y-2 pt-2">
                <p className="text-sm">{tile.title}</p>
                <TileBody tile={tile} result={result} asOf={asOf} />
              </div>
            )}
            {!shared && <TileProvenance tile={tile} result={result} asOf={asOf} />}
          </div>
        );
      })}
      {shared && first && (
        <div className="col-span-full">
          <TileProvenance tile={first} result={results.get(first.tileId)} asOf={asOf} />
        </div>
      )}
    </div>
  );
}

function ChartTile({ tile, result, asOf }: { tile: TileView; result: TileResult | undefined; asOf: string | null }) {
  const f = useFmt();
  return (
    <Panel message={tile.title} subject={subjectOf(f, tile)}>
      <div className="space-y-2">
        <TileBody tile={tile} result={result} asOf={asOf} />
        <TileProvenance tile={tile} result={result} asOf={asOf} />
      </div>
    </Panel>
  );
}

/** The tiles in the specification's layout: a row of KPIs as one surface, charts up to two abreast, a table the width. */
export function DashboardTiles({ tiles, layout, results, asOf }: { tiles: TileView[]; layout: string[][]; results: TileResult[]; asOf: string | null }) {
  const byId = new Map(tiles.map((t) => [t.tileId, t]));
  const resultById = new Map(results.map((r) => [r.tileId, r]));
  // consecutive rows of KPIs are one surface with one heading
  const groups: { kpi: boolean; rows: TileView[][] }[] = [];
  for (const row of layout) {
    const rowTiles = row.map((id) => byId.get(id)).filter((t): t is TileView => t !== undefined);
    if (rowTiles.length === 0) continue;
    const kpi = rowTiles.every((t) => t.chart === "kpi");
    const last = groups[groups.length - 1];
    if (kpi && last?.kpi) last.rows.push(rowTiles);
    else groups.push({ kpi, rows: [rowTiles] });
  }
  return (
    <div className="space-y-6">
      {groups.map((g) => {
        const key = g.rows.map((r) => r.map((t) => t.tileId).join(":")).join("|");
        if (g.kpi) return <KpiRowTile key={key} rows={g.rows} results={resultById} asOf={asOf} />;
        const rowTiles = g.rows[0] ?? [];
        return (
          <div key={key} className={`grid min-w-0 gap-6 ${rowColumns(rowTiles.length)}`}>
            {rowTiles.map((tile) => (
              <ChartTile key={tile.tileId} tile={tile} result={resultById.get(tile.tileId)} asOf={asOf} />
            ))}
          </div>
        );
      })}
    </div>
  );
}
