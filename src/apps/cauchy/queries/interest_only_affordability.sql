-- Cauchy: the interest-only borrowers who reach pension age before maturity, tested on income at maturity.
-- Payment = annuity over 15 years at the current 10-year mortgage rate on the outstanding balance.
-- Only loans still live at the month (a balance above zero), as interest_only_cohort counts them (CAU-2180).
-- @param as_of STRING = 2026-06
-- @param limit INT = 100
WITH rate AS (SELECT rate_pct FROM interest_rates WHERE rate_key = 'mortgage_10y' AND month = :as_of),
bal AS (SELECT loan_id, outstanding_balance, interest_rate_pct FROM loan_balances_monthly WHERE month = :as_of)
SELECT l.loan_id, c.customer_id, c.first_name, c.last_name, c.age, l.age_at_maturity, r.region_name,
       COALESCE(p.partner_name, 'no intermediary on record') AS intermediary,
       ROUND(b.outstanding_balance) AS outstanding, l.maturity_date, l.energy_label, l.current_ltv,
       b.interest_rate_pct AS current_coupon_pct, l.fixed_rate_period_end,
       ROUND(l.income_at_maturity) AS income_at_maturity,
       ROUND(12 * b.outstanding_balance * (rate.rate_pct / 1200) / (1 - POWER(1 + rate.rate_pct / 1200, -180))) AS annual_payment_after_conversion,
       ROUND(12 * b.outstanding_balance * (rate.rate_pct / 1200) / (1 - POWER(1 + rate.rate_pct / 1200, -180)) / NULLIF(l.income_at_maturity, 0), 3) AS payment_to_income
FROM loans l
JOIN bal b ON b.loan_id = l.loan_id
JOIN customers c ON c.customer_id = l.customer_id
JOIN regions r ON r.region_id = c.region_id
LEFT JOIN partners p ON p.partner_id = c.partner_id
CROSS JOIN rate
WHERE l.product = 'mortgage' AND l.is_interest_only AND l.matures_after_pension_age AND l.maturity_date <= DATE '2040-12-31'
  AND b.outstanding_balance > 0
ORDER BY payment_to_income DESC
LIMIT :limit
