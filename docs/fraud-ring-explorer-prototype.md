# Prototype: Cauchy fraud ring explorer on OntoBricks

Status: design settled, 2026-11-05. Board: CAU-2330 and its sub-issues, milestone Ontology (P-CAU-76).

## Summary

Build a client-facing demo in which OntoBricks uncovers a fraud ring hidden in Cauchy Bank's synthetic
book. One gang of money-mule accounts runs behind the May–June 2026 phishing wave. Looked at as rows,
the cases are unrelated complaints. In the knowledge graph they connect through the mule accounts the
stolen money went to. The demo walks from one victim to the whole ring in a few clicks or one
question, which a plain AI/BI dashboard over the same tables cannot do.

The data is the Book Desk's synthetic Cauchy book (`src/bankgen`). The book has the
victim side of every fraud but nothing on the receiving side, so the prototype adds a small, seeded
overlay of fake mule accounts. Everything stays synthetic.

## Why an overlay is needed

In bankgen every fraudulent transaction is written with `merchant_id` empty and `counterparty`
`'unknown'` (`src/bankgen/tables/transactions.py:248-250`), and the book holds no
beneficiary accounts, devices or IPs. Two victims can therefore never be connected through the
criminal side. The overlay supplies that side: where each fraudulent payment went.

## What a fraud ring is

A fraud ring is one criminal group behind many scams. It collects the stolen money in a handful of
bank accounts held in other people's names, called mule accounts. Each victim reports their own case
and sees only their own loss. What ties the cases together is where the money went: different victims
paid the same mule accounts. A mule account that only one victim ever paid is a lone mule, not a ring.

**Example** (illustrative ids; the real ones come out of the overlay). In May 2026 three Cauchy customers
in Utrecht, Groningen and Breda each get a call from someone posing as the bank's helpdesk, and each
transfers money "to a safe account". The bank sees three unrelated cases, served by three different
intermediaries. In the graph, customers 1 and 2 both paid mule account `MA-0012`, and customer 3 paid
`MA-0015`, which also received money from customer 2. `MA-0012` and `MA-0015` both belong to
`RING-01`. That ring connects the three cases into one operation.

```mermaid
flowchart LR
  subgraph bank["What the bank sees: three unrelated cases"]
    C1["Customer 1<br/>Utrecht · intermediary A<br/>case 1"]
    C2["Customer 2<br/>Groningen · intermediary B<br/>case 2"]
    C3["Customer 3<br/>Breda · intermediary C<br/>case 3"]
  end
  subgraph ring["What the graph shows: one ring, RING-01"]
    M12["Mule account<br/>MA-0012"]
    M15["Mule account<br/>MA-0015"]
  end
  C1 -- paid --> M12
  C2 -- paid --> M12
  C2 -- paid --> M15
  C3 -- paid --> M15
```

## Audience and outcome

- **Audience:** a prospect, in a Cauchy-led demo, like the Book Desk walk-through
  (`docs/demo-scenario.md`).
- **Outcome:** the viewer sees that a semantic layer finds a pattern that row-based BI misses, and
  that the answer is explainable (every hop is a named relationship in the ontology).

## Data

### Source: the Book Desk Cauchy book (read only)

Read in place from `book_desk_cauchy.cauchy`. No copy is made.

| Table | Used for | Key columns |
|---|---|---|
| `fraud_cases` | the cases | `case_id`, `customer_id`, `account_id`, `first_txn_id`, `month`, `fraud_type`, `channel`, `amount`, `loss_amount`, `detected_by`, `status` |
| `transactions` | the fraudulent payments | `txn_id`, `account_id`, `customer_id`, `ts`, `amount`, `rail`, `is_fraud`, `fraud_case_id` |
| `accounts` | victim accounts | `account_id`, `customer_id`, `product`, `opened_date` |
| `customers` | victims | `customer_id`, `segment`, `region_id`, `partner_id`, `age` |
| `partners` | the intermediary who serves the victim | `partner_id`, `partner_name`, `partner_kind`, `region_id`, `origin` |
| `regions` | geography | `region_id`, `region_name`, `subdivision` |

Facts already in the book that the demo leans on (from `docs/demo-scenario.md`, CB-E4): fraud runs at
24.5 cases a month in May–June 2026 against 4.1 base. 30 of the 40 scam cases hit payment accounts open
six months or more. The wave also plants two extra cases per base case on the same accounts.

### Overlay: fake mule accounts (new, synthetic)

Three tables in `book_desk_cauchy.fraud_overlay`, a schema declared in the bundle
(`resources/fraud_overlay.yml`). A seeded script, `src/demos/ontobricks-fraud/build_overlay.py`,
generates them, so every run gives the same rows.

**`mule_accounts`**: one row per receiving account.

| Column | Meaning |
|---|---|
| `mule_account_id` | `MA-` and four digits; the key |
| `iban` | synthetic IBAN (NL format, fake) |
| `holder_name` | synthetic holder name |
| `bank_name` | the receiving bank (synthetic or generic, e.g. "external bank") |
| `opened_date` | when the mule account was opened |
| `ring_id` | the ring it belongs to (`RING-01`); empty for a lone mule |

**`fraud_payment_beneficiaries`**: one row per fraudulent transaction.

| Column | Meaning |
|---|---|
| `txn_id` | `transactions.txn_id` (only rows with `is_fraud = true`) |
| `case_id` | `fraud_cases.case_id`, for convenience |
| `mule_account_id` | `mule_accounts.mule_account_id`, where the money went |

**`unreported_ring_payments`**: one row per payment into the ring that no one has reported. These
payments are new: they are not in the book's `transactions`, so the Book Desk does not show them.

| Column | Meaning |
|---|---|
| `payment_id` | `UP-` and three digits; the key |
| `customer_id` | `customers.customer_id`, a customer with no fraud case |
| `account_id` | `accounts.account_id`, that customer's payment account |
| `ts` | when the payment was made, in the last weeks of the wave (June 2026) |
| `amount` | the amount paid, in EUR |
| `rail` | `sepa_transfer`, as the wave's own fraudulent payments |
| `mule_account_id` | `mule_accounts.mule_account_id`, one of the four ring accounts |

**How the ring is planted (decided 2026-11-05):**

- **The ring:** 4 mule accounts share one `ring_id`, `RING-01`. About 80% of the CB-E4 wave cases
  (May–June 2026, phishing and bank-helpdesk scams) pay into these accounts, about 10 victims per
  account. A few victims (5–8) pay two of the accounts, so the four show up as one connected cluster.
  No case outside the wave pays the ring: the ring is the wave.
- **Noise:** every other fraud case across the two years, including the wave's remaining 20%, pays a
  lone mule of its own. Base-rate fraud
  then looks like what it is, scattered and unconnected, and the ring stands out against it.
- **Not yet reported:** 5–8 customers with no fraud case each make one or two payments into the ring's
  accounts in the last weeks of the wave. They are the victims the bank does not know about yet.
- **Deterministic:** a fixed seed, and the script reads the case ids from `book_desk_cauchy.cauchy`, so the
  overlay always matches the book.

## Ontology (core)

Written as a Turtle file kept in the repo (`src/demos/ontobricks-fraud/fraud-ring.ttl`) and imported into the
OntoBricks domain `NNFraudRing` (OntoBricks takes CamelCase names only).

```mermaid
flowchart LR
  Customer -- holds --> Account
  Customer -- servedBy --> Partner
  Customer -- livesIn --> Region
  FraudCase -- affects --> Account
  FraudulentPayment -- partOf --> FraudCase
  Payment -- debitedFrom --> Account
  Payment -- paidTo --> MuleAccount
  MuleAccount -- memberOf --> FraudRing
  FraudulentPayment -. is a .-> Payment
  UnreportedPayment -. is a .-> Payment
```

Ten classes. `Payment` is the parent of the two kinds of payment and carries `debitedFrom` and
`paidTo`, which both inherit: OntoBricks keeps one "from" class per relationship, and an inherited
relationship is mapped once, on the parent.

| Class | Maps to | Notes |
|---|---|---|
| `Customer` | `customers` | victim; `firstName`, `lastName`, `age`, `segment`, `city` |
| `Account` | `accounts` | `product` tells a payment account from the others; `openedDate` |
| `FraudCase` | `fraud_cases` | `fraudType`, `channel`, `month`, `lossAmount`, `detectedBy`, `status` |
| `Payment` | the two payment classes below | parent class; `amount`, `paidAt`, `rail` |
| `FraudulentPayment` | `transactions` where `is_fraud` | a `Payment` |
| `UnreportedPayment` | `unreported_ring_payments` (overlay) | a `Payment` |
| `MuleAccount` | `mule_accounts` (overlay) | `iban`, `holderName`, `bankName`, `muleOpenedDate` |
| `FraudRing` | distinct `mule_accounts.ring_id` (overlay) | |
| `Partner` | `partners` | `partnerName`, `partnerKind` |
| `Region` | `regions` | `regionName`, `subdivision` |

| Relationship | From → To | Mapping |
|---|---|---|
| `holds` | Customer → Account | `accounts.customer_id` |
| `affects` | FraudCase → Account | `fraud_cases.account_id` |
| `partOf` | FraudulentPayment → FraudCase | `transactions.fraud_case_id` |
| `debitedFrom` | Payment → Account | `transactions.account_id` and `unreported_ring_payments.account_id`, in one query |
| `paidTo` | Payment → MuleAccount | `fraud_payment_beneficiaries.mule_account_id` and `unreported_ring_payments.mule_account_id`, in one query |
| `memberOf` | MuleAccount → FraudRing | `mule_accounts.ring_id` |
| `servedBy` | Customer → Partner | `customers.partner_id` |
| `livesIn` | Customer → Region | `customers.region_id` |

Candidate inferred facts (OntoBricks SWRL / reasoning, to be confirmed against what the engine supports):

- `linkedTo`: two fraud cases whose payments went to the same mule account.
- `SuspectedMule`: a mule account that received money from three or more cases.

## Demo walk-through (draft)

1. **The symptom.** Show the fraud spike in May–June 2026 (the Book Desk already tells this story).
2. **One victim.** Open a single phishing case in the OntoBricks graph: the customer, their payment
   account, the stolen payments.
3. **Follow the money.** Expand `paidTo`: the payments landed in a mule account.
4. **The ring appears.** Expand the mule account's other incoming payments: more victims, other mule
   accounts in the same ring, one connected cluster.
5. **Size it.** The ring's total cases, victims and loss, against the base-rate fraud that stays
   scattered.
6. **Act on it.** The 4 mule accounts to block, and the 5–8 customers who paid them but have not
   reported fraud yet: the bank can call them before they notice.
7. **Ask in plain language (later, not in the first demo).** An agent through the OntoBricks MCP
   server answers "Which cases are connected to case F-…?" and shows the path it followed.

Exact figures for steps 4–6 come out of the overlay once it is generated. None are fixed here.

**What the presenter says about the added data** (decision 6):

- **At step 1:** "Everything here is synthetic. The customers, accounts and fraud cases are the same
  Cauchy book you saw in the Book Desk. At a real bank, every outgoing transfer records the account it
  went to. Our synthetic book left that out, so we added it: the mule accounts and where each stolen
  payment went."
- **At step 6:** "These customers' payments were added for the demo too, so you won't find them in the
  Book Desk. At a real bank they'd be ordinary transfers, sitting in the payment system unnoticed."

## Build steps

1. **Grants.** Ask the Book Desk owners (`grp-aibi-demo-app-acc`) for `USE CATALOG`, `USE SCHEMA` and
   `SELECT` on `book_desk_cauchy.cauchy`, for you and for the `ontobricks-playground` app's service principal.
2. **Overlay schema.** Declare `book_desk_cauchy.fraud_overlay` in `resources/fraud_overlay.yml`, with
   `USE SCHEMA`, `CREATE TABLE`, `SELECT` and `MODIFY` for you and `USE SCHEMA` and `SELECT` for the
   app's service principal. The bundle's owners deploy it.
3. **Overlay script.** `build_overlay.py`, a seeded script that reads `fraud_cases` and the fraudulent `transactions` from
   `book_desk_cauchy.cauchy` and writes `mule_accounts`, `fraud_payment_beneficiaries` and
   `unreported_ring_payments`.
4. **Ontology.** Write `fraud-ring.ttl` and import it into a new OntoBricks domain, `NNFraudRing`.
5. **Mapping.** Map each class and relationship to its table (R2RML) in OntoBricks.
6. **Build.** Build the knowledge graph and check the ring's counts against the overlay script's own
   output.
7. **Rehearse.** Write the walk-through, `src/demos/ontobricks-fraud/WALKTHROUGH.md`, as a script
   with the exact case ids and figures.

## Decisions

All six were settled on 2026-11-04 and 2026-11-05.

1. **Overlay location.** Decided: `book_desk_cauchy.fraud_overlay`, declared in the bundle.
2. **Overlay script home.** Decided: this repo, under `src/demos/ontobricks-fraud/`, with the ontology
   kept there as a Turtle file.
3. **Ring size and shape.** Decided: 4 mule accounts, about 80% of the wave's cases, no case outside
   the wave (see "How the ring is planted").
4. **"Not yet reported" victims.** Decided: yes. 5–8 customers, one or two new payments each, in
   `unreported_ring_payments`. These payments are not in the book, so the Book Desk does not show
   them; the framing (decision 6) says so.
5. **Agent step.** Decided: not in the first demo, which ends at step 6. Step 7 is a follow-up, added
   once steps 1–6 are rehearsed: it needs an agent client connected to the MCP server, and it brings a
   live model's answer into a client demo.
6. **Framing to the prospect.** Decided: the presenter says it openly, at step 1 and at step 6, in the
   words under "Demo walk-through". The point it makes: every real bank holds the receiving side of
   its customers' transfers; the synthetic book left it out, so the demo adds it.

## Out of scope

- Changes to bankgen or to the Book Desk app.
- Real fraud-detection logic or scoring. The ring is planted, and the demo shows how it is found.
