SELECT month, COUNT(*) AS cases, ROUND(SUM(amount)) AS attempted, ROUND(SUM(loss_amount)) AS loss,
       ROUND(SUM(recovered_amount)) AS recovered
FROM fraud_cases
GROUP BY 1
ORDER BY 1
