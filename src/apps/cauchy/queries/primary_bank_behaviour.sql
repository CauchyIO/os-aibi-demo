-- Cauchy: holding against using. A customer is primary when income lands on the payment account in 3 of the last 6 months.
-- Holders are the accounts open at the end of the as-of month: opened by then and not closed by then (CAU-2180).
-- @param as_of STRING = 2026-06
-- @param month_from STRING = 2025-12
WITH inflow AS (
  SELECT t.customer_id, t.month
  FROM transactions t JOIN accounts a ON a.account_id = t.account_id
  WHERE a.product = 'payment' AND t.category IN ('salary', 'pension', 'business_income')
  GROUP BY ALL
),
window6 AS (
  SELECT customer_id, COUNT(*) AS inflow_months
  FROM inflow
  WHERE month <= :as_of AND month > :month_from
  GROUP BY 1
)
SELECT COUNT(DISTINCT a.customer_id) AS holders,
       COUNT(DISTINCT CASE WHEN w.inflow_months >= 3 THEN a.customer_id END) AS primary_users,
       COUNT(DISTINCT CASE WHEN w.inflow_months BETWEEN 1 AND 2 THEN a.customer_id END) AS occasional_users,
       COUNT(DISTINCT CASE WHEN w.inflow_months IS NULL THEN a.customer_id END) AS dormant
FROM accounts a LEFT JOIN window6 w ON w.customer_id = a.customer_id
WHERE a.product = 'payment' AND a.opened_date < CAST(:as_of || '-01' AS DATE) + INTERVAL 1 MONTH
  AND (a.closed_date IS NULL OR a.closed_date >= CAST(:as_of || '-01' AS DATE) + INTERVAL 1 MONTH)
