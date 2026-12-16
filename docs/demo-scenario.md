# Demo Scenario and Dataset

One bank, one app, one synthetic dataset. This document records what Cauchy Bank is wrestling with, the demo scenario built for it, the dataset that carries it, and why every element is there.

| | |
|---|---|
| Status | Proposed, built, validated locally |
| Date | 2026-10-14, the OKR act added 2026-10-19 (CAU-2153) |
| Author | Victor Kuznetsov (Cauchy), drafted with Claude Code |
| Tracks | OA-001, OA-003 in `memory-bank/ACTIVE-CONTEXT.md` (no Linear story yet) |
| Sources | The bank profile `src/bankgen/profiles/cauchy.py`; the OKRs in `src/apps/cauchy/okr.yaml`; Azure Databricks serverless pricing page |

## Summary

The pitch: a custom Databricks App that embeds an AI/BI dashboard and a Genie chat surface over the bank's own book, answering one question the board already asks. For Cauchy Bank the question is who becomes a primary-bank customer and what that earns, because Cauchy launched payment accounts in May 2025 and its margin halved in the same year. One generator produces one schema from the bank's profile, so the app is written once and the bank's currency, identifiers, payment rails, products and geography live in the values. Every story event in the data is proven by a validation query.

## What the bank is wrestling with

Cauchy Bank is fictional: a Dutch retail bank of about 1.2 million customers, a EUR 23 billion mortgage book, EUR 7.9 billion of savings, bank annuities, investment accounts and bancassurance, sold directly and through intermediaries. Its brief, written for the demo, names six things.

| Finding | What the brief says | Why it matters for the demo |
|---|---|---|
| Net interest margin fell from 1.52% to 1.21% and net result halved | Savings rates were cut slower than market rates fell | Repricing the savings book without losing deposits is the core financial problem; the demo must show deposit flow against the rate gap |
| Payment accounts launched May 2025 | Individual and joint accounts with a spending-insight tool; the milestone of the year | A transaction ledger now exists, and it is the newest product the bank wants to show; the demo gives a minority of customers one |
| Ambition to be the primary bank and cross-sell | Most customers hold one product via an intermediary | The headline question of the demo: who becomes primary, and what does it earn |
| Interest-only mortgages | An affordability scan was run for the interest-only borrowers | A visible, regulator-watched cohort to flag by age and maturity year |
| Energy labels and green upsell | About a quarter of the book has label A or better | A target list by label and headroom |
| Top risk: cyber and fraud, rising | Ranked first of the bank's key risks | Fraud on the new payment accounts is the incident in the story |

## The demo scenario

The demo opens on one question, answers it on three or four pages, and lets the prospect ask Genie the follow-ups.

| | Cauchy Bank |
|---|---|
| Headline question | Who among our customers becomes a primary-bank customer, and what does it earn us? |
| Page 1 | Customer 360: products held across mortgage, savings, annuity, payment account, insurance; the primary-bank candidate list |
| Page 2 | Savings flow against the rate gap: the November 2025 cut and the outflow it triggered |
| Page 3 | Interest-only maturity cohort by age band; energy-label upgrade targets |
| Page 4 | Fraud on the new payment accounts: the May to June 2026 phishing wave |
| Genie | "Which affluent customers moved savings out after the rate cut and still hold a mortgage?" |

## The OKR act

Every domain page now has an objective with three to five key results behind it, reached from the "Objectives" group in the sidebar, from the index at `/okr`, and from the "Objectives and key results" link in each page header. The act comes after the domain pages and before the findings inbox: the prospect has seen the figures, now sees what the bank set out to do with them.

| Domain | What the OKR page shows |
|---|---|
| Deposits and margin | Savings net flow against the -300,000 a month line, the 0.55-point rate gap, the cost of deposits (investment balances excluded) under 1.50%, the share of savings held by payment-account holders, the balance the rate-cut movers kept |
| Loans and credit | Mortgage and consumer arrears on twelve months, charge-offs in basis points, the balance with interest-only borrowers who cannot carry a 30-year annuity |
| Primary bank | Income-account users against the line to 1,650 and 2,450, openings per month against the promotion target, the candidate list shrinking, savings holders with the account, adopters' other products |
| Mortgages | The interest-only borrowers who cannot carry the interest alone at maturity and those above 50% payment-to-income, label A share, E-to-G loans, interest-only share of new lending as a guardrail |
| Fraud | Scam cases per 1,000 payment accounts on three months, loss per month, customer-reported share, recovery, bank-helpdesk share of loss |
| Customers | The count, leavers on twelve months, young attrition, two-plus products, young insured |

Each key result is one panel: now, baseline, both targets, a progress bar, the twelve-month series (and the line it should follow where the rule is a glide path), the status rule in words with its thresholds, and a collapsible "How this is measured" with the reading note, the formula in words, the query, its parameters and columns, the window, the evidence agent and the caveats. The status word (on track, behind, breached) is computed by the rule written in `src/apps/<bank>/okr.yaml` (`src/bookdesk/okr/compute.py`), never by the page; the caveats say where the synthetic book departs from the bank's brief (the deposit rates held while the policy rates moved in 2026, the September artefact month) instead of hiding it.

**The daily OKR email (CAU-2155).** Every morning the bank's domain leads receive one HTML report per domain: the objective, each key result with its status colour, the one-line "why" and the link to the page; nothing a reader has to compute, and no "How this is measured" prose, which stays in the app. The email reads the same configuration the page does, so a threshold changed in the YAML changes both.

**The interpretation agent (CAU-2161, CAU-2164).** Before it refreshes a dashboard, the agent reads each key result's hidden context (the formula, window, direction, thresholds, caveats and reading note from the configuration), runs the named queries, computes the position with the same rule the page uses, and writes the interpretation: the status, why it moved, what the caveat means for the reading, and the link. Its text passes the number guard, so it can explain a figure but never add one.

**How the scripted questions and the findings tie to the key results.** "Which affluent customers moved savings out after the rate cut and still hold a mortgage?" is deposits KR5 (the mover balance) read customer by customer; the `rate_gap_watch` and `deposit_outflow_watch` findings are the evidence links on KR1 and KR2. The fraud findings (`fraud_wave_watch`) are the evidence on fraud KR1 to KR3; `primary_bank_watch` on the primary-bank key results; `interest_only_affordability_watch` on the mortgage KR1 and KR2. A finding at severity "act" on a key result's agent is the first thing the interpretation agent names when that key result reads behind or breached.

> **Decision** Cauchy keeps a payment-account ledger, but only for the 21% of customers who adopted the product after May 2025, with history from the opening date. The product is the centre of the bank's primary-bank strategy, so leaving it out would miss the pitch. Easy to turn off: set the product's penetration to zero in the profile.

## The dataset

One schema, one profile, one isolated output: 10,000 customers, 24 months from October 2024 to September 2026, a fixed seed, generated in about ten seconds on a laptop.

<!-- tiles: Transactions = 1.44M | Tables = 13 | Checks = 44 of 44 -->

| Table | Rows | Carries |
|---|---|---|
| customers | 10,000 | segment, origin, region, partner, income, credit score, churn date |
| accounts | 14,054 | savings, payment, bank annuity, investment |
| transactions | 1.44M | the ledger: income, spending by category and merchant, transfers, interest, fraud lines |
| account_balances_monthly | 285,750 | derived from the ledger, so it always reconciles |
| loans | 5,796 | mortgages and consumer loans |
| loan_balances_monthly | 121,656 | amortised balance, rate resets, days past due, status |
| insurance_policies | 5,236 | the cross-sell table with premium and commission |
| fraud_cases | 86 | type, attempted and lost amount, how it was detected |
| partners | 120 intermediaries | origin: legacy, hired 2026 |
| regions, merchants, interest_rates, story_events | 12, 3,000, 120, 6 | geography, counterparties, rate paths, the events in words |

Distributions are never flat: segments are skewed, amounts are log-normal, spending peaks in December and on salary days, merchant volume follows a Zipf curve. Credits are calibrated to debits per segment so balances grow slowly instead of drifting.

### Story events in the dataset

| Event | When | What the data shows | Validation query result |
|---|---|---|---|
| CB-E1 Payment accounts launched | May 2025 onward | 2,043 customers open one; adopters hold 2.11 other products against 2.26 for the rest, and churn 5.6% against 10% | pass |
| CB-E2 Savings rate cut lags the market | Nov 2025 to Jan 2026 | The competitor gap opens to 0.55 points; net savings flow of EUR -10.2M a month against -0.7M before | pass |
| CB-E3 Interest-only cohort | whole window | 30.4% of mortgages interest-only; the 288 that mature after the borrower's pension age all mature by 2040 | pass |
| CB-E4 Phishing wave on payment accounts | May to Jun 2026 | 26.5 fraud cases a month against 2.5 base; 29 of the 43 scam cases on payment accounts hit accounts open six months or more | pass |
| CB-E5 Energy-label campaign | from Feb 2026 | 25.3% of the book at label A; D to G collateral with headroom is the target list | pass |
| CB-E6 ECB raises its deposit rate | Jun to Sep 2026 | The ECB deposit facility at 2.25% from Jun and 2.50% from Sep 2026, the published path; the bank's savings rate holds | pass |

## Why local first, and what it costs

The generator runs in ten seconds and writes under 300 MB, so generation on Databricks was never the cost. The cost of iterating on Databricks is a warm serverless SQL warehouse and a running app during weeks of tuning.

| Item | Rate | Consequence |
|---|---|---|
| Serverless SQL warehouse, 2X-Small | 4 DBU/h, about USD 2.80/h awake | Sixty hours of development is about USD 170; local DuckDB costs nothing |
| Databricks App, medium | 0.5 DBU/h, runs until stopped | About USD 200 to 250 a month if left running; stop it between demos |
| Generating the data as a serverless job | ten minutes at most | Under USD 5; not worth optimising |

So the data is generated locally, iterated in DuckDB, and uploaded once to a Unity Catalog volume, where one `CREATE TABLE AS SELECT` per table creates the Delta tables. There is no Spark port of the generator to drift from the local one.

> **Note** AppKit has no local data backend: `npm run dev` queries a warehouse, and Genie and the embedded dashboard need the workspace. Every demo-page query therefore exists first as a fixture: a `.json` aggregate the React page is built against in AppKit data mode, and the identical `.sql` that becomes `config/queries/<page>.sql` when the page flips to query mode on Databricks.

## Decisions taken without the user

| Decision | Reasoning | Reversible by |
|---|---|---|
| Cauchy keeps a small payment-account ledger | The bank launched the product in May 2025; leaving it out would miss its strategy | zero penetration on the product in `src/bankgen/profiles/cauchy.py` |
| One schema, bank vocabulary in the values | The app, dashboards and Genie instructions are written once; the bank gets its own schema and DuckDB file | nothing to undo; profile-specific tables could be added later |
| Local Python plus DuckDB, Parquet upload, no Spark job | Generation is seconds; a Spark twin would drift; Parquet plus CTAS is the cheapest reproducible transfer | writing a Spark job later if a pitch needs one |
| Loan payments are not in the transaction ledger | They live in `loan_balances_monthly`; putting them in the ledger doubles the reconciliation surface for no page that needs it | OA-005 in the active context |
| Monthly balances derived from the ledger | A balance that does not reconcile to its transactions is the first thing a banker checks | nothing to undo |
| Branch cut without a Linear story | The user asked for progress overnight; the story is recorded as an open action | OA-003 |

## Supplementary: schema reference

The full column list per table is in `src/bankgen/README.md`; this section lists what the profile sets.
<!-- fold -->

| Dimension | Cauchy Bank |
|---|---|
| Currency, identifiers | EUR; IBAN on the fictional bank code CAUB; BSN last four |
| Payment rails | SEPA transfer, direct debit, iDEAL, card POS, ATM, transfer, interest |
| Segments | young, mass, affluent, senior, business |
| Deposit products | savings, payment (from May 2025), bank annuity, investment |
| Loan products | mortgage (annuity, linear, interest-only; energy label; NHG), consumer loan |
| Rates | ECB deposit facility, Cauchy savings, annuity, competitor savings, 10-year mortgage |
| Partners | 120 intermediary firms |
| Fraud types | bank-helpdesk scam, phishing, iDEAL invoice scam, account takeover, card skimming, investment scam |
| Insurance | home, car, liability, term life, disability, pension accrual |
| Regions | 12 provinces |

## Sources

- Azure Databricks serverless DBU consumption by SKU, https://learn.microsoft.com/en-us/azure/databricks/resources/pricing
- Repository: `src/bankgen/profiles/cauchy.py`, `src/bankgen/validate.py`, `memory-bank/SYSTEM-PATTERNS.md`
