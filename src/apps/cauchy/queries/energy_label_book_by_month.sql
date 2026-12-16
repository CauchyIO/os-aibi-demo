-- Cauchy: energy_label_book for every month up to as_of, one row per month and energy label: the mortgages on the book
-- at that month end by label; LTV and headroom (80% of current value minus the balance) at today's values, as in
-- energy_label_book. Each month's rows are the ones energy_label_book gives with as_of = that month. For the OKR
-- series in one run (CAU-2251).
-- @param as_of STRING = 2026-09
SELECT m.month, l.energy_label, COUNT(*) AS loans, ROUND(SUM(m.outstanding_balance)) AS outstanding,
       ROUND(AVG(l.current_ltv), 3) AS avg_current_ltv,
       SUM(CASE WHEN 0.8 * l.current_property_value - m.outstanding_balance >= 20000 THEN 1 ELSE 0 END) AS with_headroom,
       ROUND(SUM(GREATEST(0.8 * l.current_property_value - m.outstanding_balance, 0))) AS headroom
FROM loans l JOIN loan_balances_monthly m ON m.loan_id = l.loan_id
WHERE l.product = 'mortgage' AND m.month <= :as_of
GROUP BY 1, 2
ORDER BY 1, 2
