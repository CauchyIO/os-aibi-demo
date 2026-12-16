-- Cauchy: what a loyalty tier on savings would cost, by who would get it, at the current rate gap.
-- @param month STRING = 2026-01
SELECT 'mortgage or 3+ products' AS tier,
       COUNT(DISTINCT a.customer_id) AS holders,
       ROUND(SUM(b.end_balance)) AS balance,
       ROUND(SUM(b.end_balance) / (SELECT SUM(end_balance) FROM account_balances_monthly x JOIN accounts y ON y.account_id = x.account_id WHERE y.product = 'savings' AND x.month = :month), 3) AS share_of_savings
FROM accounts a
JOIN account_balances_monthly b ON b.account_id = a.account_id AND b.month = :month
JOIN v_customer_products v ON v.customer_id = a.customer_id
WHERE a.product = 'savings'
  AND (v.distinct_products >= 3 OR EXISTS (SELECT 1 FROM loans l WHERE l.customer_id = a.customer_id AND l.product = 'mortgage'))
UNION ALL
SELECT 'transactional-account holders' AS tier,
       COUNT(DISTINCT a.customer_id),
       ROUND(SUM(b.end_balance)),
       ROUND(SUM(b.end_balance) / (SELECT SUM(end_balance) FROM account_balances_monthly x JOIN accounts y ON y.account_id = x.account_id WHERE y.product = 'savings' AND x.month = :month), 3)
FROM accounts a
JOIN account_balances_monthly b ON b.account_id = a.account_id AND b.month = :month
WHERE a.product = 'savings'
  AND EXISTS (SELECT 1 FROM accounts x WHERE x.customer_id = a.customer_id AND x.product = 'payment')
UNION ALL
SELECT 'whole savings book', COUNT(DISTINCT a.customer_id), ROUND(SUM(b.end_balance)), 1.0
FROM accounts a JOIN account_balances_monthly b ON b.account_id = a.account_id AND b.month = :month
WHERE a.product = 'savings'
