-- The most recent fraud cases, newest month first (the month the table shows), then by when each was opened, so a
-- case reported late does not sit above a newer month's (CAU-2197).
-- @param limit INT = 50
SELECT f.case_id, f.month, f.fraud_type, f.amount, f.loss_amount, f.detected_by, f.status,
       c.customer_id, c.first_name, c.last_name, c.segment, a.product
FROM fraud_cases f
JOIN customers c ON c.customer_id = f.customer_id
JOIN accounts a ON a.account_id = f.account_id
ORDER BY f.month DESC, f.opened_ts DESC, f.case_id
LIMIT :limit
