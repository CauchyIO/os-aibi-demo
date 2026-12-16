-- Cauchy: how many salary-switch candidates there are in total (the list query pages through them).
-- Same definition as primary_bank_candidates: three or more other products, no payment account,
-- not churned, no money moved to a competitor since month_from.
-- @param as_of STRING = 2026-06
-- @param month_from STRING = 2025-12
WITH other AS (
  SELECT c.customer_id,
         (SELECT COUNT(DISTINCT a.product) FROM accounts a WHERE a.customer_id = c.customer_id AND a.product <> 'payment')
         + (SELECT COUNT(DISTINCT l.product) FROM loans l WHERE l.customer_id = c.customer_id)
         + (SELECT COUNT(DISTINCT i.product) FROM insurance_policies i WHERE i.customer_id = c.customer_id AND i.status = 'active') AS other_products
  FROM customers c
)
SELECT COUNT(*) AS candidates
FROM customers c
JOIN other o ON o.customer_id = c.customer_id
WHERE o.other_products >= 3 AND c.churned_date IS NULL
  AND NOT EXISTS (SELECT 1 FROM accounts a WHERE a.customer_id = c.customer_id AND a.product = 'payment')
  AND NOT EXISTS (SELECT 1 FROM transactions t JOIN accounts a2 ON a2.account_id = t.account_id
                  WHERE a2.customer_id = c.customer_id AND t.category = 'outflow_to_competitor'
                    AND t.month > :month_from AND t.month <= :as_of)
