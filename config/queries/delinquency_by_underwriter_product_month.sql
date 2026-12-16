-- Loans by who underwrote them (this bank or an acquired one), with counts and balances per delinquency bucket.
SELECT m.month, l.product, l.underwritten_by, l.origin,
       COUNT(*) AS loans,
       SUM(CASE WHEN m.days_past_due >= 30 THEN 1 ELSE 0 END) AS delinquent_loans,
       SUM(CASE WHEN m.days_past_due = 30 THEN 1 ELSE 0 END) AS dpd30,
       SUM(CASE WHEN m.days_past_due = 60 THEN 1 ELSE 0 END) AS dpd60,
       SUM(CASE WHEN m.days_past_due >= 90 THEN 1 ELSE 0 END) AS dpd90_plus,
       ROUND(SUM(m.outstanding_balance)) AS balance,
       ROUND(SUM(CASE WHEN m.days_past_due >= 30 THEN m.outstanding_balance ELSE 0 END)) AS delinquent_balance,
       ROUND(SUM(CASE WHEN m.days_past_due >= 90 THEN m.outstanding_balance ELSE 0 END)) AS dpd90_balance,
       ROUND(SUM(CASE WHEN m.status = 'charged_off' THEN m.outstanding_balance ELSE 0 END)) AS charged_off
FROM loan_balances_monthly m JOIN loans l ON l.loan_id = m.loan_id
GROUP BY ALL
ORDER BY 1, 2, 3
