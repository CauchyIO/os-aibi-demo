/**
 * Formatting for the desk. Every number, date and label a reader sees goes through here, so a
 * bank sees one convention: its own locale for money, counts, percentages and months, and a
 * human label for every column and category the queries name in snake_case.
 */

import type { BankProfile } from "@/types/profile";

export const n = (v: unknown): number => {
  const x = Number(v ?? 0);
  return Number.isFinite(x) ? x : 0;
};

export type MoneyMode = "compact" | "headline" | "full" | "k" | "m" | "b";

const nl = (bank: Pick<BankProfile, "locale">) => bank.locale.startsWith("nl");

/**
 * Money in the bank's locale, one convention per desk.
 * - `compact` lets Intl choose the unit from a million up ("$4.1M", "€ 17,6 mln."); below a million the
 *   amount is written in full on the Cauchy desk, which never writes "K" ("€ 666.466"), and compact on an en-US desk.
 * - `headline` is a book total: billions with two decimals in the fixed unit ("$1.65B", "€ 1,65 mld."), else `compact`.
 * - `k`, `m`, `b` fix the unit for a whole column and keep one decimal throughout ("$41.0M"); `k` is full on Cauchy.
 */
export function money(value: unknown, bank: Pick<BankProfile, "locale" | "currency">, mode: MoneyMode = "compact"): string {
  const v = n(value);
  if (mode === "headline") return Math.abs(v) >= 1e9 ? fixedUnit(v, bank, "b", 2) : money(v, bank, "compact");
  if (mode === "full" || (mode === "k" && nl(bank)) || (mode === "compact" && nl(bank) && Math.abs(v) < 1e6)) {
    return new Intl.NumberFormat(bank.locale, { style: "currency", currency: bank.currency, maximumFractionDigits: 0 }).format(v);
  }
  if (mode === "compact") {
    const s = new Intl.NumberFormat(bank.locale, { style: "currency", currency: bank.currency, notation: "compact", maximumFractionDigits: 1 }).format(v);
    // Intl's nl-NL compact form puts the minus before the euro sign ("-€ 2 mln.") while its full form puts it after
    // ("€ -666.466"); the desk writes one: after the sign, as the full form does
    return nl(bank) ? s.replace(/^-(€\s?)/, "$1-") : s;
  }
  return fixedUnit(v, bank, mode, 1);
}

function fixedUnit(v: number, bank: Pick<BankProfile, "locale" | "currency">, mode: "k" | "m" | "b", digits: number): string {
  const div = mode === "k" ? 1e3 : mode === "m" ? 1e6 : 1e9;
  const unit = nl(bank) ? { k: "K", m: "mln.", b: "mld." }[mode] : { k: "K", m: "M", b: "B" }[mode];
  const num = new Intl.NumberFormat(bank.locale, { maximumFractionDigits: digits, minimumFractionDigits: digits }).format(Math.abs(v) / div);
  const symbol = bank.currency === "EUR" ? "€" : "$";
  // the sign sits where Intl puts it for the locale's full form: "€ -10,0 mln." and "-$10.0M"
  const sign = v < 0 ? "-" : "";
  return nl(bank) ? `${symbol} ${sign}${num} ${unit}` : `${sign}${symbol}${num}${unit}`;
}

/** Picks one unit for a column of money values so a table never mixes "690K" with "2M". */
export function moneyScale(values: unknown[]): MoneyMode {
  const max = Math.max(0, ...values.map((v) => Math.abs(n(v))));
  if (max >= 2e9) return "b";
  if (max >= 2e6) return "m";
  if (max >= 2e4) return "k";
  return "full";
}

export function int(value: unknown, locale = "en-US"): string {
  return new Intl.NumberFormat(locale, { maximumFractionDigits: 0 }).format(n(value));
}

export function num(value: unknown, digits = 1, locale = "en-US"): string {
  return new Intl.NumberFormat(locale, { maximumFractionDigits: digits, minimumFractionDigits: Number.isInteger(n(value)) ? 0 : Math.min(digits, 1) }).format(
    n(value),
  );
}

/** A share (0.084) as a percentage ("8.4%" or "8,4%"). */
export function pct(share: unknown, digits = 1, locale = "en-US"): string {
  return new Intl.NumberFormat(locale, { style: "percent", maximumFractionDigits: digits, minimumFractionDigits: digits }).format(n(share));
}

/** A value already in percentage points (1.48) with its sign ("1.48%"), always with `digits` decimals ("3.40%", not "3.4%"). */
export function pctPoints(points: unknown, digits = 2, locale = "en-US"): string {
  return `${new Intl.NumberFormat(locale, { maximumFractionDigits: digits, minimumFractionDigits: digits }).format(n(points))}%`;
}

/** "per 1,000" in the bank's digits ("per 1.000" on the Cauchy desk). */
export function perThousand(locale = "en-US"): string {
  return `per ${int(1000, locale)}`;
}

/** "2026-09" as "Sep 2026" (en) or "sep 2026" (nl). */
export function monthLabel(
  month: unknown,
  _locale = "en-US", // kept in the signature: month names are English on every desk, only the digits follow the bank
  style:
    | "short" // month names follow the language of the desk (English); digits follow the bank's locale
    | "long" = "short",
): string {
  const s = String(month ?? "");
  const m = /^(\d{4})-(\d{2})/.exec(s);
  if (!m) return s;
  if (style === "short") return `${SHORT_MONTHS[Number(m[2]) - 1]} ${m[1]}`;
  return new Intl.DateTimeFormat("en-US", { month: "long", year: "numeric" }).format(new Date(Number(m[1]), Number(m[2]) - 1, 1));
}

/** English month names, always three letters ("Sep", not "Sept"); day-month order follows the bank. */
const SHORT_MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

/** "2026-01-11" as "11 Jan 2026" or "Jan 11, 2026". */
export function dateLabel(date: unknown, locale = "en-US"): string {
  const s = String(date ?? "");
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(s);
  if (!m) return s;
  const mon = SHORT_MONTHS[Number(m[2]) - 1];
  return locale.startsWith("nl") ? `${Number(m[3])} ${mon} ${m[1]}` : `${mon} ${Number(m[3])}, ${m[1]}`;
}

/** A timestamp as a date, with the time only when it is not midnight (month-end postings are). */
export function whenLabel(ts: unknown, locale = "en-US"): string {
  const s = String(ts ?? "");
  const m = /^(\d{4}-\d{2}-\d{2})[T ](\d{2}):(\d{2})/.exec(s);
  if (!m) return dateLabel(s, locale);
  const date = dateLabel(m[1], locale);
  return m[2] === "00" && m[3] === "00" ? date : `${date}, ${m[2]}:${m[3]}`;
}

/* Column and category labels. The dictionary wins; anything else is humanised with acronyms kept. */
const LABELS: Record<string, string> = {
  ts: "When",
  when: "When",
  customer_id: "Customer",
  first_name: "First name",
  last_name: "Last name",
  account_number: "Account",
  opened_date: "Opened",
  origination_date: "Originated",
  maturity_date: "Matures",
  start_date: "Started",
  end_balance: "Balance",
  outstanding_balance: "Outstanding",
  outstanding: "Outstanding",
  rate_pct: "Rate",
  interest_rate_pct: "Rate",
  current_coupon_pct: "Coupon",
  avg_coupon_pct: "Average coupon",
  annualised_cost_pct: "Annual cost",
  cost_of_deposits_pct: "Cost of all deposits",
  is_fraud: "Fraud",
  is_interest_only: "Interest-only",
  interest_only: "Interest-only",
  is_expansion_market: "Expansion market",
  is_business: "Business",
  has_positive_pay: "Positive Pay",
  positive_pay: "Positive Pay",
  business_with_positive_pay: "Business checking with Positive Pay",
  business_without_positive_pay: "Business checking without Positive Pay",
  payment_account_6_months_or_older: "Payment account, 6 months or older",
  payment_account_under_6_months: "Payment account, under 6 months",
  region_name: "Region",
  rate_type: "Rate type",
  month_status: "Status",
  loss_amount: "Loss",
  detected_by: "Detected by",
  fraud_type: "Type",
  case_id: "Case",
  payment_to_income: "Payment to income",
  income_at_maturity: "Income at maturity",
  age_at_maturity: "Age at maturity",
  current_ltv: "LTV today",
  avg_current_ltv: "Average LTV",
  with_headroom: "With headroom",
  energy_label: "Energy label",
  reset_month: "Reset month",
  other_products: "Other products",
  annual_income: "Annual income",
  annual_premium: "Annual premium",
  annual_commission: "Annual commission",
  segment_adoption_rate: "Segment adoption",
  adoption_rate: "Adoption",
  distinct_products: "Products",
  collateral_type: "Collateral",
  maturing_2026: "Maturing in 2026",
  maturing_12m: "Maturing in 12 months",
  variable_rate: "Variable rate",
  balloon: "Balloon",
  cd: "CD",
  sba: "SBA",
  heloc: "HELOC",
  cre_owner_occupied: "CRE owner-occupied",
  cre_non_owner_occupied: "CRE non-owner-occupied",
  commercial_and_industrial: "Commercial and industrial",
  residential_mortgage: "Residential mortgage",
  indirect_auto: "Indirect auto",
  multifamily: "Multifamily",
  construction: "Construction",
  consumer_loan: "Consumer loan",
  bank_annuity: "Bank annuity",
  money_market: "Money market",
  business_checking: "Business checking",
  checking: "Checking",
  savings: "Savings",
  payment: "Payment account",
  investment: "Investment",
  mortgage: "Mortgage",
  ecb_dfr: "ECB deposit rate",
  sofr: "SOFR",
  prime: "Prime",
  mortgage_30y: "30-year mortgage",
  ideal_invoice_scam: "iDEAL invoice scam",
  zelle_scam: "Zelle P2P scam",
  zelle_p2p: "Zelle P2P",
  zelle: "Zelle P2P",
  ideal: "iDEAL",
  sepa_transfer: "SEPA transfer",
  bank_helpdesk_scam: "Bank-helpdesk scam",
  card_skimming: "Card skimming",
  counterfeit_check: "Counterfeit check",
  check_washing: "Check washing",
  investment_scam: "Investment scam",
  warehouse_light_industrial: "Warehouse/light industrial",
  small_business: "Small business",
  fed_funds: "Fed funds",
  mortgage_10y: "10-year mortgage",
  market_savings: "Competitor savings rate",
  annuity: "Bank annuity",
  cauchy_bank: "Cauchy Bank",
  cauchy_savings_rate: "Cauchy savings rate",
  competitor_rate: "Competitor savings rate",
  ach_debit: "ACH debit",
  ach_credit: "ACH credit",
  debit_card: "Debit card",
  card: "Card",
  wire: "Wire",
  check: "Check",
  transfer: "Transfer",
  interest: "Interest",
  consumer_mass: "Mass consumer",
  consumer_affluent: "Affluent consumer",
  mass: "Mass",
  affluent: "Affluent",
  young: "Young",
  senior: "Senior",
  business: "Business",
  legacy: "Legacy",
  direct: "Direct",
  scam: "Scam",
  phishing: "Phishing",
  account_takeover: "Account takeover",
  check_fraud: "Check fraud",
  card_fraud: "Card fraud",
  ach_fraud: "ACH fraud",
  wire_fraud: "Wire fraud",
  first_party: "First-party",
  outflow_to_competitor: "Moved to a competitor",
  withdrawal: "Withdrawal",
  deposit: "Deposit",
  salary: "Salary",
  pension: "Pension",
  // single-word codes in the data, so a value the dictionary does not know can be shown as written (`valueLabel`)
  new: "New",
  intermediary: "Intermediary",
  banker: "Banker",
  commercial: "Commercial",
  current: "Current",
  closed: "Closed",
  open: "Open",
  active: "Active",
  lapsed: "Lapsed",
  fixed: "Fixed",
  variable: "Variable",
  residential: "Residential",
  unsecured: "Unsecured",
  customer: "Customer",
  model: "Model",
  rule: "Rule",
  fraud: "Fraud",
  dining: "Dining",
  groceries: "Groceries",
  health: "Health",
  healthcare: "Healthcare",
  transport: "Transport",
  subscriptions: "Subscriptions",
  utilities: "Utilities",
  gas: "Gas",
  retail: "Retail",
  payroll: "Payroll",
  atm: "ATM",
  car: "Car",
  auto: "Auto",
  home: "Home",
  life: "Life",
  disability: "Disability",
  liability: "Liability",
  homeowners: "Homeowners",
  church: "Church",
  hotel: "Hotel",
  office: "Office",
  restaurant: "Restaurant",
  vehicle: "Vehicle",
  cured: "Cured",
  delinquent: "Delinquent",
  accounts: "Accounts",
  customers: "Customers",
  loans: "Loans",
  partners: "Partners",
  rates: "Rates",
  consumer: "Personal checking",
  ideal_payment: "iDEAL payment",
  // phrases the saved queries write as values (`CASE ... THEN 'by 2032'`), looked up as written by `valueLabel`; a name
  // from the data that starts in lowercase ("van den Brink") is not here and stays as written
  "business with Positive Pay": "Business checking with Positive Pay",
  "business without Positive Pay": "Business checking without Positive Pay",
  "payment account under 6 months": "Payment account, under 6 months",
  "payment account 6 months or older": "Payment account, 6 months or older",
  "payment account": "Payment account",
  "no payment account": "No payment account",
  "past pension age at maturity": "Past pension age at maturity",
  "working age at maturity": "Working age at maturity",
  "by 2032": "By 2032",
  "after 2045": "After 2045",
  "no intermediary on record": "No intermediary on record",
  // placeholders the generator writes as a counterparty, all in lowercase, unlike the names beside them ("van Daal NV")
  "own account": "Own account",
  "external account (account closed)": "External account (account closed)",
  "own savings": "Own savings",
  unknown: "Unknown",
  other: "Other", // the fold of small series a chart writes
  other_account: "Other accounts",
  card_pos: "Card at point of sale",
  matured_balloon: "Matured balloon",
  takeover: "Takeover",
  // column names whose humanised form misleads
  market_rate: "Competitor savings rate",
  checks_24m: "Checks, 24 months",
  fed_funds_pct: "Fed funds",
  interest_bearing_cost_pct: "Cost of interest-bearing deposits",
  interest_bearing_beta: "Interest-bearing deposit beta",
  attrition_last_3_months: "Lost per month, last 3 months",
  deposits_kept: "Deposits now vs on joining",
  on_book_since: "Counted from", // the window's first month at the earliest, so legacy reads Oct 2024, not 1994
  customer_months: "Customer-months on the book",
  owner_kind: "Partner kind",
  fraud_lines: "Fraudulent check lines, 24 months",
  attrition_per_month: "Lost per month, overall",
  kept_balance: "Kept",
  moved_out: "Moved out",
  relationship_owner: "Partner on record",
  personal_checking: "Personal checking",
  active_acquired: "Acquired customers still with the bank",
};

const ACRONYMS = new Set([
  "cd",
  "sba",
  "heloc",
  "cre",
  "ecb",
  "cauchy",
  "ltv",
  "nhg",
  "ach",
  "io",
  "us",
  "nl",
  "id",
  "aow",
  "kpi",
  "sql",
  "sofr",
  "p2p",
  "sepa",
  "atm",
]);

/** Names the data spells in lower case on purpose (a brand), shown as written. */
const AS_WRITTEN = new Set(["bunq"]);

/** A human label for a column name or a category value. */
export function label(key: unknown): string {
  const raw = String(key ?? "");
  if (AS_WRITTEN.has(raw)) return raw;
  const k = raw
    .toLowerCase()
    .trim()
    .replace(/[\s-]+/g, "_");
  if (LABELS[k]) return LABELS[k];
  if (k.startsWith("acquired:")) return `Acquired: ${label(k.slice(9))}`;
  const words = k
    .replace(/_pct$/, " %")
    .replace(/[_\s]+/g, " ")
    .split(" ")
    .filter(Boolean)
    .map((w) => (ACRONYMS.has(w) ? w.toUpperCase() : w));
  if (words.length === 0) return raw;
  const first = words[0]!;
  words[0] = ACRONYMS.has(first.toLowerCase()) ? first : first.charAt(0).toUpperCase() + first.slice(1);
  return words.join(" ");
}

/**
 * A chart series named for a legend (CAU-2203, OA-178): the unit is on the axis, so a `pct` token goes; a
 * baseline reads as a reader names it ("CD balance, a year earlier", "Net flow, before the cut", "Spread in the
 * first month"); everything else as `label` gives it.
 */
export function seriesLabel(key: unknown): string {
  const k = String(key ?? "")
    .toLowerCase()
    .trim()
    .replace(/[\s-]+/g, "_")
    .replace(/(^|_)pct(?=_|$)/g, "")
    .replace(/^_+|_+$/g, "")
    .replace(/__+/g, "_");
  const year = /^(.+?)_(?:year_earlier|prior_year|last_year)$/.exec(k);
  if (year?.[1]) return `${seriesLabel(year[1])}, a year earlier`;
  const before = /^(.+?)_before_(.+)$/.exec(k);
  if (before?.[1] && before[2]) return `${seriesLabel(before[1])}, before the ${labelLower(before[2])}`;
  const first = /^(.+?)_first_month$/.exec(k);
  if (first?.[1]) return `${seriesLabel(first[1])} in the first month`;
  return label(k || key);
}

/** A lowercase code with an underscore ("bank_helpdesk_scam", "matured_balloon"): never a name, which has capitals or spaces. */
const SNAKE_CODE = /^[a-z0-9]+(?:_[a-z0-9]+)+$/;

/**
 * A human label for a value from the data. The dictionary's codes take their label and `acquired:<bank>` reads
 * "Acquired: <bank>"; a lowercase snake_case code is humanised; anything else (a name, a phrase, an identifier, a date,
 * a word the dictionary does not know) is shown as written, so "ING", "bunq" and "Zuid-Holland" keep their casing.
 * Column names and codes the app itself names go through `label`.
 */
export function valueLabel(value: unknown): string {
  if (value == null) return "";
  const raw = String(value);
  if (Object.hasOwn(LABELS, raw)) return LABELS[raw]!;
  if (raw.startsWith("acquired:")) return `Acquired: ${valueLabel(raw.slice(9))}`;
  return SNAKE_CODE.test(raw) ? label(raw) : raw;
}

/** Lower-case form for use mid-sentence ("the savings book", "indirect auto loans"). */
export function labelLower(key: unknown): string {
  const l = label(key);
  return /^[A-Z]{2,}/.test(l) || /^(Cauchy|Positive Pay)/.test(l) ? l : l.charAt(0).toLowerCase() + l.slice(1);
}
