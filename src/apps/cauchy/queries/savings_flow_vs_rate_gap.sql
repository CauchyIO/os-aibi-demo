-- Cauchy: savings net flow per month next to the bank's rate and the competitor rate.
SELECT f.month, ROUND(f.net_flow) AS net_flow, s.rate_pct AS savings_rate, m.rate_pct AS market_rate,
       ROUND(m.rate_pct - s.rate_pct, 2) AS rate_gap
FROM (
  SELECT b.month, SUM(b.net_flow) AS net_flow
  FROM account_balances_monthly b JOIN accounts a ON a.account_id = b.account_id
  WHERE a.product = 'savings' GROUP BY 1
) f
JOIN interest_rates s ON s.month = f.month AND s.rate_key = 'savings'
JOIN interest_rates m ON m.month = f.month AND m.rate_key = 'market_savings'
ORDER BY 1
