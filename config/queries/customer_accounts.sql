-- The latest month's balance per account is a derived table, not a correlated subquery in the join
-- condition: Databricks SQL allows correlated scalar subqueries in filters and projections only.
-- @param customer_id STRING = C-000001
SELECT a.account_id, a.product, a.account_number, a.opened_date, a.closed_date, a.is_interest_bearing,
       b.end_balance, b.rate_pct, b.month
FROM accounts a
LEFT JOIN (
  SELECT y.account_id, y.month, y.end_balance, y.rate_pct
  FROM account_balances_monthly y
  WHERE y.month = (SELECT MAX(x.month) FROM account_balances_monthly x WHERE x.account_id = y.account_id)
) b ON b.account_id = a.account_id
WHERE a.customer_id = :customer_id
ORDER BY a.opened_date
