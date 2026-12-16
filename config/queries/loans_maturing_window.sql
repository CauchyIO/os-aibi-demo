-- @param as_of STRING = 2026-04
-- @param month_from STRING = 2026-05
-- @param month_to STRING = 2026-10
-- @param collateral STRING = office
-- @param limit INT = 50
SELECT l.loan_id, c.last_name AS borrower, c.customer_id, r.region_name, l.product, l.collateral_type,
       ROUND(m.outstanding_balance) AS outstanding, ROUND(l.balloon_amount) AS balloon, l.maturity_date,
       l.rate_type, l.index_name, m.interest_rate_pct AS current_coupon_pct, l.margin_pct,
       l.ltv AS ltv_at_origination, l.origination_date
FROM loans l
JOIN loan_balances_monthly m ON m.loan_id = l.loan_id AND m.month = :as_of
JOIN customers c ON c.customer_id = l.customer_id
JOIN regions r ON r.region_id = c.region_id
WHERE l.collateral_type = :collateral
  AND substr(CAST(l.maturity_date AS STRING), 1, 7) BETWEEN :month_from AND :month_to
ORDER BY l.balloon_amount DESC
LIMIT :limit
