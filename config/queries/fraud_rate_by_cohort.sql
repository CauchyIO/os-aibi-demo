-- Fraud per month by type family and account cohort, against open accounts, with detection split.
WITH months AS (SELECT DISTINCT month FROM account_balances_monthly),
cohorts AS (
  SELECT b.month, a.account_id,
         CASE WHEN a.product = 'business_checking' AND a.has_positive_pay THEN 'business with Positive Pay'
              WHEN a.product = 'business_checking' THEN 'business without Positive Pay'
              WHEN a.product = 'payment' AND a.opened_date > CAST(b.month || '-01' AS DATE) - INTERVAL 6 MONTH THEN 'payment account under 6 months'
              WHEN a.product = 'payment' THEN 'payment account 6 months or older'
              ELSE 'consumer' END AS cohort
  FROM account_balances_monthly b JOIN accounts a ON a.account_id = b.account_id
  WHERE a.is_transactional
),
families AS (
  SELECT f.*, CASE WHEN f.fraud_type IN ('counterfeit_check', 'check_washing') THEN 'check'
                   WHEN f.fraud_type IN ('phishing', 'bank_helpdesk_scam', 'ideal_invoice_scam', 'investment_scam', 'zelle_scam') THEN 'scam'
                   WHEN f.fraud_type IN ('account_takeover', 'ach_fraud') THEN 'takeover'
                   ELSE 'card' END AS family
  FROM fraud_cases f
)
SELECT c.month, c.cohort, fam.family,
       COUNT(DISTINCT c.account_id) AS open_accounts,
       COUNT(f.case_id) AS cases,
       ROUND(COALESCE(SUM(f.amount), 0)) AS attempted,
       ROUND(COALESCE(SUM(f.loss_amount), 0)) AS loss,
       ROUND(COALESCE(SUM(f.recovered_amount), 0)) AS recovered,
       SUM(CASE WHEN f.detected_by = 'customer' THEN 1 ELSE 0 END) AS customer_reported,
       ROUND(COUNT(f.case_id) * 1000.0 / NULLIF(COUNT(DISTINCT c.account_id), 0), 2) AS cases_per_1000
FROM cohorts c
CROSS JOIN (SELECT DISTINCT family FROM families) fam
LEFT JOIN families f ON f.account_id = c.account_id AND f.month = c.month AND f.family = fam.family
GROUP BY ALL
ORDER BY 1, 2, 3
