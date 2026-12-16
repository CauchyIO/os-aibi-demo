-- The latest month per loan is a derived table, not a correlated subquery in the join condition:
-- Databricks SQL allows correlated scalar subqueries in filters and projections only.
-- @param customer_id STRING = C-000001
SELECT l.loan_id, l.product, l.origination_date, l.maturity_date, l.original_amount, l.interest_rate_pct,
       l.rate_type, l.index_name, l.is_interest_only, l.collateral_type, l.energy_label, l.ltv,
       l.status_at_window_end, m.outstanding_balance, m.days_past_due, m.status AS month_status
FROM loans l
LEFT JOIN (
  SELECT y.loan_id, y.month, y.outstanding_balance, y.days_past_due, y.status
  FROM loan_balances_monthly y
  WHERE y.month = (SELECT MAX(x.month) FROM loan_balances_monthly x WHERE x.loan_id = y.loan_id)
) m ON m.loan_id = l.loan_id
WHERE l.customer_id = :customer_id
ORDER BY l.origination_date
