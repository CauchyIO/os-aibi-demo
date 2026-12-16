-- @param customer_id STRING = C-000001
SELECT c.customer_id, c.first_name, c.last_name, c.gender, c.age, c.segment, c.city, c.postal_code,
       r.region_name, c.email, c.origin, c.customer_since, c.annual_income, c.credit_score,
       c.is_business, c.has_positive_pay, c.churned_date, p.partner_name, p.partner_kind,
       v.distinct_products, v.deposit_accounts, v.loans, v.policies
FROM customers c
JOIN regions r ON r.region_id = c.region_id
LEFT JOIN partners p ON p.partner_id = c.partner_id
JOIN v_customer_products v ON v.customer_id = c.customer_id
WHERE c.customer_id = :customer_id
