-- Cauchy: outflow_movers_balance for every month up to as_of: the accounts that moved money to a competitor in a month
-- range, and what they hold at each month end. Each month's row is the one outflow_movers_balance gives with
-- as_of = that month. For the OKR series in one run (CAU-2251).
-- @param month_from STRING = 2025-11
-- @param month_to STRING = 2026-01
-- @param as_of STRING = 2026-09
-- @param product STRING = savings
WITH movers AS (
  SELECT DISTINCT t.account_id
  FROM transactions t JOIN accounts a ON a.account_id = t.account_id
  WHERE t.category = 'outflow_to_competitor' AND t.month BETWEEN :month_from AND :month_to AND a.product = :product
),
months AS (SELECT DISTINCT month FROM account_balances_monthly WHERE month <= :as_of)
SELECT mo.month,
       COUNT(DISTINCT m.account_id) AS mover_accounts,
       COUNT(DISTINCT b.account_id) AS accounts_with_balance,
       ROUND(COALESCE(SUM(b.end_balance), 0)) AS balance_now
FROM months mo
CROSS JOIN movers m
LEFT JOIN account_balances_monthly b ON b.account_id = m.account_id AND b.month = mo.month
GROUP BY mo.month
ORDER BY 1
