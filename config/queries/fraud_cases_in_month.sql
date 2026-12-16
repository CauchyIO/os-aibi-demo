-- The cases of a month for a type family, with the customer, channel and detection.
-- @param month STRING = 2026-06
-- @param family STRING = scam
-- @param limit INT = 40
SELECT f.case_id, c.customer_id, c.first_name, c.last_name, c.segment, a.product, f.fraud_type, f.channel,
       f.amount, f.loss_amount, f.detected_by, f.reported_month, f.status
FROM fraud_cases f
JOIN accounts a ON a.account_id = f.account_id
JOIN customers c ON c.customer_id = f.customer_id
WHERE f.month = :month
  AND CASE WHEN f.fraud_type IN ('counterfeit_check', 'check_washing') THEN 'check'
           WHEN f.fraud_type IN ('phishing', 'bank_helpdesk_scam', 'ideal_invoice_scam', 'investment_scam', 'zelle_scam') THEN 'scam'
           WHEN f.fraud_type IN ('account_takeover', 'ach_fraud') THEN 'takeover'
           ELSE 'card' END = :family
ORDER BY f.amount DESC
LIMIT :limit
