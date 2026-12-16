-- Cauchy: the interest-only affordability cohort in one row, tiered the way an adviser and the AFM read it:
-- cannot carry the interest alone at maturity (elevated risk), cannot carry a 30-year annuity, cannot carry a
-- 15-year annuity (the list to call), above 50% on the 15-year test, and failing with a reset inside 24 months.
-- Same income and rate assumptions as interest_only_affordability, and the same live loans (a balance above zero, CAU-2180).
-- @param as_of STRING = 2026-09
WITH rate AS (SELECT rate_pct FROM interest_rates WHERE rate_key = 'mortgage_10y' AND month = :as_of),
bal AS (SELECT loan_id, outstanding_balance FROM loan_balances_monthly WHERE month = :as_of),
tested AS (
  SELECT l.loan_id, l.fixed_rate_period_end, b.outstanding_balance,
         b.outstanding_balance * (rate.rate_pct / 100) / NULLIF(l.income_at_maturity, 0) AS interest_to_income,
         12 * b.outstanding_balance * (rate.rate_pct / 1200) / (1 - POWER(1 + rate.rate_pct / 1200, -360)) / NULLIF(l.income_at_maturity, 0) AS annuity_30y_to_income,
         12 * b.outstanding_balance * (rate.rate_pct / 1200) / (1 - POWER(1 + rate.rate_pct / 1200, -180)) / NULLIF(l.income_at_maturity, 0) AS payment_to_income
  FROM loans l JOIN bal b ON b.loan_id = l.loan_id CROSS JOIN rate
  WHERE l.product = 'mortgage' AND l.is_interest_only AND l.matures_after_pension_age AND l.maturity_date <= DATE '2040-12-31'
    AND b.outstanding_balance > 0
)
SELECT COUNT(*) AS tested,
       ROUND(SUM(outstanding_balance)) AS tested_balance,
       SUM(CASE WHEN interest_to_income > 0.3 THEN 1 ELSE 0 END) AS failing_interest_only,
       ROUND(SUM(CASE WHEN interest_to_income > 0.3 THEN outstanding_balance ELSE 0 END)) AS failing_interest_only_balance,
       SUM(CASE WHEN annuity_30y_to_income > 0.3 THEN 1 ELSE 0 END) AS failing_annuity_30y,
       ROUND(SUM(CASE WHEN annuity_30y_to_income > 0.3 THEN outstanding_balance ELSE 0 END)) AS failing_annuity_30y_balance,
       SUM(CASE WHEN payment_to_income > 0.3 THEN 1 ELSE 0 END) AS failing,
       ROUND(SUM(CASE WHEN payment_to_income > 0.3 THEN outstanding_balance ELSE 0 END)) AS failing_balance,
       SUM(CASE WHEN payment_to_income > 0.5 THEN 1 ELSE 0 END) AS failing_above_50,
       SUM(CASE WHEN payment_to_income > 0.3 AND fixed_rate_period_end IS NOT NULL
                 AND substr(CAST(fixed_rate_period_end AS STRING), 1, 7) > :as_of
                 AND fixed_rate_period_end <= CAST(:as_of || '-01' AS DATE) + INTERVAL 24 MONTH THEN 1 ELSE 0 END) AS failing_reset_24m
FROM tested
