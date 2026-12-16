// CAU-2197: the OKR heading agrees with the badge beside it. For every key result of the bank at 2026-09
// (tests/bookdesk/okr/fixtures/okr-2026-09.json, the evaluator's output), the heading names what the status is judged
// on (the glide line now, or the on-track figure) and puts the value on the side the status implies.
import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import type { Fmt } from "@/hooks/use-fmt";
import { dateLabel, int, money, monthLabel, num, pct, pctPoints, whenLabel } from "@/lib/format";
import type { OkrDomainResult, OkrKeyResultResult } from "@/types/okr-types";
import { decidedIn, formatUnit, headline, judgedAgainst, judgedValue, levelWord } from "@/lib/okr";

const read = (path: string) => readFileSync(new URL(path, import.meta.url), "utf-8");
const oracle: { banks: Record<string, { domains: Record<string, OkrDomainResult> }> } = JSON.parse(
  read("../../../tests/bookdesk/okr/fixtures/okr-2026-09.json"),
);

function fmtFor(bankKey: string): Fmt {
  const bank = JSON.parse(read(`../../apps/${bankKey}/profile.json`));
  return {
    bank,
    locale: bank.locale,
    money: (v, mode = "compact") => money(v, bank, mode),
    int: (v) => int(v, bank.locale),
    num: (v, digits = 1) => num(v, digits, bank.locale),
    pct: (share, digits = 1) => pct(share, digits, bank.locale),
    pctPoints: (points, digits = 2) => pctPoints(points, digits, bank.locale),
    month: (m, style = "short") => monthLabel(m, bank.locale, style),
    date: (d) => dateLabel(d, bank.locale),
    when: (ts) => whenLabel(ts, bank.locale),
  };
}

const cases: [string, string, OkrKeyResultResult][] = Object.entries(oracle.banks).flatMap(([bank, { domains }]) =>
  Object.entries(domains).flatMap(([domain, d]) => d.key_results.map((kr): [string, string, OkrKeyResultResult] => [bank, `${domain} ${kr.key}`, kr])),
);

describe("the OKR heading", () => {
  it("covers every key result of the bank", () => {
    // the bank keys come from the evaluator's output: the shared UI names no bank
    expect(new Set(cases.map(([bank]) => bank)).size).toBe(1);
    expect(cases.length).toBe(29);
  });

  it.each(cases)("%s %s: the side it names agrees with the status", (bank, _name, kr) => {
    const f = fmtFor(bank);
    const text = headline(f, kr);
    if (kr.error || kr.value === null) {
      expect(text).toContain("not measured");
      return;
    }
    if (decidedIn(kr)) {
      expect(text).toContain(`${kr.status === "breached" ? "breached" : "behind"} in `);
      return;
    }
    if (kr.status === "at_baseline") {
      expect(text).toContain(", the baseline");
      return;
    }
    const against = judgedAgainst(kr);
    if (against === null) return;
    // the figure the status is judged on is the one the heading names
    expect(text).toContain(`the ${formatUnit(f, kr.unit, against, kr.digits)} ${levelWord(kr)}`);
    // a breached threshold is read against the level that breached it
    if (kr.status_rule.kind === "threshold" && kr.status === "breached") expect(levelWord(kr)).toBe("breach level");

    // the value judged is the mean of the judged months for a rule on their mean, and the heading names it
    const value = judgedValue(kr);
    if (value !== kr.value) expect(text).toContain(`mean, ${formatUnit(f, kr.unit, value, kr.digits)}, is`);
    // a count's gap is the difference of the figures shown ("6 above the 45 line" under 50 and 45 was off by one)
    if (kr.unit === "count") {
      const gap = Number(/: (?:the \d+-month mean, [^,]+, is )?([\d.,]+) (?:above|below) the/.exec(text)?.[1]?.replace(/[.,]/g, ""));
      expect(gap).toBe(Math.abs(Math.round(value ?? 0) - Math.round(against)));
    }
    const better = kr.direction === "higher" ? "above" : "below";
    const worse = kr.direction === "higher" ? "below" : "above";
    if (kr.status === "on_track") expect(text).not.toMatch(new RegExp(` ${worse} the `));
    if (kr.status === "behind" || kr.status === "breached") {
      expect(text).toMatch(new RegExp(` ${worse} the `));
      expect(text).not.toMatch(new RegExp(` ${better} the `));
    }
  });
});
