// The parity oracle of CAU-2173: the TypeScript OKR module at commit 2167673 (CAU-2153's head
// before its rebase, with the Express server, the Node DuckDB driver and server/okr/ still there).
// Not runnable on this branch; run it inside a worktree of that commit with the generated data:
//
//   git worktree add --detach <tmp> 2167673 && cd <tmp> && npm ci
//   mkdir -p data/out && cp <repo>/data/out/cauchy.duckdb data/out/
//   MODEL_PROVIDER=none npx tsx <repo>/tests/bookdesk/okr/fixtures/capture_oracle.mjs <repo>/tests/bookdesk/okr/fixtures
//
// It writes okr-2026-09.json (what GET /api/okr and GET /api/okr/<domain>?as_of=2026-09 return per
// bank, through the real Express app), baselines.json (every key result evaluated at its baseline
// month, and glide key results the month after) and errors.json (the loader's message per bad input).
import { mkdtempSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { pathToFileURL } from "node:url";

const root = process.cwd();
const out = resolve(process.argv[2] ?? ".");
const load = (p) => import(pathToFileURL(join(root, p)).href);
const { DATA_OUT_DIR, OKR_DIR, QUERIES_DIR } = await load("server/config.ts");
const { createServer } = await load("server/server.ts");
const { DuckDbQueryService, defaultDuckDbPaths } = await load("server/data/duckdb-query-service.ts");
const { loadQueries } = await load("server/data/sql-files.ts");
const { evaluateKeyResult } = await load("server/okr/evaluate.ts");
const { shiftMonth } = await load("server/okr/compute.ts");
const { loadOkr, parseOkrConfig } = await load("server/okr/load.ts");
const request = (await import(pathToFileURL(join(root, "node_modules/supertest/index.js")).href)).default;

const AS_OF = "2026-09";
const meta = { commit: "2167673", as_of: AS_OF, captured: new Date().toISOString().slice(0, 10) };
const write = (name, body) => writeFileSync(join(out, name), `${JSON.stringify({ meta, ...body }, null, 1)}\n`);

// 1. the wire, through the real app
const tmp = mkdtempSync(join(tmpdir(), "okr-oracle-"));
const { app, service, store } = await createServer({ stateDb: join(tmp, "state.duckdb"), reportsDir: join(tmp, "reports") });
const banks = {};
for (const bank of ["cauchy"]) {
  const summary = (await request(app).get("/api/okr").set("x-bank-profile", bank)).body;
  const domains = {};
  for (const d of summary) {
    const res = await request(app).get(`/api/okr/${d.domain}?as_of=${AS_OF}`).set("x-bank-profile", bank);
    if (res.status !== 200) throw new Error(`${bank} ${d.domain}: ${res.status}`);
    domains[d.domain] = res.body;
  }
  banks[bank] = { summary, domains };
}
const missing = await request(app).get("/api/okr/treasury").set("x-bank-profile", "cauchy");
write("okr-2026-09.json", { banks, not_found: { bank: "cauchy", domain: "treasury", status: missing.status, body: missing.body } });
await service.close();
store.close();

// 2. every baseline, recomputed at its own month (and the month after, for a glide rule)
const queries = loadQueries(QUERIES_DIR);
const configs = loadOkr(OKR_DIR, queries);
const duck = new DuckDbQueryService(defaultDuckDbPaths(DATA_OUT_DIR), queries);
const baselines = [];
for (const bank of ["cauchy"]) {
  for (const d of configs[bank].domains) {
    for (const k of d.key_results) {
      const run = (key, p) => duck.runQuery(bank, key, p);
      const r = await evaluateKeyResult(k, k.baseline.as_of, run);
      const row = { bank, domain: d.domain, key: k.key, baseline: k.baseline, value: r.value, status: r.status, error: r.error ?? null };
      if (k.status_rule.kind === "glide") {
        const next = await evaluateKeyResult(k, shiftMonth(k.baseline.as_of, 1), run);
        row.next = { as_of: next.as_of, value: next.value, status: next.status };
      }
      baselines.push(row);
    }
  }
}
await duck.close();
write("baselines.json", { baselines });

// 3. the loader's message for each bad input, on a minimal file of three key results
const kr = (key, formula, rule, extra = "") =>
  `      - { key: ${key}, title: a, unit: count, direction: higher, baseline: { value: 1, as_of: "2026-09" }, targets: [{ horizon: "2026-12", value: 2 }], status_rule: ${rule}, formula: ${formula}, caveats: [c], how_to_read: h${extra} }`;
const GOOD_F = "{ kind: measure, query: kpi_customers, month_column: null, measure: { column: active }, window: { kind: point } }";
const GOOD_R = "{ kind: threshold, months: 1, judge: each, on_track_at: 1, breached_at: 0 }";
const file = ({ f = GOOD_F, r = GOOD_R, extra = "", keys = ["kr1", "kr2", "kr3"], top = "bank: cauchy", domain = "domain: deposits", page = "/deposits", twice = false } = {}) => {
  const d = `  - ${domain}\n    title: Deposits\n    page: ${page}\n    objective: o\n    impediments: [i]\n    key_results:\n${keys.map((k) => kr(k, f, r, extra)).join("\n")}\n`;
  return `${top}\nwritten: "2026-10-19"\ndomains:\n${d}${twice ? d : ""}`;
};
const cases = {
  good: file(),
  ratio_without_denominator: file({ f: "{ kind: ratio, query: kpi_customers, month_column: null, numerator: { column: a }, window: { kind: point } }" }),
  measure_without_measure: file({ f: "{ kind: measure, query: kpi_customers, month_column: null, window: { kind: point } }" }),
  threshold_without_breached_at: file({ r: "{ kind: threshold, months: 1, judge: each, on_track_at: 1 }" }),
  glide_without_tolerance: file({ r: "{ kind: glide, months: 1, judge: each }" }),
  glide_negative_tolerance: file({ r: "{ kind: glide, months: 1, judge: each, tolerance: -1 }" }),
  rule_zero_months: file({ r: "{ kind: threshold, months: 0, judge: each, on_track_at: 1, breached_at: 0 }" }),
  rule_bad_judge: file({ r: "{ kind: threshold, months: 1, judge: median, on_track_at: 1, breached_at: 0 }" }),
  unknown_query: file({ f: GOOD_F.replace("kpi_customers", "no_such_query") }),
  undeclared_parameter: file({ f: GOOD_F.replace("month_column: null", "month_column: null, parameters: { nope: 1 }") }),
  parameter_not_scalar: file({ f: GOOD_F.replace("month_column: null", "month_column: null, parameters: { nope: [1] }") }),
  filter_without_condition: file({ f: GOOD_F.replace("month_column: null", "month_column: null, filters: [{ column: a }]") }),
  filter_unknown_key: file({ f: GOOD_F.replace("month_column: null", "month_column: null, filters: [{ column: a, equal: 1 }]") }),
  last_months_without_months: file({ f: GOOD_F.replace("window: { kind: point }", "window: { kind: last_months }") }),
  window_bad_kind: file({ f: GOOD_F.replace("window: { kind: point }", "window: { kind: quarter }") }),
  scale_zero: file({ f: GOOD_F.replace("window: { kind: point }", "window: { kind: point }, scale: 0") }),
  month_column_missing: file({ f: GOOD_F.replace("month_column: null, ", "") }),
  extra_key_in_key_result: file({ extra: ", owner: x" }),
  digits_too_many: file({ extra: ", digits: 5" }),
  stale_inputs_empty: file({ extra: ', stale_inputs: ""' }),
  bad_key: file({ keys: ["kr1", "kr2", "KR3"] }),
  duplicate_keys: file({ keys: ["kr1", "kr2", "kr2"] }),
  two_key_results: file({ keys: ["kr1", "kr2"] }),
  six_key_results: file({ keys: ["kr1", "kr2", "kr3", "kr4", "kr5", "kr6"] }),
  bad_bank: file({ top: "bank: ing" }),
  bad_domain: file({ domain: "domain: Deposits" }),
  page_without_slash: file({ page: "deposits" }),
  duplicate_domains: file({ twice: true }),
};
const errors = {};
for (const [name, text] of Object.entries(cases)) {
  try {
    parseOkrConfig(text, queries, "okr");
    errors[name] = { yaml: text, error: null };
  } catch (err) {
    errors[name] = { yaml: text, error: err.message, class: err.name };
  }
}
write("errors.json", { errors });
console.log(`wrote ${Object.keys(banks.cauchy.domains).length} domains, ${baselines.length} baselines, ${Object.keys(errors).length} loader cases to ${out}`);
