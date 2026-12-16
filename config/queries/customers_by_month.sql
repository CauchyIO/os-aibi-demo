-- Customers on the book at each month end, and who joined and left in the month, by segment, origin and market.
WITH months AS (SELECT DISTINCT month FROM account_balances_monthly)
SELECT m.month, c.segment, c.origin, r.is_expansion_market,
       SUM(CASE WHEN c.on_book_since <= last_day(CAST(m.month || '-01' AS DATE))
                 AND (c.churned_date IS NULL OR c.churned_date > last_day(CAST(m.month || '-01' AS DATE))) THEN 1 ELSE 0 END) AS active,
       SUM(CASE WHEN substr(CAST(c.on_book_since AS STRING), 1, 7) = m.month THEN 1 ELSE 0 END) AS joined,
       SUM(CASE WHEN substr(CAST(c.churned_date AS STRING), 1, 7) = m.month THEN 1 ELSE 0 END) AS churned
FROM months m
CROSS JOIN customers c
JOIN regions r ON r.region_id = c.region_id
GROUP BY ALL
ORDER BY 1, 2, 3, 4
