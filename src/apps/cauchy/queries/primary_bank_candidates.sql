-- Cauchy: the salary-switch list. Three or more other products, no payment account, no money moved to a competitor
-- in the last six months, ranked by how much their segment has adopted so far, then by income.
-- @param as_of STRING = 2026-06
-- @param month_from STRING = 2025-12
-- @param limit INT = 100
WITH seg_rate AS (
  SELECT c.segment, AVG(CASE WHEN EXISTS (SELECT 1 FROM accounts a WHERE a.customer_id = c.customer_id AND a.product = 'payment') THEN 1.0 ELSE 0.0 END) AS adoption_rate
  FROM customers c GROUP BY 1
),
other AS (
  SELECT c.customer_id,
         (SELECT COUNT(DISTINCT a.product) FROM accounts a WHERE a.customer_id = c.customer_id AND a.product <> 'payment')
         + (SELECT COUNT(DISTINCT l.product) FROM loans l WHERE l.customer_id = c.customer_id)
         + (SELECT COUNT(DISTINCT i.product) FROM insurance_policies i WHERE i.customer_id = c.customer_id AND i.status = 'active') AS other_products
  FROM customers c
)
SELECT c.customer_id, c.first_name, c.last_name, c.segment, c.age, r.region_name,
       COALESCE(p.partner_name, 'no intermediary on record') AS intermediary, o.other_products,
       ROUND(c.annual_income) AS annual_income, ROUND(s.adoption_rate, 3) AS segment_adoption_rate
FROM customers c
JOIN regions r ON r.region_id = c.region_id
LEFT JOIN partners p ON p.partner_id = c.partner_id
JOIN other o ON o.customer_id = c.customer_id
JOIN seg_rate s ON s.segment = c.segment
WHERE o.other_products >= 3 AND c.churned_date IS NULL
  AND NOT EXISTS (SELECT 1 FROM accounts a WHERE a.customer_id = c.customer_id AND a.product = 'payment')
  AND NOT EXISTS (SELECT 1 FROM transactions t JOIN accounts a2 ON a2.account_id = t.account_id
                  WHERE a2.customer_id = c.customer_id AND t.category = 'outflow_to_competitor'
                    AND t.month > :month_from AND t.month <= :as_of)
ORDER BY s.adoption_rate DESC, c.annual_income DESC
LIMIT :limit
