-- Who moved money out to a competitor in a month range, with what they kept, who looks after them and where it went.
-- moved_to lists every bank the customer paid out to in the range, the largest amount first; banks_moved_to counts them.
-- kept_balance is what the customer's accounts of the product still held at month_to (one balance per account), the
-- list's order: the most still to keep first. relationship_owner is the partner on record (an intermediary or a banker,
-- owner_kind), NULL when none.
-- @param month_from STRING = 2025-11
-- @param month_to STRING = 2026-01
-- @param product STRING = savings
-- @param limit INT = 50
WITH RECURSIVE moves AS (
  SELECT a.customer_id, t.counterparty, -SUM(t.amount) AS moved,
         ROW_NUMBER() OVER (PARTITION BY a.customer_id ORDER BY -SUM(t.amount) DESC, t.counterparty) AS place
  FROM transactions t
  JOIN accounts a ON a.account_id = t.account_id
  WHERE t.category = 'outflow_to_competitor' AND t.month BETWEEN :month_from AND :month_to AND a.product = :product
  GROUP BY a.customer_id, t.counterparty
),
banks (customer_id, place, moved_to) AS (
  SELECT customer_id, place, CAST(counterparty AS STRING) FROM moves WHERE place = 1
  UNION ALL
  SELECT m.customer_id, m.place, b.moved_to || ', ' || m.counterparty
  FROM banks b
  JOIN moves m ON m.customer_id = b.customer_id AND m.place = b.place + 1
),
movers AS (
  SELECT customer_id, ROUND(SUM(moved)) AS moved_out, COUNT(*) AS banks_moved_to FROM moves GROUP BY customer_id
),
mover_accounts AS (
  SELECT DISTINCT a.customer_id, a.account_id
  FROM transactions t
  JOIN accounts a ON a.account_id = t.account_id
  WHERE t.category = 'outflow_to_competitor' AND t.month BETWEEN :month_from AND :month_to AND a.product = :product
),
kept AS (
  SELECT ma.customer_id, ROUND(COALESCE(SUM(b.end_balance), 0)) AS kept_balance
  FROM mover_accounts ma
  LEFT JOIN account_balances_monthly b ON b.account_id = ma.account_id AND b.month = :month_to
  GROUP BY ma.customer_id
)
SELECT c.customer_id, k.kept_balance, mv.moved_out, b.moved_to, p.partner_name AS relationship_owner,
       p.partner_kind AS owner_kind, mv.banks_moved_to,
       c.first_name, c.last_name, c.segment, r.region_name, v.distinct_products,
       CASE WHEN EXISTS (SELECT 1 FROM loans l WHERE l.customer_id = c.customer_id AND l.product LIKE '%mortgage%') THEN 1 ELSE 0 END AS has_mortgage,
       CASE WHEN EXISTS (SELECT 1 FROM accounts x WHERE x.customer_id = c.customer_id AND x.product IN ('payment', 'checking', 'business_checking')) THEN 1 ELSE 0 END AS has_transactional_account
FROM movers mv
JOIN banks b ON b.customer_id = mv.customer_id AND b.place = mv.banks_moved_to
JOIN kept k ON k.customer_id = mv.customer_id
JOIN customers c ON c.customer_id = mv.customer_id
JOIN regions r ON r.region_id = c.region_id
LEFT JOIN partners p ON p.partner_id = c.partner_id
JOIN v_customer_products v ON v.customer_id = c.customer_id
ORDER BY k.kept_balance DESC, mv.moved_out DESC, c.customer_id
LIMIT :limit
