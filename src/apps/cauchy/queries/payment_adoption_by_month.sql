-- Cauchy: payment accounts opened per month since the May 2025 launch, cumulative.
SELECT m.month, m.accounts_opened, SUM(m.accounts_opened) OVER (ORDER BY m.month) AS cumulative
FROM (
  SELECT substr(CAST(opened_date AS STRING), 1, 7) AS month, COUNT(*) AS accounts_opened
  FROM accounts WHERE product = 'payment' GROUP BY 1
) m
ORDER BY 1
