-- Base rates per deposit product: how many holders hold two or more products, and a payment account.
SELECT a.product,
       COUNT(DISTINCT a.customer_id) AS holders,
       ROUND(AVG(CASE WHEN v.distinct_products >= 2 THEN 1.0 ELSE 0.0 END), 3) AS multi_product_share,
       ROUND(AVG(CASE WHEN EXISTS (SELECT 1 FROM accounts x WHERE x.customer_id = a.customer_id AND x.product IN ('payment', 'checking', 'business_checking')) THEN 1.0 ELSE 0.0 END), 3) AS transactional_share
FROM accounts a JOIN v_customer_products v ON v.customer_id = a.customer_id
GROUP BY 1
