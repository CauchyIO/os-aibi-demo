/**
 * The desk's charts: thin wrappers over AppKit's LineChart, BarChart and AreaChart that fix
 * what every chart here shares. Months run left to right in the bank's locale, lines are not
 * smoothed (a monthly figure is a point, not a curve), series carry human labels, the bank's
 * accent means "ours", and red is reserved for money that is late or lost.
 */

import { AreaChart, BarChart, LineChart } from "@databricks/appkit-ui/react";
import type { Row } from "@/types/api-types";
import { useBank } from "@/hooks/use-bank";
import { categoryAxisOptions, humanizeLikeAppKit, monthAxisOptions, useChartTokens, type ChartTokens, type YMin } from "@/lib/chart";
import { valueLabel } from "@/lib/format";

export type Palette = "ours" | "ours-vs-market" | "categories" | "bad" | "cohorts" | ((t: ChartTokens, keys: string[]) => string[]);

/** The categorical ramp without the accent (`--chart-cat-1` is the accent). */
const rest = (t: ChartTokens): string[] => (t.palette.length > 1 ? t.palette.slice(1) : [t.ink, t.muted, t.faint]);

function colorsFor(palette: Palette, t: ChartTokens, keys: string[]): string[] {
  if (typeof palette === "function") return palette(t, keys);
  switch (palette) {
    case "ours":
      return [t.accent, t.muted, t.faint];
    case "ours-vs-market":
      return [t.accent, t.ink, t.muted, t.faint];
    case "bad":
      return [t.bad, t.muted, t.faint];
    case "cohorts":
      return [t.bad, t.ink, t.muted, t.faint, t.accent];
    default:
      // "categories" and anything unnamed: the ramp after the accent, which only `highlight` and "ours" hand out, so
      // no series gets "ours" by sort order; one colour per series, cycling only past the ramp's length
      return keys.map((_, i) => rest(t)[i % rest(t).length]!);
  }
}

/**
 * One series in the bank's accent (or in red, for "the one that is late or lost"), the rest in
 * neutrals that step from dark to light so they can still be told apart.
 */
export const highlight =
  (key: string, tone: "accent" | "bad" = "accent"): Palette =>
  (t, keys) => {
    const rest = [t.ink, t.muted, t.faint, t.palette[3] ?? t.muted, t.palette[5] ?? t.ink, t.palette[4] ?? t.faint];
    let i = 0;
    return keys.map((k) => (k === key ? (tone === "bad" ? t.bad : t.accent) : rest[i++ % rest.length]!));
  };

/**
 * One colour per key wherever it appears: a key takes the ramp colour of its place in `order` (every
 * key the page can draw), so a product keeps its colour across two charts that draw different subsets.
 * "other" is the faint neutral.
 */
export const keyed =
  (order: string[]): Palette =>
  (t, keys) =>
    keys.map((k) => (k === "other" ? t.faint : rest(t)[Math.max(order.indexOf(k), 0) % rest(t).length]!));

interface MonthChartProps {
  rows: Row[];
  /** Field holding the month, "2026-09". */
  x?: string;
  keys: string[];
  labels?: Record<string, string>;
  format: (v: number) => string;
  height?: number;
  palette?: Palette;
  legend?: boolean;
  yMin?: YMin;
  ariaLabel?: string;
}

function useMonthChart({ rows, x = "month", keys, labels, format, palette = "categories", legend }: MonthChartProps, bars: boolean, yMin?: YMin) {
  const { bank, key } = useBank();
  const tokens = useChartTokens(key);
  const months = rows.map((r) => String(r[x]));
  const showLegend = legend ?? keys.length > 1;
  // the legend is drawn below the chart in HTML, which wraps, rather than by ECharts, which pages or clips (CAU-2189)
  const options = monthAxisOptions({ tokens, locale: bank.locale, keys, labels, format, legend: false, months, bars, yMin });
  return { colors: colorsFor(palette, tokens, keys), options, showLegend };
}

/** A legend that wraps onto as many lines as it needs, every series named in full, in the chart's own colours. */
function ChartLegend({ keys, labels = {}, colors }: { keys: string[]; labels?: Record<string, string>; colors: string[] }) {
  return (
    <ul className="flex flex-wrap justify-center gap-x-4 gap-y-1 text-xs text-muted-foreground">
      {keys.map((k, i) => (
        <li key={k} className="flex items-center gap-1.5">
          <span aria-hidden="true" className="inline-block size-2.5 shrink-0 rounded-sm" style={{ backgroundColor: colors[i % colors.length] }} />
          {labels[k] ?? humanizeLikeAppKit(k)}
        </li>
      ))}
    </ul>
  );
}

export function MonthLine(props: MonthChartProps) {
  const { rows, x = "month", keys, format, height = 240, ariaLabel, yMin } = props;
  const { colors, options, showLegend } = useMonthChart(props, false, yMin);
  return (
    <div className="space-y-1">
      <LineChart
        data={rows}
        xKey={x}
        yKey={keys}
        height={height}
        smooth={false}
        showSymbol={false}
        showLegend={false}
        colors={colors}
        options={options}
        valueFormatter={(v) => format(Number(v))}
        ariaLabel={ariaLabel}
      />
      {showLegend && <ChartLegend keys={keys} labels={props.labels} colors={colors} />}
    </div>
  );
}

export function MonthBars(props: MonthChartProps) {
  const { rows, x = "month", keys, format, height = 240, ariaLabel, yMin } = props;
  const { colors, options, showLegend } = useMonthChart(props, true, yMin);
  return (
    <div className="space-y-1">
      <BarChart
        data={rows}
        xKey={x}
        yKey={keys}
        height={height}
        orientation="vertical"
        showLegend={false}
        colors={colors}
        options={options}
        valueFormatter={(v) => format(Number(v))}
        ariaLabel={ariaLabel}
      />
      {showLegend && <ChartLegend keys={keys} labels={props.labels} colors={colors} />}
    </div>
  );
}

/** Stacked areas: for parts of a whole over time (balances by product, cases by type). */
export function MonthArea(props: MonthChartProps) {
  const { rows, x = "month", keys, format, height = 240, ariaLabel, yMin } = props;
  const { colors, options, showLegend } = useMonthChart(props, false, yMin);
  return (
    <div className="space-y-1">
      <AreaChart
        data={rows}
        xKey={x}
        yKey={keys}
        height={height}
        stacked
        smooth={false}
        showSymbol={false}
        showLegend={false}
        colors={colors}
        options={options}
        valueFormatter={(v) => format(Number(v))}
        ariaLabel={ariaLabel}
      />
      {showLegend && <ChartLegend keys={keys} labels={props.labels} colors={colors} />}
    </div>
  );
}

interface CategoryChartProps {
  rows: Row[];
  /** Field holding the category. */
  x: string;
  keys: string[];
  labels?: Record<string, string>;
  categoryLabel?: (c: string) => string;
  format: (v: number) => string;
  height?: number;
  palette?: Palette;
  legend?: boolean;
  ariaLabel?: string;
}

/** Horizontal bars, one per category, in the order the rows arrive. */
export function CategoryBars({
  rows,
  x,
  keys,
  labels,
  categoryLabel = (c) => valueLabel(c),
  format,
  height,
  palette = "ours",
  legend,
  ariaLabel,
}: CategoryChartProps) {
  const { bank, key } = useBank();
  const tokens = useChartTokens(key);
  const categories = rows.map((r) => String(r[x]));
  const showLegend = legend ?? keys.length > 1;
  const options = categoryAxisOptions({ tokens, locale: bank.locale, keys, labels, format, legend: false, categories, categoryLabel });
  const h = height ?? Math.max(120, 28 * categories.length * Math.max(1, keys.length * 0.7) + 24);
  const colors = colorsFor(palette, tokens, keys);
  return (
    <div className="space-y-1">
      <BarChart
        data={rows}
        xKey={x}
        yKey={keys}
        height={h}
        orientation="horizontal"
        showLegend={false}
        colors={colors}
        options={options}
        valueFormatter={(v) => format(Number(v))}
        ariaLabel={ariaLabel}
      />
      {showLegend && <ChartLegend keys={keys} labels={labels} colors={colors} />}
    </div>
  );
}
