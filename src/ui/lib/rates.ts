/**
 * Pure helpers for the titles that state a rate or growth message (CAU-2197): the last run of policy-rate moves in one
 * direction, and a deposit book's growth split into what acquired books brought and what the bank grew itself.
 */

import { n } from "@/lib/format";
import type { Row } from "@/types/api-types";

export interface RateRun {
  /** +1 for a run of rises, -1 for a run of cuts. */
  direction: 1 | -1;
  /** The rate before the run's first move, and its month. */
  from: number;
  fromMonth: string;
  /** The rate after the last move. */
  to: number;
  /** The months of the run's first and last move, and how many moves it holds. */
  firstMove: string;
  lastMove: string;
  moves: number;
}

/**
 * The last run of moves in one direction in a monthly series, flat months between them included: a policy rate at
 * 2.00% in May 2026, 2.25% from June and 2.50% from September is one run of rises from 2.00 to 2.50, June to September.
 * Null when the series never moves.
 */
export function lastRun(rows: { month: string; value: number }[]): RateRun | null {
  const moves = rows.flatMap((r, i) => (i > 0 && r.value !== rows[i - 1]!.value ? [i] : []));
  const lastMove = moves[moves.length - 1];
  if (lastMove === undefined) return null;
  const sign = (i: number): 1 | -1 => (rows[i]!.value > rows[i - 1]!.value ? 1 : -1);
  const direction = sign(lastMove);
  let first = lastMove;
  let count = 1;
  for (let k = moves.length - 2; k >= 0 && sign(moves[k]!) === direction; k--) {
    first = moves[k]!;
    count++;
  }
  return {
    direction,
    from: rows[first - 1]!.value,
    fromMonth: rows[first - 1]!.month,
    to: rows[rows.length - 1]!.value,
    firstMove: rows[first]!.month,
    lastMove: rows[lastMove]!.month,
    moves: count,
  };
}

export interface GrowthSplit {
  /** The book at the first and the last month. */
  first: number;
  last: number;
  /** What the acquired books (origin `acquired:<bank>`) hold at the last month; they held nothing before they joined. */
  acquired: number;
  /** Legacy and new customers' growth over the window, as a share of the first month. */
  ownGrowth: number;
}

/**
 * A deposit book's growth over the window split by origin, from rows of month, origin and balance (a bank's
 * deposits by origin): a book that "grew 53.6%" mostly by acquisition, so the title says what the acquired books
 * hold and what legacy and new customers grew. Null without rows.
 */
export function growthByOrigin(rows: Row[]): GrowthSplit | null {
  if (!rows.length) return null;
  const months = [...new Set(rows.map((r) => String(r["month"])))].sort();
  const firstMonth = months[0]!;
  const lastMonth = months[months.length - 1]!;
  const sum = (month: string, acquired: boolean) =>
    rows.filter((r) => r["month"] === month && String(r["origin"]).startsWith("acquired:") === acquired).reduce((s, r) => s + n(r["balance"]), 0);
  const ownFirst = sum(firstMonth, false);
  const ownLast = sum(lastMonth, false);
  const acquiredFirst = sum(firstMonth, true);
  const acquired = sum(lastMonth, true) - acquiredFirst;
  return {
    first: ownFirst + acquiredFirst,
    last: ownLast + acquired + acquiredFirst,
    acquired,
    ownGrowth: ownFirst > 0 ? (ownLast - ownFirst) / ownFirst : 0,
  };
}
