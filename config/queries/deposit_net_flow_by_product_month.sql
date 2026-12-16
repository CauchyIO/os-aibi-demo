-- Net flow per product per month, the series the deposit-watch agent reads.
SELECT b.month, a.product, ROUND(SUM(b.net_flow)) AS net_flow, ROUND(SUM(b.end_balance)) AS end_balance,
       COUNT(*) AS accounts
FROM account_balances_monthly b JOIN accounts a ON a.account_id = b.account_id
GROUP BY ALL
ORDER BY 1, 2
