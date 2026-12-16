-- @param customer_id STRING = C-000001
SELECT policy_id, product, start_date, end_date, annual_premium, channel, status
FROM insurance_policies
WHERE customer_id = :customer_id
ORDER BY start_date
