-- @param customer_id STRING = C-000001
SELECT month, category, ROUND(SUM(-amount)) AS spend
FROM transactions
WHERE customer_id = :customer_id AND amount < 0
  AND category NOT IN ('fraud', 'withdrawal', 'outflow_to_competitor', 'transfer_to_savings')
GROUP BY ALL
ORDER BY 1, 2
