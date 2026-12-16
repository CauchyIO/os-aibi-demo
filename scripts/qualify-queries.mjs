#!/usr/bin/env node
/**
 * Migration helper: copy config/queries/*.sql to a target directory with every table reference
 * qualified as <catalog>.<schema>.<table>, for the Databricks build of the app.
 *
 *   node scripts/qualify-queries.mjs --catalog demo --schema cauchy_bank --out /tmp/queries-cauchy
 */
import { mkdirSync, readdirSync, readFileSync, writeFileSync } from "node:fs";
import { join, dirname } from "node:path";
import { fileURLToPath } from "node:url";

const args = process.argv.slice(2);
const flag = (n) => {
  const i = args.indexOf(n);
  return i >= 0 ? args[i + 1] : undefined;
};
const catalog = flag("--catalog");
const schema = flag("--schema");
const out = flag("--out");
if (!catalog || !schema || !out) {
  console.error("usage: qualify-queries.mjs --catalog <catalog> --schema <schema> --out <dir>");
  process.exit(2);
}
const root = dirname(dirname(fileURLToPath(import.meta.url)));
const src = join(root, "config", "queries");
const TABLES = [
  "regions",
  "partners",
  "merchants",
  "interest_rates",
  "story_events",
  "customers",
  "accounts",
  "transactions",
  "account_balances_monthly",
  "loans",
  "loan_balances_monthly",
  "insurance_policies",
  "fraud_cases",
  "v_customer_products",
  "v_monthly_deposits",
  "v_monthly_loans",
];
export function qualify(sql, catalog, schema) {
  const names = TABLES.join("|");
  return sql.replace(new RegExp(`\\b(FROM|JOIN)\\s+(${names})\\b`, "gi"), (_m, kw, t) => `${kw} ${catalog}.${schema}.${t}`);
}
mkdirSync(out, { recursive: true });
let n = 0;
for (const f of readdirSync(src)) {
  if (!f.endsWith(".sql")) continue;
  writeFileSync(join(out, f), qualify(readFileSync(join(src, f), "utf8"), catalog, schema));
  n++;
}
console.log(`${n} queries written to ${out} qualified as ${catalog}.${schema}`);
