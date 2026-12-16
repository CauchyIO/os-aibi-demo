SELECT distinct_products, COUNT(*) AS customers
FROM v_customer_products
GROUP BY 1
ORDER BY 1
