-- Cauchy: fixed-rate periods ending within 24 months of a month, and the coupon they leave behind.
-- @param as_of STRING = 2026-06
SELECT substr(CAST(l.fixed_rate_period_end AS STRING), 1, 7) AS reset_month, COUNT(*) AS loans,
       ROUND(SUM(m.outstanding_balance)) AS outstanding, ROUND(AVG(m.interest_rate_pct), 2) AS avg_coupon_pct,
       SUM(CASE WHEN l.is_interest_only THEN 1 ELSE 0 END) AS interest_only
FROM loans l JOIN loan_balances_monthly m ON m.loan_id = l.loan_id AND m.month = :as_of
WHERE l.product = 'mortgage' AND l.fixed_rate_period_end IS NOT NULL
  AND substr(CAST(l.fixed_rate_period_end AS STRING), 1, 7) > :as_of
  AND l.fixed_rate_period_end <= CAST(:as_of || '-01' AS DATE) + INTERVAL 24 MONTH
GROUP BY 1
ORDER BY 1
