-- Customers, business customers and churn over the window. Common dialect: runs on DuckDB and Databricks SQL.
SELECT COUNT(*) AS customers,
       SUM(CASE WHEN is_business THEN 1 ELSE 0 END) AS business_customers,
       COUNT(churned_date) AS churned,
       COUNT(*) - COUNT(churned_date) AS active,
       SUM(CASE WHEN origin = 'new' THEN 1 ELSE 0 END) AS new_in_window,
       SUM(CASE WHEN origin LIKE 'acquired:%' THEN 1 ELSE 0 END) AS acquired,
       SUM(CASE WHEN origin LIKE 'acquired:%' AND churned_date IS NULL THEN 1 ELSE 0 END) AS active_acquired
FROM customers
