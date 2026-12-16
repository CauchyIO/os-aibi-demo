-- Cauchy: fraud cases per month, and how many hit payment accounts.
SELECT f.month, COUNT(*) AS cases, ROUND(SUM(f.loss_amount)) AS loss,
       SUM(CASE WHEN a.product = 'payment' THEN 1 ELSE 0 END) AS on_payment_accounts
FROM fraud_cases f JOIN accounts a ON a.account_id = f.account_id
GROUP BY 1
ORDER BY 1
