SELECT month, fraud_type, COUNT(*) AS cases, ROUND(SUM(amount)) AS amount, ROUND(SUM(loss_amount)) AS loss
FROM fraud_cases
GROUP BY ALL
ORDER BY 1, 2
