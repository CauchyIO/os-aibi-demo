SELECT c.segment, r.region_name, COUNT(*) AS customers
FROM customers c JOIN regions r ON r.region_id = c.region_id
GROUP BY ALL
ORDER BY customers DESC
