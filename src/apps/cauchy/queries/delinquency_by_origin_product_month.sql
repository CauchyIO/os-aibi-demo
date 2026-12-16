SELECT month, origin, product,
       ROUND(SUM(outstanding_balance)) AS balance,
       ROUND(SUM(delinquent_balance)) AS delinquent,
       ROUND(SUM(delinquent_balance) / NULLIF(SUM(outstanding_balance), 0), 4) AS delinquent_share,
       ROUND(SUM(charged_off_balance)) AS charged_off
FROM v_monthly_loans
GROUP BY ALL
ORDER BY 1, 2, 3
