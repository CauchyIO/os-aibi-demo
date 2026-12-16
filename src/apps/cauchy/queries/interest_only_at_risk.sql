-- Cauchy: the affordability-scan list: live interest-only mortgages of customers aged 55 or over, maturing by the end
-- of 2032, ordered by loan-to-income; `loans` is how many there are before the limit (paid-off and charged-off
-- loans left out, the live list of CAU-2221's curated answer; CAU-2222).
-- @param limit INT = 100
SELECT c.customer_id, c.first_name, c.last_name, c.age, r.region_name, ROUND(c.annual_income) AS annual_income,
       l.loan_id, ROUND(l.original_amount) AS amount, l.maturity_date, l.energy_label, l.ltv,
       ROUND(l.original_amount / NULLIF(c.annual_income, 0), 1) AS loan_to_income,
       COUNT(*) OVER () AS loans
FROM loans l JOIN customers c ON c.customer_id = l.customer_id JOIN regions r ON r.region_id = c.region_id
WHERE l.product = 'mortgage' AND l.is_interest_only AND c.age >= 55 AND l.maturity_date <= DATE '2032-12-31'
  AND l.status_at_window_end IN ('current', 'delinquent')
ORDER BY loan_to_income DESC
LIMIT :limit
