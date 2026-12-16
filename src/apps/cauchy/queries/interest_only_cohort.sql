-- Cauchy: interest-only mortgages still live at a month, by age at maturity and maturity period, with
-- what they still owe (CAU-2180: matured loans and original amounts no longer count).
-- @param as_of STRING = 2026-09
SELECT CASE WHEN l.age_at_maturity >= 67 THEN 'past pension age at maturity' ELSE 'working age at maturity' END AS cohort,
       CASE WHEN l.maturity_date <= DATE '2032-12-31' THEN 'by 2032'
            WHEN l.maturity_date <= DATE '2038-12-31' THEN '2033 to 2038'
            WHEN l.maturity_date <= DATE '2045-12-31' THEN '2039 to 2045' ELSE 'after 2045' END AS maturity_period,
       COUNT(*) AS loans, ROUND(SUM(m.outstanding_balance)) AS exposure
FROM loans l JOIN loan_balances_monthly m ON m.loan_id = l.loan_id AND m.month = :as_of
WHERE l.product = 'mortgage' AND l.is_interest_only AND m.outstanding_balance > 0
GROUP BY ALL
ORDER BY 2, 1
