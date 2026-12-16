/** Formatters bound to the current bank's locale and currency, so pages never pass them around. */

import { useMemo } from "react";
import { dateLabel, int, money, monthLabel, num, pct, pctPoints, whenLabel, type MoneyMode } from "@/lib/format";
import { useBank } from "./use-bank";

export function useFmt() {
  const { bank } = useBank();
  return useMemo(
    () => ({
      bank,
      locale: bank.locale,
      money: (v: unknown, mode: MoneyMode = "compact") => money(v, bank, mode),
      int: (v: unknown) => int(v, bank.locale),
      num: (v: unknown, digits = 1) => num(v, digits, bank.locale),
      pct: (share: unknown, digits = 1) => pct(share, digits, bank.locale),
      pctPoints: (points: unknown, digits = 2) => pctPoints(points, digits, bank.locale),
      month: (m: unknown, style: "short" | "long" = "short") => monthLabel(m, bank.locale, style),
      date: (d: unknown) => dateLabel(d, bank.locale),
      when: (ts: unknown) => whenLabel(ts, bank.locale),
    }),
    [bank],
  );
}

export type Fmt = ReturnType<typeof useFmt>;
