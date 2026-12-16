SELECT d.month, r.region_name, r.is_expansion_market, ROUND(SUM(d.end_balance)) AS balance
FROM v_monthly_deposits d JOIN regions r ON r.region_id = d.region_id
GROUP BY ALL
ORDER BY 1, 2
