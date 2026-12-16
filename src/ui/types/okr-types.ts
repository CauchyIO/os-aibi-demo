/**
 * Objectives and key results. The configuration shape of the bank's `okr.yaml` (`src/apps/<bank>/`) and the result
 * the server returns after applying each key result's formula to its saved query. Every figure on
 * the OKR page, in the daily email and in the interpretation agent's context comes from these
 * definitions and from nothing else.
 */

import type { ProfileKey } from "./profile.ts";
import type { Row } from "./api-types.ts";

export type OkrDirection = "higher" | "lower";

/** How a value is shown: money in the bank's currency, a count, a share (0.123 = 12.3%), percentage points (1.5 = 1.5%), cases per 1,000, basis points, or a plain number. */
export type OkrUnit = "money" | "count" | "share" | "points" | "per_1000" | "bps" | "number";

/** `at_baseline`: the month judged is the baseline month or earlier, so there is nothing to judge yet. */
export type OkrStatus = "on_track" | "behind" | "breached" | "at_baseline" | "unknown";

/** A row filter; every condition given must hold. */
export interface OkrFilter {
  column: string;
  equals?: string | number | boolean;
  in?: (string | number | boolean)[];
  not_in?: (string | number | boolean)[];
  gte?: number;
  lte?: number;
  /** SQL-style pattern with `%` wildcards, matched on the string value. */
  like?: string;
}

/** One side of a formula: the column summed per month over the rows that pass the filters, then aggregated over the window's months. */
export interface OkrSide {
  column: string;
  filters?: OkrFilter[];
  /** Across the months of the window: `sum` (default), `mean`, or `last`. */
  aggregate?: "sum" | "mean" | "last";
}

export interface OkrWindow {
  /** `point`: the as-of month only; `last_months`: the `months` ending at the as-of month; `year_to_date`: January to the as-of month. */
  kind: "point" | "last_months" | "year_to_date";
  months?: number;
}

export interface OkrFormula {
  kind: "measure" | "ratio";
  /** The saved query under config/queries/ whose rows the formula reads. */
  query: string;
  /** Query parameters; the strings `{as_of}` and `{as_of-N}` resolve to the month being evaluated and N months before it. */
  parameters?: Record<string, string | number | boolean>;
  /** The column holding the month (`2026-09`); null when the query answers for one month given by its parameters. */
  month_column: string | null;
  /** Filters applied to every side. */
  filters?: OkrFilter[];
  measure?: OkrSide;
  numerator?: OkrSide;
  denominator?: OkrSide;
  window: OkrWindow;
  /** Multiplies the result: 1000 for cases per 1,000 accounts, 10000 for basis points. */
  scale?: number;
}

export interface OkrStatusRule {
  /** `threshold`: judged against fixed levels; `glide`: judged against the straight line from the baseline to the targets. */
  kind: "threshold" | "glide";
  /** How many monthly values of the key result the rule looks at, ending at the as-of month. */
  months: number;
  /** `each`: every judged month must satisfy the rule; `mean`: their mean is judged. */
  judge: "each" | "mean";
  /** Threshold: at or better than this is on track. */
  on_track_at?: number;
  /** Threshold: at or worse than this is breached. */
  breached_at?: number;
  /** Glide: worse than the line by more than this is breached; worse than the line but within it is behind. */
  tolerance?: number;
}

export interface OkrTarget {
  /** The month the target holds for, `2026-12`. */
  horizon: string;
  value: number;
}

export interface OkrKeyResult {
  key: string;
  title: string;
  unit: OkrUnit;
  /** Decimals when shown; the formatter's default when absent. */
  digits?: number;
  direction: OkrDirection;
  baseline: { value: number; as_of: string };
  targets: OkrTarget[];
  status_rule: OkrStatusRule;
  formula: OkrFormula;
  /** Where the book contradicts the public story or the measure is weaker than it looks. */
  caveats: string[];
  how_to_read: string;
  /** The agent whose findings evidence this key result, when one exists. */
  agent?: string;
  /** An input the data freezes while the world moved (a policy rate, a competitor rate); shown on the tile, not only in the fold. */
  stale_inputs?: string;
}

export interface OkrDomain {
  domain: string;
  title: string;
  /** The desk page the domain belongs to. */
  page: string;
  objective: string;
  impediments: string[];
  key_results: OkrKeyResult[];
}

/** The mail's colours (hex, the tokens of the bank's ui/skin.css) and font stacks. */
export interface OkrReportStyle {
  paper: string;
  ink: string;
  muted: string;
  rule: string;
  band: string;
  heading_font: string;
  body_font: string;
}

/** Who receives the bank's daily OKR mail and where its links point (CAU-2155); read by the job, never sent to the client. */
export interface OkrReport {
  recipients: string[];
  /** The bank's app, without a trailing slash; a domain's link is `${app_url}/okr/<domain>`. */
  app_url: string;
  /** The time zone of the job's schedule, which dates the mail. */
  timezone: string;
  style: OkrReportStyle;
}

export interface OkrConfig {
  bank: ProfileKey;
  /** When the baselines were taken from the book. */
  written: string;
  domains: OkrDomain[];
  report?: OkrReport;
}

/* ------------------------------------------------------------------------------------------ */
/* Results */

export interface OkrMonthValue {
  month: string;
  value: number | null;
  /** Glide rule: the value the straight line from the baseline to the targets expects this month. */
  expected?: number | null;
}

export interface OkrKeyResultResult {
  key: string;
  title: string;
  unit: OkrUnit;
  digits?: number;
  direction: OkrDirection;
  baseline: { value: number; as_of: string };
  targets: OkrTarget[];
  status_rule: OkrStatusRule;
  formula: OkrFormula;
  caveats: string[];
  how_to_read: string;
  agent?: string;
  stale_inputs?: string;
  as_of: string;
  /** The key result's value at the as-of month; null when the query returned nothing for it. */
  value: number | null;
  /** The value per month, oldest first, for the sparkline and the rule. */
  series: OkrMonthValue[];
  /** The months the status rule looked at. */
  judged: OkrMonthValue[];
  status: OkrStatus;
  /** Share of the way from the baseline to the last target, 0 to 1; null without a value. */
  progress: number | null;
  /** The formula in words, generated from the configuration. */
  how_measured: string;
  /** The query parameters with `{as_of}` resolved for the as-of month. */
  resolved_parameters: Record<string, unknown>;
  /** The query failed or a column was missing; the value is null and the status unknown. */
  error?: string;
}

export interface OkrDomainResult {
  bank: ProfileKey;
  domain: string;
  title: string;
  page: string;
  objective: string;
  impediments: string[];
  as_of: string;
  key_results: OkrKeyResultResult[];
}

export interface OkrDomainSummary {
  domain: string;
  title: string;
  page: string;
  objective: string;
  key_results: number;
}

/** Rows as the query service returns them; re-exported so the pure module imports one file. */
export type OkrRow = Row;
