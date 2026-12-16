// The OKR page's own figures for CAU-2155: the client's `formatUnit` and `StatusBadge`
// (src/ui/pages/okr.tsx) applied to every key result of okr-2026-09.json, the evaluated domains
// of every bank at 2026-09, so the mail can be held to the strings a reader sees on the page.
// The formatter object is the one `useFmt` returns (src/ui/hooks/use-fmt.ts), built from the
// same src/ui/lib/format.ts functions for the bank's profile, since the hook needs React.
//
//   npx --prefix src tsx tests/bookdesk/okr/fixtures/capture_page_figures.mjs tests/bookdesk/okr/fixtures
//
// Two more arguments name another input in the same shape and the output file, for a live check
// against what a deployed app's /api/okr/<domain> returns (CAU-2155's live evidence).
//
// It writes page-figures-2026-09.json: per bank, domain and key result the value, the baseline,
// the threshold or glide figures, the targets, the progress, the month labels, the status word and
// the heading (`headline`, the figure that decided the status; the mail's summary rows, CAU-2214).
import { readFileSync, writeFileSync } from "node:fs";
import { join, resolve } from "node:path";
import { pathToFileURL } from "node:url";

const root = process.cwd();
const out = resolve(process.argv[2] ?? ".");
const input = process.argv[3] ?? join(out, "okr-2026-09.json");
const output = process.argv[4] ?? join(out, "page-figures-2026-09.json");
const load = (p) => import(pathToFileURL(join(root, p)).href);
const { formatUnit, headline, StatusBadge } = await load("src/ui/pages/okr.tsx");
const { int, money, monthLabel, num, pct, pctPoints } = await load("src/ui/lib/format.ts");
// each bank's profile from its app folder (src/apps/<bank>/profile.json)
const PROFILES = Object.fromEntries(
  ["cauchy"].map((bank) => [bank, JSON.parse(readFileSync(join(root, "src", "apps", bank, "profile.json"), "utf-8"))]),
);
const { createElement } = await import("react");
const { renderToStaticMarkup } = await import("react-dom/server");

const makeFmt = (bank) => ({
  bank,
  locale: bank.locale,
  money: (v, mode = "compact") => money(v, bank, mode),
  int: (v) => int(v, bank.locale),
  num: (v, digits = 1) => num(v, digits, bank.locale),
  pct: (share, digits = 1) => pct(share, digits, bank.locale),
  pctPoints: (points, digits = 2) => pctPoints(points, digits, bank.locale),
  month: (m, style = "short") => monthLabel(m, bank.locale, style),
});
const statusWord = (status) => renderToStaticMarkup(createElement(StatusBadge, { status })).replace(/<[^>]+>/g, "");

const oracle = JSON.parse(readFileSync(input, "utf8"));
const banks = {};
for (const [bank, { domains }] of Object.entries(oracle.banks)) {
  const f = makeFmt(PROFILES[bank]);
  const fmt = (kr, v) => formatUnit(f, kr.unit, v, kr.digits);
  banks[bank] = {};
  for (const [domain, d] of Object.entries(domains)) {
    banks[bank][domain] = d.key_results.map((kr) => {
      const rule = kr.status_rule;
      const line = kr.judged[kr.judged.length - 1]?.expected ?? null;
      return {
        key: kr.key,
        as_of: f.month(kr.as_of),
        value: fmt(kr, kr.value),
        baseline: fmt(kr, kr.baseline.value),
        baseline_as_of: f.month(kr.baseline.as_of),
        on_track_at: rule.kind === "glide" ? fmt(kr, line) : fmt(kr, rule.on_track_at),
        breached_at: rule.kind === "glide" ? fmt(kr, rule.tolerance) : fmt(kr, rule.breached_at),
        targets: [...kr.targets].sort((a, b) => a.horizon.localeCompare(b.horizon)).map((t) => ({ horizon: f.month(t.horizon), value: fmt(kr, t.value) })),
        progress: kr.progress === null ? null : f.pct(kr.progress, 0),
        status: statusWord(kr.status),
        headline: headline(f, kr),
      };
    });
  }
}
// Beyond the 49 key results: every unit over values the configurations may reach next (compact
// money in both locales, negatives, rounding edges), so the Python twin is held to more than today's book.
const PROBES = [0, 0.004, 0.05, 0.125, 0.5, 1, 1.25, 2.345, 9.995, 12, 99.5, 1234.5, -0.5, -12.25, -668390, 999999, 9999999, 10000000, 12345678, -15349999, 99950000, 999949999, 1250000000, -2.5e9];
const UNITS = [["money"], ["count"], ["share"], ["share", 0], ["share", 2], ["points"], ["points", 3], ["per_1000"], ["bps"], ["bps", 0], ["number"], ["number", 0]];
const probes = {};
for (const bank of Object.keys(oracle.banks)) {
  const f = makeFmt(PROFILES[bank]);
  probes[bank] = UNITS.flatMap(([unit, digits]) => PROBES.map((value) => ({ unit, digits: digits ?? null, value, text: formatUnit(f, unit, value, digits) })));
}

const meta = { source: "okr-2026-09.json", as_of: oracle.meta.as_of, captured: new Date().toISOString().slice(0, 10) };
writeFileSync(output, `${JSON.stringify({ meta, banks, probes }, null, 1)}\n`);
console.log(`wrote ${Object.values(banks).reduce((n, b) => n + Object.values(b).flat().length, 0)} key results`);
