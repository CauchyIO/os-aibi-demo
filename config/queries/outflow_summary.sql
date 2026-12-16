-- Outflow to competitors in a month range: how many accounts moved, how much, what they kept, how many hold a transactional account.
-- Each account once (CAU-2203, as the finding counts it since CAU-2189): its money moved, its balance at month_to, its customer's products; a balance or share per transaction overstated both.
-- @param month_from STRING = 2025-11
-- @param month_to STRING = 2026-01
-- @param product STRING = savings
WITH movers AS (
  SELECT t.account_id, -SUM(t.amount) AS moved
  FROM transactions t
  JOIN accounts a ON a.account_id = t.account_id
  WHERE t.category = 'outflow_to_competitor' AND t.month BETWEEN :month_from AND :month_to AND a.product = :product
  GROUP BY t.account_id
)
SELECT COUNT(*) AS mover_accounts,
       ROUND(SUM(m.moved)) AS moved_out,
       ROUND(SUM(CASE WHEN b.end_balance IS NOT NULL THEN b.end_balance ELSE 0 END)) AS kept_balance,
       ROUND(AVG(CASE WHEN v.distinct_products >= 2 THEN 1.0 ELSE 0.0 END), 3) AS multi_product_share,
       ROUND(AVG(CASE WHEN EXISTS (SELECT 1 FROM accounts x WHERE x.customer_id = a.customer_id AND x.product IN ('payment', 'checking', 'business_checking')) THEN 1.0 ELSE 0.0 END), 3) AS transactional_share
FROM movers m
JOIN accounts a ON a.account_id = m.account_id
JOIN v_customer_products v ON v.customer_id = a.customer_id
LEFT JOIN account_balances_monthly b ON b.account_id = m.account_id AND b.month = :month_to
