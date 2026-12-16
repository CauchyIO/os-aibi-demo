-- Cauchy: mortgages originated per month: count, volume, and how many are interest-only, NHG-backed or label A.
SELECT substr(CAST(origination_date AS STRING), 1, 7) AS month,
       COUNT(*) AS loans,
       ROUND(SUM(original_amount)) AS volume,
       SUM(CASE WHEN is_interest_only THEN 1 ELSE 0 END) AS interest_only,
       SUM(CASE WHEN has_nhg THEN 1 ELSE 0 END) AS nhg,
       SUM(CASE WHEN energy_label = 'A' THEN 1 ELSE 0 END) AS label_a,
       ROUND(AVG(interest_rate_pct), 2) AS avg_rate_pct
FROM loans
WHERE product = 'mortgage' AND origination_date >= DATE '2024-10-01'
GROUP BY 1
ORDER BY 1
