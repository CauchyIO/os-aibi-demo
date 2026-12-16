-- Outstanding balance at a month, by the month the loan matures and its collateral; balloons are the refinancing need.
-- @param as_of STRING = 2026-04
SELECT substr(CAST(l.maturity_date AS STRING), 1, 7) AS maturity_month, l.collateral_type, l.rate_type,
       COUNT(*) AS loans,
       ROUND(SUM(m.outstanding_balance)) AS outstanding,
       ROUND(SUM(l.balloon_amount)) AS balloon,
       ROUND(SUM(CASE WHEN l.rate_type = 'fixed' THEN l.balloon_amount ELSE 0 END)) AS fixed_balloon
FROM loans l JOIN loan_balances_monthly m ON m.loan_id = l.loan_id AND m.month = :as_of
WHERE l.maturity_date > DATE '2024-10-01'
GROUP BY ALL
ORDER BY 1, 2
