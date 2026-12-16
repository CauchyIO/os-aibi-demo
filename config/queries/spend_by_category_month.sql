SELECT month, category, COUNT(*) AS transactions, ROUND(SUM(-amount)) AS spend
FROM transactions
WHERE amount < 0 AND category <> 'fraud'
GROUP BY ALL
ORDER BY 1, 2
