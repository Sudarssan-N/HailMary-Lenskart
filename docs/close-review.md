# What can Finance close today?

For each legal buyer, trace what was approved, ordered, received and billed. For each sale, trace what was owed, collected, settled and credited. Show the evidence behind any difference, the owner of the next action and the remaining uncertainty. A finance lead can then acknowledge the exception list without authorizing a payment.

## Hosted walkthrough

1. Sign in as **reviewer**. Open **Import ZIP** and choose the entire supplied archive. The app recognizes the current ZIP by its SHA-256 digest. After an interruption, reselect the same file and use **Resume ZIP** within an hour. Both dates must pass validation before the shared view switches.
2. Search for `5000161353` on **Day one · 1 Jan**. Look for the missing bank evidence. Switch to **Snapshot · 31 Jan** and check the 15 January credit. On Day one, follow **187 draft accruals** to a batch and its underlying orders. The net amount across the drafts is ₹45,52,174.85. Use **Download all drafts** for a JSON file containing the archive digest, cutoff, account pair, evidence and amounts in paise. Each batch contributes once. The affected orders stay pending.
3. Open **Procurement → Finance → Guard drills**. Try the future receipt, future acknowledgement and payment retry on `DOC00000`. These drills use a disposable ledger. Check **Intercompany → Checks & settlement** for the independent transaction register and the separate trial balance coverage.
4. Confirm or escalate each exception. Use **controller** in a separate private window to inspect the review and sign a completed list. The app binds each list to its evidence date and source. Signing locks the list. Leave it unsigned for repeat demonstrations.

| Sales evidence through | Orders | Closed | Pending | Exceptions | Oct–Dec closed out of 97,160 |
|---|---:|---:|---:|---:|---:|
| 1 January 2027 | 193,584 | 182,036 | 11,087 | 461 | 87,307 |
| 31 January 2027 | 193,584 | 187,061 | 6,050 | 473 | 92,332 |

Of the 2,138 October–December orders that closed with later bank evidence, 2,065 were pending on 1 January. The other 73 had payment evidence by that date and refunds initiated on 2–8 January. The earlier view uses recorded event dates and available export dates. Most feeds lack file arrival timestamps, so it cannot prove exactly when Finance first saw each record.

The hosted procurement benchmark uses 2,021 synthetic bills across 35 companies. The sales pack covers LKIN. Neither source contains full group trial balances. The controller acknowledges exceptions only. Payments, adjustments and bank postings remain simulated.

## One conversation across the local six-bill example

The overview shows both sources. In **Ask Day Zero**, try **Show bills for Singapore**, **Why was BILL-401 held?**, **Why is order 5000000210 an exception?**, **What hit the bank?**, then **Back to procurement**. The last step returns to the Singapore bill. The order pack only covers LKIN. The app keeps the selected buyer while showing LKIN orders, and declines to attribute those orders to Singapore or China. **Close summary** shows each scope on its own line.

## Start with the organisers’ order data

Run `./run.sh --serve` with the supplied ZIP in the project root. Open [Overview](http://127.0.0.1:8794/#leadership) and select **Inspect labels**. The archive describes itself as synthetic. It contains one legal owner, LKIN, and 53 selling stores. A store is a reporting dimension. It does not establish a separate company ledger.

For this snapshot, the 193,584 orders break down into 187,061 closed, 6,050 pending and 473 exceptions. The close rate describes how many passed configured reconciliation checks. It does not measure classification accuracy.

**What was checked.** The [fixed labels](../evals/order_sample.py) cover two reported exceptions per category, the first and twenty-first by order ID, plus two closed orders and one pending order. I checked the original source rows for each selected discrepancy using the record references in the snapshot. The checks cover these comparisons.

| Source pair | Check |
|---|---|
| ERP and gateway | ₹1,999 versus ₹1,974 at Easebuzz and ₹149 versus ₹124 at Plural. A matched bank deposit can still contain a wrong capture. |
| Courier delivery and remittance | Two Velocity payments differ by ₹10 in opposite directions. The supplied tolerance is ₹1. |
| Remittance files on different dates | Two airway bills each have two payments. Investigate before booking any recovery. |
| ERP return and OMS refund | Two matching return items have a gateway refund status of FAILED. |
| ERP and barcode costs | Two matching barcodes differ by ₹100 each. |
| Bulk sales and franchise wallet | The two debits are 90% of gross. Both differences warrant a contract check. A valid discount could explain them. |
| Gateway reports and MT940 | A 28-row batch nets to ₹54,699.14. Two terminal credits sum to ₹592.70. Both match their statement lines. |
| Insurer report and MT940 | July MediBuddy packages sum to ₹7,84,415.08 against ₹7,84,315.08 at the bank. Keep the ₹100 gap on one 347-order batch. |

Run the scorer against the published folder matching the supplied ZIP.

```sh
uv run --frozen --extra orders python -m evals.order_sample output/lenskart-7e61092c81da
```

The current snapshot agrees on **15 of 15** status and finding-code sets. An absent order, changed status or extra finding fails the case. A different archive is unscored. Review labels were assigned after looking at the exception categories. This is a small, deliberately selected regression sample. It cannot establish population precision, recall, fraud, actual loss or hidden-set performance. The organiser supplied no adjudications. Reviewer feedback is kept separate from the fixed labels.

## Follow the ₹10 budget variance

In the same tab, select **Procurement** or open [BILL-401](http://127.0.0.1:8794/#review?company=SG&invoice=SG-OVER). The [six-bill example](../examples/procurement/dataset.json) gives two simulated buyers a shared supplier. All amounts are in INR. The names illustrate company selection only. The example does not model foreign currency, import duty or jurisdiction-specific tax.

1. **PR-101** sets a gross budget of ₹10,00,000. Its available amount is approval less opening spend and previous simulated payments at gross.
2. **PO-201** identifies the buyer, vendor, ordered item, quantity, tax and unit price. **GRN-301** identifies the one accepted lot for that PO.
3. **BILL-401** matches the order and receipt for ₹10,00,010. The PR has ₹10 less than the bill requires. The guard holds the whole bill. No budget, receipt or PO allocation is consumed.
4. In **Finance review**, record a correction or credit-note request, or a PR amendment request for Purchasing. Preserve both the bill and the variance. Moving ₹10 to another invoice would conceal the overrun. If a charge genuinely belongs elsewhere, obtain a source correction and review both bills against their own approvals.
5. A reviewer records the proposed follow-up locally. The app sends no requests and posts no credit notes. A corrected source export needs a fresh run. A signed list remains frozen.

### Input contract

- Each optional `requisitions` record has `pr_id`, `entity_id`, positive `approved_paise` and optional `prior_spent_paise`. Include all pre-batch consumption once in this opening balance. Point each covered order’s `pr_id` at the approved record for the same buyer. A mixed or ambiguous PR split needs review. An absent PR is shown as missing coverage. Legacy orders without a PR retain their existing checks.
- A bill can name one `receipt_id`. It must match the PO, accepted quantity and unit conversions. A pending receipt or unresolved opening allocation needs review. A paid receipt cannot be used again. Once a PO has explicit receipt claims, omission cannot bypass the check. An invoice crossing several POs or GRNs without explicit binding uses the existing allocation solver and shows pooled PO evidence. A PO link alone cannot prove which GRN a supplier intended.
- The optional batch `approval_limit_paise` is a separate escalation threshold. Reaching it calls for controller review even when the PR has enough budget.
- Company names and alternate names come from `entity_names` and `entity_aliases`, keyed by entity ID. Keep invoice, PO, GRN and PR IDs unique across imports. The buying company scopes bill retrieval. The browser contains the entire local batch, so this selection is a navigation feature, never an access-control boundary.

## Review actions

| Finding | Reviewer action | What remains open |
|---|---|---|
| Unverified bank details or vendor overlap | Record a Treasury investigation. Verify the beneficiary with an independently registered contact. | The original hold remains. A signal alone does not establish fraud. |
| Missing or mismatched GRN | Ask Receiving to confirm the receipt, quantity and prior invoices. | No quantity is reserved until the checks pass. |
| Over-budget or price variance | Record a correction request or a documented PR amendment where applicable. | Matching must run again on corrected inputs. |
| Suspected false alarm | Select **Mark false positive**, choose the specific finding, enter the reviewer and supporting explanation, then save. | Feedback can be retracted with a reason. Neither operation clears a hold, retrains the model or counts as a new disposition. |
| Repeated findings | Use **Confirm by reason**, inspect the IDs, companies or stores, total and disposition, enter the reviewer, then confirm. | Already reviewed items, active disputes, mixed reason codes and sales evidence gaps stay out. Stale groups fail as a unit. |

A sign-off needs an explicit confirmation or escalation per exception. Group confirmation writes a local record for each member in one transaction. The sales workspace supports groups across the full queue or filtered by store, reason and unreviewed state. Clear other filters to use group confirmation. The local example uses a self-reported name. The hosted service uses the signed-in role. Acknowledgement never changes the source ledger, contacts a vendor or releases money.

## What the model can do

Try **Show bills for Singapore**, **Which of those are on hold?**, **Same for China**, **Company summary**, **Switch to Singapore**, **Show budget for BILL-401**, then **All companies**. The example returns three Singapore bills, two Singapore holds and one China hold. A foreign bill ID alone cannot change the selected buyer. Ambiguous names require a company ID. The tool line shows the route, operation, focus and scope.

The optional model chooses a read-only operation, prioritizes existing findings or proposes source-grounded header fields. The browser resolves company aliases, intersects references and computes totals from the selected records. The model receives the typed question only for chat. Local code controls amounts, bank destinations, quantities, spending limits and simulated release. The AI cannot clear a hold or sign a list.

**Unseen PDF rehearsal.** Upload a new bill with an unfamiliar number and a known PO. Point out the extracted fields and their page references, PO evidence and the intake result. Conflicts or suspicious instructions can produce HOLD. Other uploads need review under ASK. Even a perfect header match cannot establish all lines, tax, receipt acceptance or supplier authority. Uploads never create a payable. A structured invoice export is required for a guard decision.

**Reworded instructions.** The detector recognizes specific phrases. BILL-406 uses a different phrase and gets NOTE_REVIEW. The safety property comes from requiring review for every nonblank untrusted invoice note, plus manual review of unrecognized document text. Phrase detection alone cannot establish that a document is safe.

## Should we add accounts receivable?

**Yes, after the current close workflow.** The order data already covers sale-to-bank matching. The next useful question is who owes each unresolved balance, how old it is and what evidence will settle it. Start with a collections view for gateway, courier and insurer settlements. Attribute a shortfall only once at the level supported by evidence.

For a full open-item ledger, first obtain opening balances, contractual due dates, customer or partner IDs, partial receipt applications, credits, reversals and dispute outcomes. Validate against controller-approved opening and closing balances. Until those exist, pending orders and failed refunds cannot be reported as collectible debt. No new receivables module is included.
