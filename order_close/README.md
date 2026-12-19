# Daily order close

This local pipeline follows the synthetic July–December 2026 pack from ERP sale through payment, returns, settlement and bank evidence. It processes the ZIP directly using Python 3.11 and DuckDB. It does not call AWS or GCP, launch a server, or install into the main project's environment.

For the integrated app, run `./run.sh --serve` in the repository root and open [Day Zero](http://127.0.0.1:8794/). Choose **Import ZIP** for the complete sales pack. The app builds or reuses digest-specific views alongside the procurement ledger.

## Inspect the pipeline offline

Run from the repo root with uv installed. The default input is the single matching ZIP in the root. The default destination is `output/order-close`. For another run choose a fresh output directory. A failed run leaves previous results intact.

```sh
./order_close/run.sh
./order_close/run.sh --order 5000000210
./order_close/run.sh --output output/order-close-replay
uv run --no-project --python 3.11 --with duckdb==2.0.1 python -B order_close/verify.py
```

The verification script checks the supplied snapshot. It takes an optional directory argument for a replay. The pipeline checks coverage and conservation before publishing. Each output summary includes the ZIP SHA-256 and checks passed. The raw working database is temporary.

## Evidence dates

The top-level results use the 31 January 2027 snapshot. The `2027-01-01/` directory contains a second DuckDB database, daily totals, summary and draft accruals. The [cutoff rules](cutoff.sql) filter source records before rebuilding all reconciliation stages. Gateway settlement dates are checked after normalization. Dates use Asia/Kolkata for the historical view. The pack lacks universal arrival timestamps.

[Draft accruals](accruals.sql) require an entire settlement batch whose only gap is bank evidence. Source legs must add to the expected net. Positive and negative amounts use opposite clearing entries. Drafts have no effect on bank totals or order status. Incomplete and short-paid batches stay open for investigation.

## Orders to inspect

| Order | Result | Evidence |
| --- | --- | --- |
| 5000000345 | Closed | The ₹6,998 order splits into ₹4,198.80 through POS and ₹2,799.20 in store cash. Both batches match separate bank entries. |
| 5000000210 | Exception | OMS shows ₹1,999. Easebuzz shows ₹1,974. The bank received the exact reported batch total, so the ₹25 gap occurs before the bank. |
| 5000011987 | Exception | The same courier bill appears in two remittances of ₹499 each. Both bank batches match. |
| 5000001758 | Exception | The capture settled. The refund failed. |
| 5000000009 | Pending | The July MediBuddy credit is ₹100 short across 347 orders. Allocation remains open. |

## Read-only UI integration

All paths below are relative to `output/order-close/`. All monetary fields use integer **paise** unless explicitly indicated. Use the full ID as a string, format amounts by dividing by 100, and preserve nulls.

| File | Grain and use |
| --- | --- |
| `summary.json` | Snapshot, totals, channel and evidence breakdowns, overlapping reason counts, bank results and missing days |
| `daily.json`, `daily.csv` | One row per ERP sale date, including later evidence through 31 January 2027 |
| `orders.csv` | One row per order. Filter by business_date, channel, status, evidence_type and order_id |
| `exceptions.csv`, `pending.csv` | Subsets of orders. Split errors and gaps on the vertical bar |
| `legs.csv` | One row per payment, refund, courier, cash or insurer leg. Look up by oid. Batch keys are opaque and may include a vertical bar |
| `settlements.csv` | One row per batch. Sum bank_net and difference only here, once per batch |
| `costs_monthly.csv` | Independent month, product and facility comparison of barcode and summary costs |
| `accruals.csv` | One unposted draft per eligible settlement batch with debit, credit, amount and source evidence |
| `manifest.csv` | Source paths, record counts and ZIP CRCs |
| `close.duckdb` | Read-only lookup database. Includes source lines, gateway rules applied, refunds, wallet checks, insurance terms, statements and movements |

Use the summary and daily JSON directly for the overview. For detailed views, query DuckDB on the backend with bound parameters. Do not serve the entire database to the browser. The CLI lookup returns the order and its evidence as JSON. In CSV evidence pointers, `#2` denotes physical line 2 including the header. In MT940, `#2` denotes the second :61: entry.

```sql
SELECT o.order_id, o.status, l.leg, l.expected_amount, l.observed_amount,
       l.evidence, s.batch, s.result, s.bank_sources
FROM orders o
LEFT JOIN legs l ON l.oid = o.order_id
LEFT JOIN settlements s USING (batch)
WHERE o.order_id = ?;
```

## Scope and assumptions

- **Time.** Each order belongs to its ERP sale partition. Payment timestamps use Asia/Kolkata. The results include subsequent returns and evidence available in the January snapshot. Daily totals describe sale cohorts. They do not reconstruct what was known on each historic day.
- **Amounts.** Due equals sale gross plus OMS shipping less store credit. Reversals are shown separately. ERP repeats are collapsed by order line and event, with a check for conflicting values. A split payment can have more than one leg. Fees use the active rate on payment date and a one-paisa rounding tolerance. Blank refund fees in the gateway layouts are treated as zero when checking signed net.
- **Decision.** An explicit discrepancy takes precedence over pending evidence. A closed order has no flagged error or gap under these checks. A late payment can eventually close. Missing evidence stays pending, even with a manual cash note. Reported net and matched batch net can be partial for an open order. Order values in each queue measure the value of affected orders, not the loss.
- **Bank.** Match by reference, terminal and settlement date, or cash facility and collection date from narration. For Blue Dart and Delhivery the inferred key is partner and next working day. Match insurers by vendor and prior month. Sweeps stay outside receipts. Zero-net batches may clear without a bank posting. A shared shortfall blocks the affected orders until allocation. Never multiply a shortfall by the order count.
- **Other evidence.** Wallet debits settle franchise cash and franchise bulk orders. COCO and HEC bulk orders with no external payment are classified as internal. Fully reversed COD returns to origin and zero-value orders need no receipt. These are separate evidence types. The inferred JIT check uses 118% of non-free item cost. Missing cost evidence is not imputed.
- **Estimates.** Franchise margin rates and insurance terms produce separate estimates. The bank comparison uses gross insurance packages and allows two paise of order-level tax rounding. Monthly cost roll-up differences are reported separately because they cannot reliably be assigned to individual orders. January has return detail without a corresponding monthly roll-up.
- **Limits.** This is a rule-based close for the supplied pack. There are no labeled answers in the archive. Review inferred commercial rules before treating the classifications as audited results.
