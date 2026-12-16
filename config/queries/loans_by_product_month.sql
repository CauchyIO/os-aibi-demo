SELECT month, product,
       ROUND(SUM(outstanding_balance)) AS balance,
       ROUND(SUM(delinquent_balance)) AS delinquent,
       ROUND(SUM(charged_off_balance)) AS charged_off,
       SUM(loans) AS loans
FROM v_monthly_loans
GROUP BY ALL
ORDER BY 1, 2
