-- @param month_from STRING = 2024-10
-- @param month_to STRING = 2026-09
SELECT month, product,
       ROUND(SUM(end_balance)) AS balance,
       ROUND(SUM(interest_paid)) AS interest_paid,
       SUM(accounts) AS accounts
FROM v_monthly_deposits
WHERE month BETWEEN :month_from AND :month_to
GROUP BY ALL
ORDER BY 1, 2
