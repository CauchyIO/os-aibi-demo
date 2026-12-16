/**
 * Chart plumbing shared by the chart components: the colour tokens ECharts can use, and the
 * ECharts option overrides that give every chart on the desk the same axes, legend and tooltip.
 * AppKit merges `options` shallowly, so each override here replaces a whole top-level key.
 */

import { useMemo } from "react";
import { monthLabel } from "./format";

export interface ChartTokens {
  accent: string;
  ink: string;
  muted: string;
  faint: string;
  bad: string;
  warn: string;
  good: string;
  axisLabel: string;
  axisTitle: string;
  grid: string;
  tooltipBg: string;
  /** The bank's text face (`--font-sans`), so chart labels are set in the desk's typeface, not ECharts' default. */
  fontFamily: string;
  palette: string[];
}

const FALLBACK: ChartTokens = {
  accent: "hsla(24, 89%, 48%, 1)",
  ink: "hsla(240, 10%, 22%, 1)",
  muted: "hsla(240, 5%, 62%, 1)",
  faint: "hsla(240, 5%, 80%, 1)",
  bad: "hsla(12, 70%, 42%, 1)",
  warn: "hsla(42, 80%, 42%, 1)",
  good: "hsla(152, 40%, 36%, 1)",
  axisLabel: "hsla(240, 6%, 46%, 1)",
  axisTitle: "hsla(240, 10%, 22%, 1)",
  grid: "hsla(60, 6%, 90%, 1)",
  tooltipBg: "hsla(0, 0%, 100%, 1)",
  fontFamily: "system-ui, sans-serif",
  palette: [],
};

export function readChartTokens(): ChartTokens {
  if (typeof document === "undefined") return { ...FALLBACK, palette: [FALLBACK.accent, FALLBACK.ink, FALLBACK.muted] };
  const css = getComputedStyle(document.documentElement);
  const read = (name: string, fallback: string) => css.getPropertyValue(name).trim() || fallback;
  const t: ChartTokens = {
    accent: read("--chart-accent", FALLBACK.accent),
    ink: read("--chart-ink", FALLBACK.ink),
    muted: read("--chart-muted", FALLBACK.muted),
    faint: read("--chart-faint", FALLBACK.faint),
    bad: read("--chart-bad", FALLBACK.bad),
    warn: read("--chart-warn", FALLBACK.warn),
    good: read("--chart-good", FALLBACK.good),
    axisLabel: read("--chart-axis-label", FALLBACK.axisLabel),
    axisTitle: read("--chart-axis-title", FALLBACK.axisTitle),
    grid: read("--chart-grid", FALLBACK.grid),
    tooltipBg: read("--chart-tooltip-bg", FALLBACK.tooltipBg),
    fontFamily: read("--font-sans", FALLBACK.fontFamily),
    palette: [],
  };
  t.palette = Array.from({ length: 8 }, (_, i) => read(`--chart-cat-${i + 1}`, FALLBACK.muted));
  return t;
}

/** Tokens for the current bank; `bankKey` only forces a re-read when the bank changes. */
export function useChartTokens(bankKey: string): ChartTokens {
  // biome-ignore lint/correctness/useExhaustiveDependencies: the tokens live in CSS and change only with the bank, so the key is the trigger
  return useMemo(() => readChartTokens(), [bankKey]);
}

/** AppKit names a series by humanising its key; this mirrors that so legends can map back to our labels. */
export function humanizeLikeAppKit(name: string): string {
  return name
    .replace(/([A-Z]+)([A-Z][a-z])/g, "$1 $2")
    .replace(/([a-z])([A-Z])/g, "$1 $2")
    .replace(/_/g, " ")
    .replace(/\s+/g, " ")
    .toLowerCase()
    .replace(/\b\w/g, (l) => l.toUpperCase())
    .trim();
}

interface TooltipParam {
  axisValueLabel?: string;
  axisValue?: string;
  marker?: string;
  seriesName?: string;
  value?: unknown;
  name?: string;
}

export interface AxisOptionsInput {
  tokens: ChartTokens;
  locale: string;
  /** Series keys as they appear in the rows, for the legend and tooltip mapping. */
  keys: string[];
  labels?: Record<string, string>;
  format: (v: number) => string;
  legend: boolean;
}

function legendAndTooltip({ tokens, keys, labels = {}, format, legend }: AxisOptionsInput, xLabel: (v: string) => string) {
  const display: Record<string, string> = {};
  for (const k of keys) display[humanizeLikeAppKit(k)] = labels[k] ?? humanizeLikeAppKit(k);
  const name = (s: string | undefined) => (s ? (display[s] ?? s) : "");
  return {
    legend: legend
      ? {
          type: "scroll", // one line whatever the width; pages instead of wrapping over the axis
          bottom: 0,
          left: "center",
          icon: "roundRect",
          itemWidth: 10,
          itemHeight: 10,
          itemGap: 16,
          formatter: (s: string) => name(s),
          textStyle: { color: tokens.axisTitle, fontSize: 12, fontFamily: tokens.fontFamily },
          pageIconColor: tokens.ink,
          pageIconInactiveColor: tokens.faint,
          pageTextStyle: { color: tokens.axisLabel, fontFamily: tokens.fontFamily },
        }
      : undefined,
    tooltip: {
      trigger: "axis",
      backgroundColor: tokens.tooltipBg,
      borderColor: tokens.grid,
      textStyle: { color: tokens.ink, fontSize: 12, fontFamily: tokens.fontFamily },
      formatter: (params: TooltipParam | TooltipParam[]) => {
        const list = Array.isArray(params) ? params : [params];
        const head = xLabel(String(list[0]?.axisValueLabel ?? list[0]?.axisValue ?? list[0]?.name ?? ""));
        const lines = list
          // a gap (null, or NaN, which the charts pass for "no value this month") is left out of the tooltip
          .filter((p) => p.value != null && !Number.isNaN(p.value) && !(Array.isArray(p.value) && (p.value[1] == null || Number.isNaN(p.value[1]))))
          .map((p) => {
            const v = Array.isArray(p.value) ? p.value[1] : p.value;
            return `${p.marker ?? ""} ${name(p.seriesName)}: <b>${typeof v === "number" ? format(v) : String(v)}</b>`;
          });
        return [`<div style="margin-bottom:4px">${head}</div>`, ...lines].join("<br/>");
      },
    },
  };
}

/** Where a value axis starts: a number, the data's minimum, or the minimum rounded down to a round step. */
export type YMin = number | "dataMin" | "nice";

/**
 * A round floor for a value axis that does not start at zero: the data's minimum rounded down to a step of 1, 2, 2.5
 * or 5 times a power of ten, about a quarter of the data's span, so the axis reads "8,500" rather than "8,573"
 * (CAU-2197, the OKR sparklines).
 */
export function niceFloor(min: number, max: number): number {
  if (!Number.isFinite(min) || !Number.isFinite(max)) return min;
  const span = max - min;
  const raw = span > 0 ? span / 4 : Math.abs(min) / 10 || 1;
  const mag = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 2.5, 5, 10].map((k) => k * mag).find((x) => x >= raw) ?? 10 * mag;
  return Number((Math.floor(min / step) * step).toPrecision(12));
}

/** Vertical cartesian chart with months on the x-axis, in order, with no axis names. */
export function monthAxisOptions(input: AxisOptionsInput & { months: string[]; bars?: boolean; yMin?: YMin }): Record<string, unknown> {
  const { tokens, locale, format, legend, months, bars = false, yMin } = input;
  const xLabel = (m: string) => monthLabel(m, locale);
  const yAxis: Record<string, unknown> = {
    type: "value",
    axisLabel: { color: tokens.axisLabel, fontSize: 11, fontFamily: tokens.fontFamily, formatter: (v: number) => format(v) },
    splitLine: { lineStyle: { color: tokens.grid } },
    axisLine: { show: false },
    axisTick: { show: false },
  };
  if (yMin === "nice") yAxis["min"] = (extent: { min: number; max: number }) => niceFloor(extent.min, extent.max);
  else if (yMin !== undefined) yAxis["min"] = yMin;
  return {
    textStyle: { fontFamily: tokens.fontFamily },
    grid: { left: 8, right: 40, top: 12, bottom: legend ? 36 : 8, containLabel: true },
    xAxis: {
      type: "category",
      data: months,
      boundaryGap: bars,
      axisLabel: { color: tokens.axisLabel, fontSize: 11, fontFamily: tokens.fontFamily, hideOverlap: true, formatter: (v: string) => xLabel(v) },
      axisTick: { show: false },
      axisLine: { lineStyle: { color: tokens.grid } },
    },
    yAxis,
    ...legendAndTooltip(input, xLabel),
  };
}

/** Horizontal bars for a list of categories, longest label visible, no axis names. */
export function categoryAxisOptions(input: AxisOptionsInput & { categories: string[]; categoryLabel: (c: string) => string }): Record<string, unknown> {
  const { tokens, format, legend, categories, categoryLabel } = input;
  return {
    textStyle: { fontFamily: tokens.fontFamily },
    grid: { left: 8, right: 40, top: 8, bottom: legend ? 36 : 8, containLabel: true },
    xAxis: {
      type: "value",
      axisLabel: { color: tokens.axisLabel, fontSize: 11, fontFamily: tokens.fontFamily, hideOverlap: true, formatter: (v: number) => format(v) },
      splitLine: { lineStyle: { color: tokens.grid } },
      axisLine: { show: false },
      axisTick: { show: false },
    },
    yAxis: {
      type: "category",
      data: categories,
      inverse: true,
      axisLabel: {
        color: tokens.axisTitle,
        fontSize: 12,
        fontFamily: tokens.fontFamily,
        width: 180,
        overflow: "truncate",
        formatter: (c: string) => categoryLabel(c),
      },
      axisTick: { show: false },
      axisLine: { lineStyle: { color: tokens.grid } },
    },
    ...legendAndTooltip(input, categoryLabel),
  };
}
