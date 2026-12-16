-- @param q STRING = a
-- @param limit INT = 25
SELECT c.customer_id, c.first_name, c.last_name, c.city, c.segment, c.origin, v.distinct_products
FROM customers c JOIN v_customer_products v ON v.customer_id = c.customer_id
WHERE LOWER(c.last_name) LIKE LOWER(:q) || '%' OR c.customer_id = :q
ORDER BY c.last_name, c.first_name
LIMIT :limit
