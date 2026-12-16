-- One customer's recent activity, newest first. Month-end interest postings are left out: they are
-- what the bank did, not what the customer did.
-- @param customer_id STRING = C-000001
-- @param limit INT = 40
SELECT t.txn_id, t.ts, t.amount, t.rail, t.category, t.counterparty, t.is_fraud, a.product
FROM transactions t JOIN accounts a ON a.account_id = t.account_id
WHERE t.customer_id = :customer_id AND t.rail <> 'interest'
ORDER BY t.ts DESC
LIMIT :limit
