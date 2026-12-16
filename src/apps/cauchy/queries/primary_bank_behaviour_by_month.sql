-- Cauchy: primary_bank_behaviour for every month up to as_of, one row per month: holding against using. A customer is
-- primary when income lands on the payment account in 3 of the 6 months ending at that month; holders are the
-- payment accounts open at that month end. Each month's row is the one primary_bank_behaviour gives with
-- as_of = that month and month_from = six months before it. For the OKR series in one run (CAU-2251).
-- @param as_of STRING = 2026-09
WITH months AS (
  SELECT month, CAST(substr(month, 1, 4) AS INT) * 12 + CAST(substr(month, 6, 2) AS INT) AS idx
  FROM (SELECT DISTINCT month FROM account_balances_monthly WHERE month <= :as_of) d
),
inflow AS (
  SELECT t.customer_id, t.month, CAST(substr(t.month, 1, 4) AS INT) * 12 + CAST(substr(t.month, 6, 2) AS INT) AS idx
  FROM transactions t JOIN accounts a ON a.account_id = t.account_id
  WHERE a.product = 'payment' AND t.category IN ('salary', 'pension', 'business_income')
  GROUP BY ALL
),
window6 AS (
  SELECT mo.month, i.customer_id, COUNT(*) AS inflow_months
  FROM months mo JOIN inflow i ON i.idx <= mo.idx AND i.idx > mo.idx - 6
  GROUP BY 1, 2
),
holders AS (
  SELECT mo.month, a.customer_id
  FROM months mo JOIN accounts a
    ON a.product = 'payment' AND a.opened_date < CAST(mo.month || '-01' AS DATE) + INTERVAL 1 MONTH
   AND (a.closed_date IS NULL OR a.closed_date >= CAST(mo.month || '-01' AS DATE) + INTERVAL 1 MONTH)
)
SELECT mo.month,
       COUNT(DISTINCT h.customer_id) AS holders,
       COUNT(DISTINCT CASE WHEN w.inflow_months >= 3 THEN h.customer_id END) AS primary_users,
       COUNT(DISTINCT CASE WHEN w.inflow_months BETWEEN 1 AND 2 THEN h.customer_id END) AS occasional_users,
       COUNT(DISTINCT CASE WHEN w.inflow_months IS NULL THEN h.customer_id END) AS dormant
FROM months mo
LEFT JOIN holders h ON h.month = mo.month
LEFT JOIN window6 w ON w.month = mo.month AND w.customer_id = h.customer_id
GROUP BY mo.month
ORDER BY 1
