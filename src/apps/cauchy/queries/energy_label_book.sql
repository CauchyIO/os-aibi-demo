-- Cauchy: the mortgage book by energy label at today's values: headroom is 80% of current value minus the balance.
-- @param as_of STRING = 2026-09
SELECT l.energy_label, COUNT(*) AS loans, ROUND(SUM(m.outstanding_balance)) AS outstanding,
       ROUND(AVG(l.current_ltv), 3) AS avg_current_ltv,
       SUM(CASE WHEN 0.8 * l.current_property_value - m.outstanding_balance >= 20000 THEN 1 ELSE 0 END) AS with_headroom,
       ROUND(SUM(GREATEST(0.8 * l.current_property_value - m.outstanding_balance, 0))) AS headroom
FROM loans l JOIN loan_balances_monthly m ON m.loan_id = l.loan_id AND m.month = :as_of
WHERE l.product = 'mortgage'
GROUP BY 1
ORDER BY 1
