# config/queries

One SQL file per query; the filename is the query key the client asks for (`useAnalyticsQuery("kpi_customers")`).
This folder holds the queries every bank runs; a query only one bank reads sits in that bank's
`src/apps/<bank>/queries/` (CAU-2158), and a bank never runs another's (`QueryCatalog` in
`src/bookdesk/data/sql_files.py`; a bank's key never repeats a shared one). The files are the
contract between the pages and the data, and they run unchanged on two engines: DuckDB locally
(`src/bookdesk/data/duckdb_query_service.py` over `data/out/<bank>.duckdb`) and Databricks SQL on
acc (`src/bookdesk/data/warehouse_query_service.py`: the serverless warehouse over
`book_desk_<bank>.<bank>`, the tables and views that `scripts/publish_data.py` creates). This
folder travels inside the engine's wheel each app installs (`scripts/build_apps.py`).

## The contract

- Common dialect only: what both engines run as written. Table names are unqualified; the engine's
  default catalog and schema resolve them (DuckDB's one file per bank; on Databricks the statement's
  `catalog` and `schema`, or the app's default).
- Parameters are `:name` placeholders declared by `-- @param name TYPE = default` comment lines
  (`src/bookdesk/data/sql_files.py`); every parameter carries a default. Locally `:name` becomes a DuckDB
  `$name` binding; on Databricks the statement API binds the same name as a marker. Nothing is
  interpolated.
- Every demo-page query exists first as a fixture in `src/bankgen/fixtures.py`
  (`memory-bank/SYSTEM-PATTERNS.md` § Conventions).
- Changing a query is a change to the SQL contract (`CLAUDE.md` § Confidence Threshold); a change
  that alters a query's result on DuckDB is Victor's call.

## The dialect check

`scripts/tests/test_queries_dialect.py` (CAU-2160) runs every file here once on DuckDB and once on
the warehouse with the `-- @param` defaults, for every bank (a bank's own queries for that bank only), and asserts the same multiset of rows
after type normalisation (the statement API sends strings; integers, floats to six decimals,
booleans, dates and naive timestamps are compared as values). A difference in row order only is a
warning. The last test compares the six landing figures of September 2026 per bank. Run it by hand
after a publish:

```sh
uv run --no-project --with pytest --with databricks-sdk==0.154.0 --with ./src/bankgen pytest scripts/tests/test_queries_dialect.py -m integration -s --profile aibi-acc --warehouse _XXS_SQL_WAREHOUSE
```

## Dialect table

What differs between DuckDB and Databricks SQL, as found by the check on 2026-10-19, and how each
query copes. A row with "SQL" in the last column was changed so that both engines agree without
changing the DuckDB result; a row with "test" is normalised by the check and needs nothing in the
SQL; a row with "open" is a difference left in place, with its reason.

| Difference | Queries | How it is handled |
|---|---|---|
| A correlated scalar subquery in a `JOIN ... ON` condition: Databricks SQL refuses it (`UNSUPPORTED_CORRELATED_SCALAR_SUBQUERY`: filters, aggregations and projections only); DuckDB accepts it | `customer_accounts`, `customer_loans` | SQL: the latest month per account or loan is a derived table filtered by the same correlated subquery, which both engines allow. The DuckDB rows are unchanged: both forms run for all 10,000 customers of the bank with 0 differing (CAU-2160) |
| `read_files` adds a `_rescued_data` column unless told not to, and Parquet timestamps land as `TIMESTAMP_NTZ` | every query over `transactions`, `fraud_cases` | publish: `schemaEvolutionMode => 'none'` on every `CREATE TABLE ... AS SELECT * FROM read_files(...)`; the warehouse runs in UTC, so `ts` and `opened_ts` hold the wall-clock values DuckDB holds; test: timestamps compared as naive ISO strings |
| The statement API sends every value as a string; DuckDB sends Python values (`Decimal` for `ROUND(x * 1.0 / y, 3)`, `date`, `datetime`, `bool`) | every query | test: values typed by the result schema and normalised before the comparison |
| A rounded sum of doubles lands on a .5 boundary and the engines add in a different order: ±1 on `ROUND(SUM(balance))` in the hundreds of millions, ±0.01 on `ROUND(AVG(rate), 2)`; one to two rows per query | `deposits_by_product_month`, `deposits_by_region_month`, `deposits_by_market_cost`, `delinquency_by_origin_product_month`, `loans_by_product_month`, `spend_by_category_month`, `rate_resets_ahead`, `savings_tier_cost`, `business_without_positive_pay` | open: `CAST(x AS DECIMAL(18, 2))` inside the sums would make both engines exact and move the DuckDB figure by one unit in those rows, Victor's call; test: a float may differ by one unit in its last printed place, such rows are counted and warned |
| Ties at a `LIMIT` boundary: which of the tied rows fill the last places is the engine's | `candidates_by_partner` (`candidates` = 9 at place 30), `interest_only_at_risk` (`loan_to_income` = 1.1 at place 100 of the 143 live loans, CAU-2222) | open: a tiebreaker in the `ORDER BY` (`, customers DESC, intermediary`; `, l.loan_id`; `, c.customer_id`) decides it and changes which tied rows DuckDB shows, Victor's call; test: the (query, bank) cases listed report `xfail` with the reason (`KNOWN_DIFFERENCES`) when the tie shows and a warning when it happens to agree, since which tied rows the warehouse returns moves run to run |
| The same rows in a different order: ties under `ORDER BY` (`customers DESC`, `originated DESC`, a month with several products) and NULLs, which DuckDB sorts last and Databricks SQL first on ascending keys | `customers_by_segment_region`, `delinquency_by_underwriter_product_month`, `maturing_balance_by_month`, `product_holder_profile`, `interest_only_affordability`, `primary_bank_candidates` | test: the multiset is asserted, the order warned. The pages pivot by month or sort client-side where it matters; a list page shows the engine's tie order |
| An ordered string aggregate: Databricks SQL takes `listagg(x, sep) WITHIN GROUP (ORDER BY y)` (or `string_agg`) and refuses `string_agg(x, sep ORDER BY y)` (`PARSE_SYNTAX_ERROR`); DuckDB 1.5.6 takes only the inline form (`Unknown ordered aggregate "string_agg"`); neither engine has the other's array functions (`array_join`, `transform`, `named_struct` on one, `array_to_string` on the other) | `outflow_customers` (`moved_to`, CAU-2187) | SQL: the banks are ranked with `ROW_NUMBER()` and joined in rank order by a `WITH RECURSIVE` chain, which both engines run; every mover of the bank equal on both engines, in two windows per bank (CAU-2187) |
| Months between two dates: DuckDB's `date_diff('month', a, b)` and Databricks SQL's `datediff(MONTH, a, b)` / `months_between` take different forms | `acquired_cohorts` (`customer_months`, CAU-2189) | SQL: a month index `YEAR(d) * 12 + MONTH(d)`, and `CAST(substr(m, 1, 4) AS INT) * 12 + CAST(substr(m, 6, 2) AS INT)` for a `YYYY-MM` month, with `GREATEST` over both; every row equal on both engines (CAU-2189) |
| A list cut by `LIMIT` after ties on its ranking column | `outflow_customers` (CAU-2189) | SQL: ranked by `kept_balance DESC, moved_out DESC, customer_id`, so the order is total and the cut the same on both engines; every mover of the bank in the same order on both (CAU-2189) |
| `GROUP BY ALL`, `:name` parameter markers (also in `LIMIT`), `EXISTS` in a select list and inside an aggregate, `CAST(x || '-01' AS DATE) + INTERVAL n MONTH`, `substr(CAST(d AS STRING), 1, 7)`, `||` concatenation, `USING` joins in the views | the rest | nothing: common dialect, confirmed by the check on both banks |
