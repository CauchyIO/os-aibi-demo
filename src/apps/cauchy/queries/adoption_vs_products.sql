-- Cauchy: adopters against the rest, counting products other than the payment account, and churn only after opening.
WITH prod AS (
  SELECT c.customer_id,
         (SELECT COUNT(DISTINCT a.product) FROM accounts a WHERE a.customer_id = c.customer_id AND a.product <> 'payment')
         + (SELECT COUNT(DISTINCT l.product) FROM loans l WHERE l.customer_id = c.customer_id)
         + (SELECT COUNT(DISTINCT i.product) FROM insurance_policies i WHERE i.customer_id = c.customer_id AND i.status = 'active') AS other_products,
         (SELECT MIN(a.opened_date) FROM accounts a WHERE a.customer_id = c.customer_id AND a.product = 'payment') AS payment_opened,
         c.churned_date
  FROM customers c
)
SELECT CASE WHEN payment_opened IS NOT NULL THEN 'payment account' ELSE 'no payment account' END AS cohort,
       COUNT(*) AS customers,
       ROUND(AVG(other_products), 2) AS avg_other_products,
       ROUND(AVG(CASE WHEN churned_date IS NOT NULL AND (payment_opened IS NULL OR churned_date > payment_opened) THEN 1.0 ELSE 0.0 END), 3) AS churn_share
FROM prod
GROUP BY 1
ORDER BY 1
