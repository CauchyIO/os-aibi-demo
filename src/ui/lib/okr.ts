/**
 * The OKR page's words for a key result that need no React: the value in its unit, the status words, the month that
 * decided a status, and the heading (CAU-2197 moved them here so a test can run them over every key result).
 */

import type { Fmt } from "@/hooks/use-fmt";
import { perThousand } from "@/lib/format";
import type { OkrKeyResultResult, OkrStatus, OkrUnit } from "@/types/okr-types";

export const STATUS_TEXT: Record<OkrStatus, string> = {
  on_track: "On track",
  behind: "Behind",
  breached: "Breached",
  at_baseline: "At baseline",
  unknown: "Not measured",
};
/** A key result's value in its unit, through the bank's formatters. */
export function formatUnit(f: Fmt, unit: OkrUnit, value: number | null | undefined, digits?: number): string {
  if (value === null || value === undefined) return "n/a";
  switch (unit) {
    case "money":
      // the desk's compact money: "€ 17,6 mln.", "$4.1M", "$57.3K"; the Cauchy desk writes under a million in full
      return f.money(value, "compact");
    case "count":
      return f.int(value);
    case "share":
      return f.pct(value, digits ?? 1);
    case "points":
      return f.pctPoints(value, digits ?? 2);
    case "per_1000":
      return `${f.num(value, digits ?? 2)} ${perThousand(f.locale)}`;
    case "bps":
      return `${f.num(value, digits ?? 1)} bps`;
    default:
      return f.num(value, digits ?? 2);
  }
}

/** A judged month's own status under the rule, as the evaluator judges each month (`bookdesk/okr/compute.py`). */
function monthStatus(kr: OkrKeyResultResult, value: number | null | undefined, expected: number | null | undefined): OkrStatus {
  if (value === null || value === undefined) return "unknown";
  const rule = kr.status_rule;
  const better = (a: number, b: number) => (kr.direction === "higher" ? a >= b : a <= b);
  if (rule.kind === "glide") {
    const line = expected ?? kr.baseline.value;
    if (better(value, line)) return "on_track";
    return Math.abs(value - line) > (rule.tolerance ?? 0) ? "breached" : "behind";
  }
  if (rule.breached_at !== undefined && better(rule.breached_at, value)) return "breached";
  if (rule.on_track_at !== undefined && better(value, rule.on_track_at)) return "on_track";
  return "behind";
}

/**
 * The month that decided a status, when it is not the as-of month: a rule that judges each of the last
 * months is breached (or behind) by its worst month, which may be an earlier one ("breached in Jul 2026").
 */
export function decidedIn(kr: OkrKeyResultResult): string | null {
  if (kr.status_rule.judge !== "each" || kr.judged.length < 2 || (kr.status !== "breached" && kr.status !== "behind")) return null;
  const deciding = kr.judged.filter((m) => monthStatus(kr, m.value, m.expected) === kr.status).map((m) => m.month);
  return deciding.length && !deciding.includes(kr.as_of) ? (deciding[deciding.length - 1] ?? null) : null;
}

/** A gap in the key result's unit; a gap between two shares or two rates is in points ("1.2 points"), never a percent of a percent. */
function gapWords(f: Fmt, kr: OkrKeyResultResult, gap: number): string {
  // fixed decimals, as the levels beside them are written ("0,10 points above the 0,45%", not "0,1 points")
  const fixed = (v: number, digits: number) => new Intl.NumberFormat(f.locale, { minimumFractionDigits: digits, maximumFractionDigits: digits }).format(v);
  if (kr.unit === "share") return `${fixed(gap * 100, kr.digits ?? 1)} points`;
  if (kr.unit === "points") return `${fixed(gap, kr.digits ?? 2)} points`;
  return formatUnit(f, kr.unit, gap, kr.digits);
}

/** The judged months that carry a value; a rule judged on the mean judges their mean once. */
const present = (kr: OkrKeyResultResult) => kr.judged.filter((j) => j.value !== null && j.value !== undefined);
const meanOf = (xs: number[]) => xs.reduce((a, b) => a + b, 0) / Math.max(xs.length, 1);
const onMean = (kr: OkrKeyResultResult) => kr.status_rule.judge === "mean" && present(kr).length > 1;

/** The figure the status is judged on: the mean of the judged months for a rule on their mean, else the as-of value. */
export function judgedValue(kr: OkrKeyResultResult): number | null {
  if (onMean(kr)) return meanOf(present(kr).map((j) => j.value as number));
  return kr.value;
}

/**
 * The level the status is judged against now, as the evaluator judges it (`bookdesk/okr/compute.py` `status_of`):
 * the glide line at the as-of month (its mean over the judged months for a rule on their mean), or the threshold
 * rule's figure that decided it, the breach level for a breached key result and the on-track level otherwise; null
 * when the rule names neither.
 */
export function judgedAgainst(kr: OkrKeyResultResult): number | null {
  const rule = kr.status_rule;
  if (rule.kind !== "glide") return (kr.status === "breached" ? rule.breached_at : rule.on_track_at) ?? null;
  if (onMean(kr)) return meanOf(present(kr).map((j) => j.expected ?? kr.baseline.value));
  return kr.judged[kr.judged.length - 1]?.expected ?? kr.baseline.value;
}

/** What the heading calls the level `judgedAgainst` returns: the line, the on-track level or the breach level. */
export function levelWord(kr: OkrKeyResultResult, status: OkrStatus = kr.status): string {
  if (kr.status_rule.kind === "glide") return "line";
  return status === "breached" ? "breach level" : "on-track level";
}

/**
 * A level as the heading writes it, so a gap taken from it is the gap a reader computes from the figures shown: a
 * count's glide line of 44.5 reads "45", and the gap is taken from 45 (CAU-2197, the integrity critic's must).
 */
function asShown(kr: OkrKeyResultResult, v: number): number {
  const round = (x: number, d: number) => Math.round(x * 10 ** d) / 10 ** d;
  if (kr.unit === "count") return Math.round(v);
  if (kr.unit === "share") return round(v, (kr.digits ?? 1) + 2);
  if (kr.unit === "points" || kr.unit === "per_1000") return round(v, kr.digits ?? 2);
  if (kr.unit === "bps") return round(v, kr.digits ?? 1);
  return v;
}

/**
 * The heading: where the value sits against what the status is judged on (the glide line, or the on-track figure),
 * above or below it, then the nearest target; or the month that decided the status when it is an earlier one. So
 * the heading never reads "above the target" beside Behind (CAU-2197).
 */
export function headline(f: Fmt, kr: OkrKeyResultResult): string {
  if (kr.error || kr.value === null) return `${kr.title}: not measured at ${f.month(kr.as_of)}`;
  const u = (v: number | null | undefined) => formatUnit(f, kr.unit, v, kr.digits);
  const decided = decidedIn(kr);
  if (decided) {
    // an earlier judged month decided the status: lead with it, so the heading never reads "solved" beside "Breached"
    const m = kr.judged.find((j) => j.month === decided);
    const rule = kr.status_rule;
    const line = rule.kind === "glide" ? (m?.expected ?? null) : kr.status === "breached" ? rule.breached_at : rule.on_track_at;
    return `${kr.title}: ${STATUS_TEXT[kr.status].toLowerCase()} in ${f.month(decided)} at ${u(m?.value)} against the ${u(line)} ${levelWord(kr)}; ${u(kr.value)} at ${f.month(kr.as_of)}`;
  }
  const nearest = [...kr.targets].sort((a, b) => a.horizon.localeCompare(b.horizon))[0];
  const level = kr.status === "at_baseline" ? null : judgedAgainst(kr);
  // the nearest target, unless it is the very level the heading has just named
  const target = nearest && (level === null || Math.abs(nearest.value - level) > 1e-9) ? `; target ${u(nearest.value)} for ${f.month(nearest.horizon)}` : "";
  // the baseline month itself: nothing has been judged yet, so the heading gives the value and where it is going
  if (kr.status === "at_baseline") return `${kr.title}: ${u(kr.value)} at ${f.month(kr.as_of)}, the baseline${target}`;
  const raw = judgedAgainst(kr);
  const value = asShown(kr, judgedValue(kr) ?? kr.value);
  if (raw === null) return `${kr.title}: ${u(kr.value)} at ${f.month(kr.as_of)}${target}`;
  const against = asShown(kr, raw);
  const what = levelWord(kr);
  // a rule on the mean of the last months is judged on that mean: the heading says so and gives the month's value after it
  const subject = onMean(kr) ? `the ${present(kr).length}-month mean, ${u(value)}, is ` : "";
  const when = onMean(kr) ? `; ${u(kr.value)} at ${f.month(kr.as_of)}` : ` at ${f.month(kr.as_of)}`;
  const gap = value - against;
  if (Math.abs(gap) < 1e-9) return `${kr.title}: ${subject}at the ${u(against)} ${what}${when}${target}`;
  return `${kr.title}: ${subject}${gapWords(f, kr, Math.abs(gap))} ${gap > 0 ? "above" : "below"} the ${u(against)} ${what}${when}${target}`;
}
