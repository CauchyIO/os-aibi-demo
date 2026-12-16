import type { Row } from "@/types/api-types";
import { n, valueLabel } from "./format";

export interface Wide {
  rows: Row[];
  /** Series keys as safe identifiers, in display order. */
  keys: string[];
  /** Human label per key, for legends and headlines. */
  labels: Record<string, string>;
  /** The original series value per key. */
  original: Record<string, string>;
}

export const ident = (s: unknown): string =>
  String(s)
    .replace(/[^a-z0-9]+/gi, "_")
    .replace(/^_|_$/g, "")
    .toLowerCase();

/**
 * Long rows (x, series, value) to wide rows (x, series1, series2, ...) for the chart components.
 * Values that share an (x, series) pair are summed, so a query grained finer than the chart
 * (per product, per origin) aggregates instead of keeping whichever row came last.
 */
export function pivot(rows: Row[], x: string, series: string, value: string, opts: { order?: string[]; seriesOrder?: string[] } = {}): Wide {
  const labels: Record<string, string> = {};
  const original: Record<string, string> = {};
  const byX = new Map<string, Row>();
  for (const r of rows) {
    const k = String(r[x]);
    const s = ident(r[series]);
    labels[s] ??= valueLabel(r[series]);
    original[s] ??= String(r[series]);
    const out = byX.get(k) ?? { [x]: k };
    out[s] = n(out[s]) + n(r[value]);
    byX.set(k, out);
  }
  const keys = Object.keys(labels);
  const seriesOrder = opts.seriesOrder?.map(ident);
  keys.sort((a, b) => (seriesOrder ? seriesOrder.indexOf(a) - seriesOrder.indexOf(b) : labels[a]!.localeCompare(labels[b]!)));
  // every row carries every key so a series that starts late reads as zero, not as a hole
  const out = [...byX.values()].map((r) => {
    for (const k of keys) r[k] = n(r[k]);
    return r;
  });
  const order = opts.order;
  out.sort((a, b) => (order ? order.indexOf(String(a[x])) - order.indexOf(String(b[x])) : String(a[x]).localeCompare(String(b[x]))));
  return { rows: out, keys, labels, original };
}

/** Shares from two measures: pivot numerator and denominator separately, divide per cell. */
export function pivotShare(
  rows: Row[],
  x: string,
  series: string,
  numerator: string,
  denominator: string,
  opts: { order?: string[]; seriesOrder?: string[]; minDenominator?: number } = {},
): Wide {
  const num = pivot(rows, x, series, numerator, opts);
  const den = pivot(rows, x, series, denominator, opts);
  const denByX = new Map(den.rows.map((r) => [String(r[x]), r]));
  const out = num.rows.map((r) => {
    const d = denByX.get(String(r[x]));
    const o: Row = { [x]: r[x] };
    for (const k of num.keys) {
      const dv = n(d?.[k]);
      o[k] = dv >= (opts.minDenominator ?? 1) ? n(r[k]) / dv : null;
    }
    return o;
  });
  return { ...num, rows: out };
}

export function last<T>(rows: T[]): T | undefined {
  return rows[rows.length - 1];
}

export function sumBy(rows: Row[], key: string): number {
  return rows.reduce((s, r) => s + n(r[key]), 0);
}
