# bankgen: the synthetic banking datasets behind the demo

One generator, one schema, one bank. `bankgen` produces an isolated dataset per bank profile
(`cauchy` for Cauchy Bank): 10,000 customers, two years of history
(2024-10-01 to 2026-09-30), written as Parquet and loaded into one DuckDB file per bank. The data
never enters git; `data/out/` is ignored and the pre-commit baseline blocks anything over 1 MB.

## Run it

```bash
cd src/bankgen
uv sync                                   # Python 3.12, exact pins in pyproject.toml
uv run bankgen all                        # generate + load + validate + fixtures, every profile
uv run bankgen all --profile cauchy       # one bank
uv run bankgen generate --customers 500   # a small cut for development
uv run pytest                             # unit tests on a 120-customer cut, under tests/bankgen/
```

Outputs, per profile, under `data/out/`:

| Path | What |
|---|---|
| `<profile>/<table>.parquet` | one file per table; `transactions/part-YYYY-MM.parquet` per month |
| `<profile>/manifest.json` | seed, scale, row counts, generator version |
| `<profile>.duckdb` | the local warehouse: every table plus the `v_*` views |
| `fixtures/<profile>/<page>.json` and `.sql` | one aggregate per demo page, for AppKit data mode; the `.sql` becomes `config/queries/<page>.sql` |

Generation is deterministic for a given seed and scale. The full run takes about ten seconds.

## The schema

The vocabulary in the values is the bank's own (EUR, IBANs and iDEAL for Cauchy).

| Table | Grain | Notes |
|---|---|---|
| `regions` | province or market | `is_expansion_market`, `acquired_bank` |
| `partners` | intermediary | `origin`: legacy, acquired:<bank>, hired_2026 |
| `merchants` | merchant | category, region, Zipf popularity |
| `interest_rates` | rate key x month | policy rate, product rates, competitor rate |
| `story_events` | event | what happened when, for the demo script and Genie |
| `customers` | customer | segment, origin, region, partner, income, credit score, churn date |
| `accounts` | deposit account | product, opening balance, rate key, CD maturity, Positive Pay |
| `transactions` | ledger line | spending, income, transfers, interest, fraud; `is_fraud`, `fraud_case_id` |
| `account_balances_monthly` | account x month | derived from the ledger, so it always reconciles |
| `loans` | loan | product, collateral, rate type and index, interest-only, energy label, NHG, sale margin, delinquency outcome |
| `loan_balances_monthly` | loan x month | amortised balance, rate, paid, days past due, status |
| `insurance_policies` | policy | the cross-sell table; premium and commission |
| `fraud_cases` | case | type, amount, loss, recovered, detected by |

Views in DuckDB: `v_customer_products`, `v_monthly_deposits`, `v_monthly_loans`.

## The stories

Each bank's profile in `src/bankgen/profiles/` carries its story events; `bankgen validate`
proves every one with a query. See `docs/demo-scenario.md` for the reasoning.

## Moving it to Databricks

`uv run scripts/publish_data.py --profile <PROFILE> --bank <profile> --warehouse <warehouse> --apply`
(CAU-2160) uploads `data/out/<profile>/` to the volume `book_desk_<profile>.<profile>.raw`, creates
one Delta table per Parquet table with `CREATE OR REPLACE TABLE ... AS SELECT * FROM read_files(...)`
on the serverless warehouse, creates the three views from `load.py`'s `VIEWS`, and checks every
row count against the DuckDB file; `scripts/README.md` has the details. Nothing here is Spark; the
generator stays one local Python codebase.
