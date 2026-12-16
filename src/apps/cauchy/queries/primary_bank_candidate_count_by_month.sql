-- Cauchy: primary_bank_candidate_count for every month up to as_of, one row per month: how many salary-switch candidates
-- there are. Same definition as primary_bank_candidates: three or more other products, no payment account, not
-- churned, no money moved to a competitor in the 6 months ending at that month. Each month's row is the one
-- primary_bank_candidate_count gives with as_of = that month and month_from = six months before it. For the OKR
-- series in one run (CAU-2251).
-- @param as_of STRING = 2026-09
WITH months AS (
  SELECT month, CAST(substr(month, 1, 4) AS INT) * 12 + CAST(substr(month, 6, 2) AS INT) AS idx
  FROM (SELECT DISTINCT month FROM account_balances_monthly WHERE month <= :as_of) d
),
other AS (
  SELECT c.customer_id,
         (SELECT COUNT(DISTINCT a.product) FROM accounts a WHERE a.customer_id = c.customer_id AND a.product <> 'payment')
         + (SELECT COUNT(DISTINCT l.product) FROM loans l WHERE l.customer_id = c.customer_id)
         + (SELECT COUNT(DISTINCT i.product) FROM insurance_policies i WHERE i.customer_id = c.customer_id AND i.status = 'active') AS other_products
  FROM customers c
),
eligible AS (
  SELECT c.customer_id
  FROM customers c
  JOIN other o ON o.customer_id = c.customer_id
  WHERE o.other_products >= 3 AND c.churned_date IS NULL
    AND NOT EXISTS (SELECT 1 FROM accounts a WHERE a.customer_id = c.customer_id AND a.product = 'payment')
),
moved AS (
  SELECT DISTINCT a2.customer_id, CAST(substr(t.month, 1, 4) AS INT) * 12 + CAST(substr(t.month, 6, 2) AS INT) AS idx
  FROM transactions t JOIN accounts a2 ON a2.account_id = t.account_id
  WHERE t.category = 'outflow_to_competitor'
),
blocked AS (
  SELECT DISTINCT mo.month, m.customer_id
  FROM months mo JOIN moved m ON m.idx <= mo.idx AND m.idx > mo.idx - 6
)
SELECT mo.month, SUM(CASE WHEN x.customer_id IS NULL THEN 1 ELSE 0 END) AS candidates
FROM months mo
CROSS JOIN eligible e
LEFT JOIN blocked x ON x.month = mo.month AND x.customer_id = e.customer_id
GROUP BY mo.month
ORDER BY 1
