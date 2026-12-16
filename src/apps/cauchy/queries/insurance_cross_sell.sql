SELECT c.segment,
       COUNT(DISTINCT c.customer_id) AS customers,
       COUNT(DISTINCT i.customer_id) AS with_policy,
       ROUND(COALESCE(SUM(i.annual_commission), 0)) AS annual_commission
FROM customers c
LEFT JOIN insurance_policies i ON i.customer_id = c.customer_id AND i.status = 'active'
GROUP BY 1
ORDER BY 2 DESC
