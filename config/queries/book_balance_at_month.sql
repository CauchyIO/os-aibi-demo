-- Total loan book and CRE concentration at a month.
-- @param month STRING = 2026-04
SELECT ROUND(SUM(m.outstanding_balance)) AS total_loans,
       ROUND(SUM(CASE WHEN l.product IN ('cre_non_owner_occupied', 'cre_owner_occupied', 'multifamily', 'construction') THEN m.outstanding_balance ELSE 0 END)) AS cre_balance,
       ROUND(SUM(CASE WHEN l.collateral_type = 'office' THEN m.outstanding_balance ELSE 0 END)) AS office_balance
FROM loan_balances_monthly m JOIN loans l ON l.loan_id = m.loan_id
WHERE m.month = :month
