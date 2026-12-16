-- Cauchy: how many salary-switch candidates each intermediary holds, and how well it has sold the payment account so far.
-- A candidate is what primary_bank_candidate_count counts: three or more other products (accounts, loans and active
-- policies), no payment account, not churned, no money moved to a competitor since month_from (CAU-2180).
-- `partners` is the number of rows before the limit (the intermediaries plus the customers with no intermediary on
-- record, one row), so the page can say how many it shows of how many.
-- @param as_of STRING = 2026-06
-- @param month_from STRING = 2025-12
-- @param limit INT = 30
WITH other AS (
  SELECT c.customer_id, c.partner_id,
         (SELECT COUNT(DISTINCT a.product) FROM accounts a WHERE a.customer_id = c.customer_id AND a.product <> 'payment')
         + (SELECT COUNT(DISTINCT l.product) FROM loans l WHERE l.customer_id = c.customer_id)
         + (SELECT COUNT(DISTINCT i.product) FROM insurance_policies i WHERE i.customer_id = c.customer_id AND i.status = 'active') AS other_products,
         EXISTS (SELECT 1 FROM accounts a WHERE a.customer_id = c.customer_id AND a.product = 'payment') AS has_payment,
         EXISTS (SELECT 1 FROM transactions t JOIN accounts a2 ON a2.account_id = t.account_id
                 WHERE a2.customer_id = c.customer_id AND t.category = 'outflow_to_competitor'
                   AND t.month > :month_from AND t.month <= :as_of) AS moved_out
  FROM customers c WHERE c.churned_date IS NULL
)
SELECT COALESCE(p.partner_name, 'no intermediary on record') AS intermediary, r.region_name,
       COUNT(*) AS customers,
       SUM(CASE WHEN has_payment THEN 1 ELSE 0 END) AS adopters,
       ROUND(AVG(CASE WHEN has_payment THEN 1.0 ELSE 0.0 END), 3) AS adoption_rate,
       SUM(CASE WHEN NOT has_payment AND other_products >= 3 AND NOT moved_out THEN 1 ELSE 0 END) AS candidates,
       COUNT(*) OVER () AS partners
FROM other o
LEFT JOIN partners p ON p.partner_id = o.partner_id
LEFT JOIN regions r ON r.region_id = p.region_id
GROUP BY ALL
ORDER BY candidates DESC
LIMIT :limit
