-- Cauchy: savings_tier_cost for every month up to as_of, one row per month and tier: what a loyalty tier on savings
-- would cost, by who would get it, at each month end. Each month's rows are the ones savings_tier_cost gives with
-- month = that month; a month without savings balances has no row. For the OKR series in one run (CAU-2251).
-- @param as_of STRING = 2026-09
WITH savings AS (
  SELECT b.month, a.customer_id, b.end_balance
  FROM accounts a JOIN account_balances_monthly b ON b.account_id = a.account_id
  WHERE a.product = 'savings' AND b.month <= :as_of
),
book AS (SELECT month, SUM(end_balance) AS balance FROM savings GROUP BY 1)
SELECT s.month, 'mortgage or 3+ products' AS tier,
       COUNT(DISTINCT s.customer_id) AS holders,
       ROUND(SUM(s.end_balance)) AS balance,
       ROUND(SUM(s.end_balance) / MAX(k.balance), 3) AS share_of_savings
FROM savings s
JOIN book k ON k.month = s.month
JOIN v_customer_products v ON v.customer_id = s.customer_id
WHERE v.distinct_products >= 3 OR EXISTS (SELECT 1 FROM loans l WHERE l.customer_id = s.customer_id AND l.product = 'mortgage')
GROUP BY s.month
UNION ALL
SELECT s.month, 'transactional-account holders',
       COUNT(DISTINCT s.customer_id),
       ROUND(SUM(s.end_balance)),
       ROUND(SUM(s.end_balance) / MAX(k.balance), 3)
FROM savings s
JOIN book k ON k.month = s.month
WHERE EXISTS (SELECT 1 FROM accounts x WHERE x.customer_id = s.customer_id AND x.product = 'payment')
GROUP BY s.month
UNION ALL
SELECT month, 'whole savings book', COUNT(DISTINCT customer_id), ROUND(SUM(end_balance)), 1.0
FROM savings
GROUP BY month
ORDER BY 1, 2
