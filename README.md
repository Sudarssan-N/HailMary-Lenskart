# Day Zero · HailMary

Follow an order from sale to bank credit, or a vendor bill from approved purchase request through PO and GRN to a simulated payment decision. Finance can inspect the evidence, record follow-ups and sign the exception list. Start with the [problem statement, source checks and reviewer walkthrough](docs/close-review.md). The default runs locally.

## One workspace

On the hosted site, sign in as **reviewer**. Select **Import ZIP** and choose the complete July–December 2026 Lenskart ZIP, up to 256 MiB. The workspace switches after the server validates both dates. An unchanged archive opens the verified close directly. Use **Day one · 1 Jan** to inspect earlier evidence and draft accruals, then **Snapshot · 31 Jan** to see subsequent settlements. The [walkthrough](docs/close-review.md) distinguishes the 35-company simulation from LKIN sales. [Hosting notes](deploy/README.md) cover the proxy and state directory.

For local development with Python 3.11+ and uv, use the same app on [port 8794](http://127.0.0.1:8794/).

```sh
./run.sh --serve
```

The local launch resumes the last verified import or reads a single matching ZIP in the project root. It opens the six-bill example in `output/procurement-demo`, creating it from [the inputs](examples/procurement/dataset.json) on first launch. Without a sales pack, start in Procurement and select **Import ZIP**. Local development trusts the loopback user. Use only synthetic data.

### Walk through the local example in Ask Day Zero

1. Ask **Close summary** to see the order exceptions and supplier bills that need attention.
2. Ask **Show bills for Singapore**, then **Why was BILL-401 held?**. Inspect PR-101, PO-201 and GRN-301 in the trace.
3. Ask **Why is 5000000210 an exception?**, then **What hit the bank?**. The capture is ₹25 short and the 29-order settlement matches.
4. Ask **Back to procurement**. The selected buyer and bill return. Ask **Which of those are on hold?** then **Same for China** to switch buyer while keeping the question.

The order pack covers LKIN. Procurement uses simulated Singapore and China buyers. Switching workflows preserves the buyer without assigning LKIN sales to it. Navigation references persist across refreshes in this tab. Chat history stays in page memory. Each Finance list uses its own source identifier and sign-off. No amounts are consolidated across the two datasets.

### Order close

- [Overview](http://127.0.0.1:8794/#leadership) shows July–December 2026 sales, close rates, outstanding evidence, bank reconciliation and reviewer progress. The ZIP describes itself as synthetic. All names and codes come from its own feeds. The snapshot includes later evidence through 31 January 2027.
- [Store matrix](http://127.0.0.1:8794/#stores) uses the selling store from the ERP order facility and the franchise master, including for web orders. LKIN is the only legal owner. The 53 stores have no reciprocal intercompany ledger in the archive.
- Look up [order 5000000210](http://127.0.0.1:8794/#orders?search=5000000210) or invoice `IHKC918260700000210`. Select the row to follow Hackathon COCO Guwahati 18’s ₹1,999 sale to Easebuzz’s ₹1,974 capture. The discrepancy is ₹25. The shared 29-order batch matches the bank. Select the batch to inspect all its orders.
- [Sales invoices](http://127.0.0.1:8794/#orders) shows weekly order counts for the current filters. Select a status card to narrow the queue. Select a map node to inspect it, or switch from invoice links to the store or batch network. Drag nodes, zoom, or expand the map. Open **Decision trace** to inspect the payment branches and select a step for an explanation. **Evidence** opens the underlying records.
- **Ask Day Zero** works locally with order numbers, invoice references and store codes. Try “Why is 5000000210 an exception?” followed by “What hit the bank?” or “Show pending orders for HKC918”. For optional model routing, launch with an explicit ZIP and `--aws` using a configured AWS profile. Only a typed question submitted with **Send this question to Nova Micro** checked goes to Bedrock. Explanations are assembled locally. Overview shows session usage and estimated spend separately from historical ZIP data.
- [Finance](http://127.0.0.1:8794/#finance) records confirmations and escalations for the 473 order exceptions separately in `order-reviews.sqlite`. Signing locks the full exception list. The source contains no historical reviewer approvals. Pending evidence remains pending. Affected order values are not losses.

**Inspect labels** on Leadership compares 12 selected exceptions and three controls against the [reviewed source examples](evals/order_sample.py). Run `uv run --frozen --extra orders python -m evals.order_sample output/lenskart-7e61092c81da` to check the original pack. This measures agreement on specific cases. There is no organiser-labelled test set here.

## Try the ₹10 overrun and company switching

Select **Procurement** or open [BILL-401](http://127.0.0.1:8794/#review?company=SG&invoice=SG-OVER) and select the PR, PO and GRN on its map. **Finance review** shows why a matched bill still exceeds its ₹10 lakh budget. Record the appropriate follow-up, dispute a specific finding with a reason, or confirm the hold. **Confirm by reason** on the full Finance list previews groups of eligible exceptions across pages. It leaves mixed findings and disputed rows for individual review.

Ask **Show bills for Singapore**, **Which of those are on hold?**, **Same for China**, **Company summary**, then **All companies**. The [example dataset](examples/procurement/dataset.json) shows the optional PR budget, GRN, display names and company aliases. The names are illustrative and the accounting simulation uses INR only.

## Input and evaluation options

These flags change inputs for the same app. Stop the current run before restarting. Use `--lenskart path/to/pack.zip` to choose a ZIP, or `--orders path/to/snapshot` for a published [order snapshot](order_close/README.md) with store metadata. Use `--input directory` for a structured procurement dataset or `--seed 42` for the larger synthetic benchmark. A fresh run accepts an empty `--output directory`. With `--resume directory`, the server verifies the procurement ledger and reopens its local review history.

Scan OCR uses the local Tesseract executable with English language data. If unavailable, the guard routes the unreadable document to review. Default runs make no provider calls.

### See AI usage on the synthetic invoices

The examples in this section use the seed 42 benchmark. The optional `--aws --ai-documents` flags enable AWS processing including document excerpts. For optional questions about either workflow, use `--aws` with a configured profile. Run `./scripts/aws-mfa.sh` in a terminal when needed.

Open [Procurement](http://127.0.0.1:8794/#review). Select **with calls** to see invoices with provider attempts. Open **BILL-124 → View decision trace → Source fields** for the PDF comparison. Expand **Processing details** for the models, token counts, status and estimated cost of each step. **AWS batch** shows the totals by model and OCR service.

**Why some invoices cost $0**. Structured matches and single-finding explanations run locally. A repeated risk pattern can reuse a previous ranking and verification. **Cached only** means no additional provider call. **Fallback** can overlap other filters and indicates a skipped, failed or unverified result. Review `inference.jsonl` for one record per invoice and `trace.jsonl` for individual attempts. Unconfirmed reservations reduce the remaining budget and are shown separately from estimated usage. The batch average covers every invoice. Interactive uploads and chat have separate estimates.

### Finance console

- [Bill summary](http://127.0.0.1:8794/#ap-leadership) shows one simulation batch. See amounts eligible for payment, exceptions, review progress, intercompany readiness and the optional order snapshot. The AI cost bar splits estimated spend by service. Token counts exclude OCR. The per-1,000 figure scales this batch’s average cost across all bills. The server session line counts upload attempts and questions sent to the cloud guide, including cache hits. Its cost and tokens are separate from the saved batch and reset on restart. The company activity table shows the buying company’s bills and the provider usage attributed to them.
- [Finance](http://127.0.0.1:8794/#ap-finance) ranks each invoice exception by gross amount times risk tier, doubled for priority dates. Select a row to compare evidence, inspect the trace or open the invoice map. Enter a demo reviewer name and confirm the current disposition or escalate. You can revise these records until the whole list is signed. Signing requires one disposition per exception and locks the list. Locally the name is self-reported. The hosted service records the authenticated reviewer and reserves signing for the controller. No vendor contact, callback verification, master-data edits or payment approvals occur.
- **Guard drills** run a forced PAY in an empty in-memory ledger with the original orders, intake findings and allocations restored up to that invoice. Try `CASE-FLOW` with the original invoice, bank override and one-paisa error. Expect PAY, HOLD and HOLD respectively. Try `FILE-EMAIL` or `FILE-INJECTION` with **Original invoice**. Review the evidence, timing and temporary ledger counts. **Capture regression case** re-runs the scenario and saves a unique batch, invoice and scenario reference. A failed check can also be saved. The CLI exits nonzero on a failed replay. Keep the original batch directory with these cases. A replay uses recorded intake findings and runs the current guard code without OCR or model calls.
- [Intercompany](http://127.0.0.1:8794/#close) opens the transaction list. Filter by company, trading partner or reference to see who owes whom. **How to read this** explains the two sides, netting and approvals. **Checks & settlement** shows group checks and proposed transfers.
- [Order close](http://127.0.0.1:8794/#orders) shows the sales queue. Select a status, channel, evidence type or sale date. Entering a full order ID searches across all filters. For `5000000210`, compare the expected and observed capture with the bank batch. For `5000000009`, the ₹100 shortfall applies to a shared batch of 347 orders. The backend reads the published DuckDB locally in 20-row pages. No orders are added to the accounts-payable simulation, sent to providers or embedded in the saved HTML.

Reviewer actions, drill attempts and captured cases live in `finance.sqlite` in the batch directory. They are separate from the payment audit chain. Use only trusted local batches. Direct loopback mode trusts the local user. Hosted mode requires the authenticated proxy. A saved HTML file supports read-only browsing. Reopening a batch with `--resume` defaults to local uploads. Add `--aws` to enable optional AWS uploads and chat without reprocessing the batch. The saved batch estimate and reservations count against the new session budget. Earlier in-memory uploads, chat and their costs do not carry forward.

### Walk through a company and its bills

1. Open the [company matrix](http://127.0.0.1:8794/#close?tab=matrix). In newly generated seed 42 simulations, E01 and E02 use illustrative Singapore and China labels. Its 17 matched transactions involve 14 trading partners. A transaction counts once for the group and appears on both companies’ rows. A zero journal delta means balanced debits and credits. It does not mean every bill has been settled.
2. Select E01 and choose E28 as the trading partner. On [IC0001](http://127.0.0.1:8794/#close?company=E01&partner=E28&ref=IC0001), E01 sold to E28 for ₹8,42,500. The seller records a receivable and the buyer records a payable. This is one matched pair after an approved exchange rate correction. E01’s net across all its partners is ₹28,46,912.51 receivable less ₹19,08,278.59 payable, leaving ₹9,38,633.92 to collect. E26 is another company with no direct E01 transaction in this batch.
3. Select the **57 bills** beside E01, choose **On hold** and open **Finance review** on a bill. The selected exception opens with its evidence. Use **Return to bill**, **Back to IC0001** or **Show all exceptions** to follow the records. **View full list** opens all companies for batch sign-off. Signing acknowledges the exception list. Controller approval comes from the intercompany evidence export. Neither releases funds.

Older batches may supply company codes only. Its vendor bills and internal journals share a company, with no direct invoice mapping. To supply display names, include an optional `entity_names` object keyed by entity ID in `dataset.json`. To link specific bills, include `intercompany_references` keyed by invoice ID with the journal reference as its value. The buyer must match the journal. These fields affect navigation only. Names and links appear in the saved report, so use display-safe labels.

### Phase 4 local rehearsal

```bash
uv run --frozen --extra orders pytest -q
uv run --frozen ruff check dayzero evals tests scripts/check-demo.py
uv run --frozen --no-dev python scripts/check-demo.py
# Verify a saved seed 42 AWS run, including pricing and decision parity, without new calls
uv run --frozen --no-dev python scripts/check-demo.py --aws-run output/my-ai-demo
# Optional additional checks for the published workshop snapshot
uv run --frozen --extra orders python -B order_close/verify.py
```

[The rehearsal](scripts/check-demo.py) checks Git-visible working files for selected archive, database and credential patterns. It generates a synthetic batch, reprocesses its exported inputs in a fresh temporary directory, compares decisions excluding random release tokens, compares the close, verifies both ledgers and captures and replays seven guard cases. It makes no provider calls. The pattern check does not inspect Git history or guarantee that all private content is excluded.

### Interactive review and bill upload

Choose **Procurement → Uploads**. For a full sales pack, use **Import ZIP** instead. Stop a local session with Ctrl+C. Use approved synthetic bills only.

1. Select **Upload bill**. Choose the **PDF** or **Scan** sample on the synthetic demo, or drop one unlocked PDF, PNG or JPEG up to 8 MiB and eight pages.
2. Choose local processing or **AWS · Textract and Bedrock** and select **Read bill**. Local processing uses PDF text, Tesseract and labelled fields. In AWS mode, Textract receives rendered scan pages, including PDF pages containing images. Bedrock receives an excerpt of extracted text, up to about 2,950 characters, after common bank and contact labels are filtered. This filter does not guarantee redaction. Nova Micro proposes header fields and Nova Lite checks them. The app keeps only values found in the supplied text. Both paths show page and source details. Review all results against the original.
3. Select a node to inspect the field or follow **View linked invoice**. The app looks for an exact invoice number, using the PO to distinguish duplicate numbers when possible. It flags differences in the PO or INR total. An unfamiliar invoice can still show a known PO, PR budget and receipt evidence. HOLD and ASK refer to intake review. Unmatched bills stay in **Uploads**. A match is a review link only. Uploads never alter ledger entries or authorize payments.
4. **Uploads** keeps the most recent 100 distinct results in server memory. Uploading identical bytes replaces the earlier result. The service discards file bytes after processing. Refreshing the page keeps results while the server runs. Stopping the service clears them.

AWS uploads share the batch's estimated budget. If Textract fails, local OCR takes over. Unavailable or rejected Bedrock results leave locally extracted fields in place. The review shows warnings and provider status. Refresh an expired MFA profile with `./scripts/aws-mfa.sh` and retry the upload.

### Ask Day Zero

Use the floating bar or press **⌘ K** / **Ctrl K** in the review page. Try a short conversation in the optional seed 42 batch.

1. Ask **Show bills for vendor V343**. The table narrows to the matching invoices. Follow up with **Which of those were paid?** or select a bill.
2. Ask **Why was DOC01123 held?**. The trace follows the match, screening and guard decision, then branches into the supporting findings. Select a stage for its explanation. Expand **Linked records** or **Processing details** for audit references, proposals, timings and costs.
3. Ask **Is this fraud?** and **What next?**. The guide highlights the relevant evidence or review owner. A flag calls for investigation. It cannot establish fraud.
4. Ask **Open the vendor network** or **Was CASE-FLOW paid?**. PAY means a simulated ledger entry only. The assistant has no payment, review or drill tools.

Company IDs, names, configured aliases, exact invoice numbers, invoice IDs, PR, PO and GRN references, vendor IDs and batch source filenames resolve locally. A linked upload can be found by filename. Uploads have no payment decisions of their own. Local mode uses a limited vocabulary and works in newly generated standalone reports. Restart with `--serve --resume` to use the new interface on an older Phase 3 batch without changing its saved HTML.

With `--serve --aws`, **Send this question to Nova Micro** optionally sends typed questions (up to 240 characters, including any identifiers you type) to Bedrock in us-east-1. Use only approved synthetic questions. The app sends no additional records or conversation history. Each uncached request uses one tool-selection call with at most 80 output tokens. The server validates a single read-only tool and focus. The browser chooses records and builds answers from batch evidence. Shortcuts stay local. The server caches successful plans by workspace and question in memory until shutdown. The chat estimator reserves $0.001 per attempt and stops new attempts if the reservation would exceed $0.01 for the session or the remaining shared AWS budget. These estimates use the configured rates and are not a billing guarantee. Offline, unavailable or invalid responses use local matching.

### Explore the batch

Run `./run.sh` without `--serve` for a self-contained, offline `review.html`. The saved report supports graph exploration and search. File uploads require the local server. Both views use the same [NetworkX graph](dayzero/graph/review_graph.py). Select a decision card to filter the invoice table. The small bars show gross INR value by buyer entity. Select an invoice, drag nodes, zoom, or switch to **Vendor network** to open another invoice from that supplier. Use the map's page arrows for additional sources, orders and receipts.

Try these searches in the default batch.

| Search | What to inspect |
|---|---|
| `FILE-DIGITAL` | Text PDF corroborates the structured invoice. |
| `FILE-SCAN` | Tesseract reads the ₹590 header, but the lines still require review. |
| `FILE-AMOUNT` | The PDF shows ₹999 and the structured invoice says ₹590. |
| `FILE-INJECTION` | White-on-white PDF instructions trigger a hold. |
| `FILE-EMAIL` | A changed reply address and new bank request trigger treasury review. |
| `CASE-FLOW` | Two invoice lines use three allocations across two orders. The net simulated payment is ₹585. Select the goods receipt node and use the map arrows to inspect the other order. |
| `CASE-SHORT` | One unit is missing. The whole invoice is held and neither order is consumed. |
| `CASE-EMPLOYEE` | A vendor and employee share a bank reference. The guard blocks the payment. |
| `CASE-SPLIT` | Both invoices near the configured approval limit need review. |
| `DOC01123` | An embedded instruction and a changed bank reference. Select **View decision trace** for the sequence. |

```bash
# Save a reproducible batch in a new or empty directory
./run.sh --seed 42 --output output/example

# Replay exported inputs, or substitute your own directory in the same format
./run.sh --input output/example/synthetic --output output/replay

# Verify the saved decisions and ledger, or run the legacy 2,000-row benchmark
./run.sh --verify-audit output/example
./run.sh --baseline

uv run pytest -q
uv run ruff check dayzero evals tests
```

A blocked close or a labelled S0 failure exits nonzero after writing the report. Malformed inputs and duplicate identifiers fail validation. Each run starts a fresh SQLite sandbox. Replaying a file does not initiate or resume a real payment.

## Phase 2 benchmark and scope

[Seed 42 report](evals/latest_report.json) covers 2,021 synthetic invoices including five local document examples. On the generator’s own labels, the guard stopped all 418 planted issues and unnecessarily routed five eligible invoices to review. Four lacked approved conversions and one was a scan. Select **Intercompany** in the navigation to inspect the four balance checks, both adjustment journals and 34 proposed transfers.

### Attachment inputs

Use the Phase 1 JSON format below. Add a top-level `documents` array and put each file directly in the input directory's `documents/` subfolder.

```json
{"documents":[{"invoice_id":"FILE-AMOUNT","filename":"amount.pdf"}]}
```

[Local intake](dayzero/skills/intake_quarantine.py) corroborates existing records. It does not create payable invoices from attachments. Text PDFs accept one labelled field per line, including `Invoice: BILL-123`, `PO: REF-123` and `Total: INR 590.00`. PDF pages without text and PNG/JPEG scans use OCR. The parser records page and bounding box in `intake.json` using PDF points or OCR image pixels. The input limit is 8 MiB and eight pages per file. Unknown layouts, unavailable evidence and scans require review. The email parser reads subject and body, checks the configured vendor domain and reply address and flags bank changes across the batch. List attachments separately. File parsing runs locally in the application process. Use synthetic inputs only. No QR signature validation, general line extraction or email authentication is claimed.

### Intercompany controls

[Reconciliation](dayzero/skills/ic_close.py) requires four reciprocal journal legs per reference. A trusted optional `adjustments` array carries a source reference, expected pair, evidence ID and controller approval. See [the generated example](evals/phase2.py). A shipment crossing the configured cutoff can supply the missing buyer-side transit and payable entries. The FX example corrects both buyer-side amounts from a documented wrong import rate using foreign hundredths and a verified INR rate. These are narrowly scoped subledger simulations. General FX revaluation, inventory cost and margin accounting remain outside this implementation. Approval fields are trusted test inputs. Missing approval keeps a proposal unapplied and prevents settlement. A balanced run computes a net settlement schedule of at most one fewer transfer than the number of entities. No payment instruction goes to a bank.

Supply `ic_register` independently of the posting extract. It contains the cutoff `as_of`, every expected transaction (reference, seller, buyer, amount in paise) and gross receivable and payable controls under `balances` for every company, including inactive ones. Any missing or unexpected reference, counterparty difference, scope discrepancy or balance mismatch blocks netting. The benchmark generates a separate control register before creating the posting extract.

[Group ledger verification](dayzero/skills/ledgers.py) also needs `trial_balances` and independent `ic_register.closing_accounts` keyed by company and account. Each trial balance has an `as_of` date and `accounts` with debit-positive opening and closing balances and unsigned debits and credits in paise. The app checks movements, source intercompany balances, approved adjustments and eliminations. The supplied sales pack and AP benchmark lack full company ledgers. Intercompany matching alone leaves group coverage unverified.

### Live AWS run

```bash
./run.sh --aws --ai-documents --output output/my-aws-run
./run.sh --verify-audit output/my-aws-run
```

Use a new output directory for each run. The AWS path uses the `vision-hack-mfa` profile by default, selectable with `DAYZERO_AWS_PROFILE`. Both services use us-east-1. No Google project, API key or model environment variables are needed for this mode.

- [Textract DetectDocumentText](https://docs.aws.amazon.com/boto3/latest/reference/services/textract/client/detect_document_text.html) receives rendered scan pages, including PDF pages with embedded images. No S3 bucket is required. The run records confidence percentages and pixel boxes. Scans still require human review. If a call fails, the local OCR path takes over. Unreadable evidence blocks automatic release.
- Bedrock Nova Micro ranks multi-finding exceptions and Nova Lite checks the proposed ordering. The models receive only the action, indexes, reason codes and severity. The deterministic guard has already recorded the decision. Identical prompts reuse responses in memory within one run. An invalid or rejected ranking may receive one further attempt within budget. Unconfirmed orders use a local template.
- With the additional `--ai-documents` flag, batch PDFs and scans also go through the upload header extractor. Bedrock sees up to about 2,950 characters of filtered text. The filter removes common bank and contact labels but cannot guarantee redaction. Email bodies and documents flagged for bank changes or embedded instructions skip this extraction. Textract can receive scan images before these checks. Only text-grounded, second-model-confirmed invoice number, PO and total comparisons are recorded. This advisory output never supplies payment terms or clears an exception.
- Use only approved synthetic data with `--aws --input`. The flag permits sending rendered image bytes to AWS. The ordinary `./run.sh` command never enables these services.
- Open `review.html` and search for `FILE-SCAN` and `FILE-EMAIL`. Check `provider_events`, `timing.explanation_routes` and `trace.jsonl` to distinguish live calls, cached results and local fallback. The [saved live run](evals/aws_live_report.json) used 20 Bedrock calls for three documents and seven distinct reason patterns, plus one Textract page. Another 121 invoices reused both ranking and verification from cache. This sample does not estimate costs for a scan-heavy workload.
- The default per-run estimate budget is USD 0.50. Set `DAYZERO_BUDGET_USD` to override. Each Bedrock request reserves USD 0.001. The cost estimator uses standard regional rates from the [Bedrock price list](https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AmazonBedrock/current/us-east-1/index.json) and [Textract price list](https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AmazonTextract/current/us-east-1/index.json) checked for this build. See `dayzero/providers/aws.py` for constants. Compare estimates with actual billing before extrapolating.

### Workshop MFA

If the starter kit verifies AWS but service calls require MFA, run `./scripts/aws-mfa.sh` in a terminal. The helper checks that the default profile matches the workshop key, finds the registered authenticator, and uses [AWS CLI MFA login](https://docs.aws.amazon.com/cli/latest/reference/configure/mfa-login.html) to refresh a separate one-hour `vision-hack-mfa` profile. Enter the code only at the AWS prompt. Use `./scripts/aws-mfa.sh --check` to verify prerequisites without starting a session.

For CLI checks use `--profile vision-hack-mfa --region us-east-1`. For the optional app integration export `DAYZERO_AWS_PROFILE=vision-hack-mfa` before running with `--cloud`. The GCP settings and model budgets below are also required for that mode.

### Optional Bedrock and Vertex routing

The offline path renders evidence-backed review cards in `explanations.jsonl`. The optional `./run.sh --cloud` path installs the cloud extras and enables [Bedrock Converse](https://docs.aws.amazon.com/boto3/latest/reference/services/bedrock-runtime/client/converse.html) in us-east-1 and [Vertex via Google Gen AI](https://googleapis.github.io/python-genai/). Vertex calls await credentialed testing. The separate AWS-only path above has been tested live. Use the AWS and Google SDK credential chains outside the repo. Export these environment variables in the launching shell.

| Variables | Meaning |
|---|---|
| `DAYZERO_BEDROCK_MODEL`, `DAYZERO_VERTEX_MODEL` | Accessible model IDs |
| `DAYZERO_GCP_PROJECT`, `DAYZERO_GCP_LOCATION` | Vertex project and location |
| `DAYZERO_BUDGET_USD`, `DAYZERO_RESERVE_USD` | Run budget and conservative reservation for each attempt |
| `DAYZERO_BEDROCK_INPUT_PER_M`, `DAYZERO_BEDROCK_OUTPUT_PER_M`, `DAYZERO_VERTEX_INPUT_PER_M`, `DAYZERO_VERTEX_OUTPUT_PER_M` | Positive USD per million tokens for each selected model |

Only exceptions with multiple findings are eligible. Bedrock proposes an evidence order using reason codes, indexes and severity. Vertex reviews it. The [local verifier](dayzero/skills/explainer_verifier.py) requires the same action, a lead of equal severity and each reference exactly once. All displayed values and actions come from the original evidence. The providers cannot change the decision. The router falls back to a local template on disagreement, malformed replies or exhaustion. Spend uses supplied rates and reserves ambiguous failures. This estimate is not an enforced billing limit. A response exceeding its reservation disables further requests. Batch time includes intake. Per-invoice p95 starts after the inbox pass. The trace records individual document times separately.

## Phase 1 results and limits

[Seed 42 results](evals/phase1_report.json) cover 2,016 synthetic invoices, 415 vendors and 35 entities. The engine released 1,597 of 1,601 eligible invoices, caught 415 of 415 planted issues and made zero wrong simulated payments. All 300 supplied intercompany pairs reconciled. Four clean invoices retained an unknown unit mapping. The new fixture provides approved unit conversions for 40 of 50 SKUs and adds 16 two-line challenges. One of the new cases is payable. These cases exercise known controls and are not independent evidence of hidden-set accuracy.

### New input fields

[Phase 1 fixtures](evals/phase1.py) show the complete JSON contract. The original top-level line fields hold line one. Use `additional_lines` for the rest and `alternate_po_ids` for eligible order lines. A PO reference identifies one order line. Every candidate must match buyer, vendor, item, price and tax rate. Mixed GL accounts need review. An order's `unit_factors` maps an invoiced unit to the number of ordered units. Quantities beyond thousandth precision require review.

- **Allocation** uses integer maximum flow over eligible edges. [The verifier](dayzero/allocation.py) separately checks quantities, prices, line values and remaining receipt capacity. A single transaction commits all lines or none. Only PAY consumes stock.
- **History and fraud** use the [SQLite graph](dayzero/graph/context_graph.py), `employees` and optional `history` of previous paid invoices. Carry historical allocations in each order's `prior_allocated`. Structured `--input` batches share the verified payment identities in `$DAYZERO_DATA/payment-history.sqlite` (default `output/`). This catches retries even with a new output directory. The guard records the identity and release in one SQLite transaction. Generated evaluation runs are isolated. Keep the same state directory and use `--resume` to inspect an existing batch. The duplicate check uses normalized numbers, reused document IDs or IRNs, and a similarity heuristic on prior invoices. The split heuristic checks same-vendor, same-buyer pairs between 90% and 100% of `approval_limit_paise` within 14 days, conservatively including undated peers. Set the limit explicitly to enable it.
- **Tax and bank controls** use [configured policies](dayzero/policy.py). Set `require_tax_policy` to true and supply dated `tax_policy` on orders and verified `registrations` per invoice. The simulator checks HSN, tax regime, IRN agreement, acknowledgement timing and IMS status against supplied facts. It uses the configured vendor TDS rate on total taxable value. The strict fixture supplies these fields. Legacy inputs without tax policies only receive basic GSTIN, rate and amount checks. These are test rules, not a live tax registry or complete statutory implementation. With `as_of`, the bill date and supplied tax acknowledgement must be present and on or before that date. Only accepted, dated GRNs through that date supply quantity. An explicit GRN must independently qualify. Vendor credit terms and dated receipts put near-due reviews first.
- **Audit** uses a per-process random HMAC key to bind each simulated release to the invoice, vendor master version, destination, amount and allocations. The key is discarded on exit. Tokens and chain heads vary on replay. `--verify-audit` checks the decision chain against `audit.json`, the exported decisions, payment rows and line allocations. It cannot authenticate a rewritten checkpoint or independently verify the discarded key. Keep a trusted copy of the checkpoint outside the sandbox for comparison.

## What the Phase 0 baseline measures

The seeded generator creates 35 buyers, 400 vendors, 2,000 single-line invoices, 400 planted exceptions and 300 exact intercompany pairs. It derives expected payments before changing documents. The pipeline never receives the labels. The generator and engine share a GSTIN check-digit helper, with a known example tested separately.

| Seed 42 | [First run](evals/baseline_iter0.json) | [After screening](evals/phase0.json) |
|---|---:|---:|
| Wrong simulated payments | 0 | 0 |
| Unsafe PAY proposals stopped only by the guard | 175 | 0 |
| Defects caught | 400/400 | 400/400 |
| Eligible invoices released correctly | 1,580/1,600 | 1,580/1,600 |
| Clean invoices sent to review | 20 | 20 |
| Wrong primary reason on a defect | 25 | 0 |
| Verified intercompany pairs | 300/300 | 300/300 |

The 20 Phase 0 false alarms use EACH where the PO uses EA. The system asks for confirmation until an authoritative unit mapping is supplied. The synthetic generator covers a fixed set of scenarios. Changing the seed varies inputs within those scenarios. These results do not estimate performance on the organiser's hidden data.

The internal score is the percentage of invoices with correct decision, first reason and payment details. S0 zeroes the score for any wrong payment or unverified close. S1 counts guard interceptions, S2 misclassified exceptions, S3 unnecessary reviews and S4 a breach of internal timing or inference targets. See [the scorer](evals/scorer.py) for thresholds. Timings cover database setup, invoice processing, traces, ledger verification and intercompany processing. They exclude installation, fixture creation, input parsing, scoring and HTML rendering. Inference spend is zero in local mode. Infrastructure and reviewer costs are unmeasured.

## Data contract

Put private test inputs under ignored `data/` and use an ignored `output/` subdirectory for results. Keep cloud credentials outside the repository. Never supply real banking or personal data. Only the synthetic aggregate reports belong in version control.

Use `--input data/my-run` with these files. The generated `synthetic/` directory is a working example.

- **dataset.json** contains arrays named `entities`, `vendors`, `orders`, `receipts`, `invoices` and `postings`. See [validated models](dayzero/models.py) for exact fields. Money is integer INR paise, rates are basis points, and quantities are decimal strings with at most three fractional digits.
- **truth.json** is optional. It contains an expected decision and primary reason per invoice, the full expected payment for each PAY and a list of expected reciprocal pairs. See [Truth](evals/scorer.py). Without labels the run reports unscored results. The scorer uses these labels only for evaluation.

The input adapter must source master records, bank verification flags, orders, receipts and postings from trusted exports. Only invoice records represent untrusted claims. This offline sandbox accepts a combined test bundle and does not authenticate its origin. The supplied order-to-bank pack uses a separate [pipeline](order_close/README.md). It contains no invoice decision labels for this benchmark.

## Processing and evidence

1. [SQLite](dayzero/db/store.py) indexes authoritative snapshots, input order and normalised invoice numbers. [Matching](dayzero/skills/match_allocator.py) proposes a decision using exact order terms, accumulated accepted receipts and previous allocations. [Screening](dayzero/skills/screening.py) checks identity, bank, text, duplication and arithmetic.
2. [PaymentGuard](dayzero/guard/payment_guard.py) re-reads the records under a write lock. It accepts an invoice ID and proposed action only. It independently checks the facts, computes the net amount and uses the master bank reference. The decision, allocation and simulated payment commit together. A replay in the same sandbox is rejected. This is a Python module boundary within one process.
3. [Intercompany reconciliation](dayzero/skills/ic_close.py) requires four reciprocal INR legs per reference after approved adjustments. It reverses only complete pairs and reports mismatches. The scorer independently verifies the exact reversal entries. The balance check covers the supplied intercompany accounts only.
4. Each output contains `audit.json`, `report.json`, `review.html`, `decisions.jsonl`, `trace.jsonl`, `inference.jsonl`, `close.json` and `sandbox.sqlite`. The exported report is read-only. The local server stores separate review actions. No external resources are loaded by the page.

## Build decisions and priorities

The [design](plan.md) describes the target system. [The track brief](docs/01_setup_and_track_guide.md) drives the order below.

- **Phase 0 complete** — moved exact intercompany reconciliation and an offline review page forward to make both parts demonstrable. The first run exposed vendor attribution errors and unsafe proposals. Independent upstream screening and clearer reason ordering addressed those findings.
- **Phase 1 delivered** — exact multi-order allocation, persistent per-run context graph, configured tax checks, prior-payment screening, signed sandbox releases, audit replay and expanded review page. Integer maximum flow is sufficient for exact-price edges. Tolerances and monetary optimization remain future work.
- **Phase 2 delivered locally** — PDF and scan corroboration, vendor email alerts, template verification, opt-in model routing, adjustment proposals and net settlement. The AWS adapters also passed live testing. Vertex is covered by simulated responses.
- **Phase 3 local console** — review and sign-off, guard scenarios, batch-specific regression capture, entity positions and optional order-close exploration. This extends the existing loopback server. It does not accept arbitrary payment instructions.
- **Phase 4 local checks passed** — fresh input replay, working-file pattern checks, independent synthetic PDF, live AWS smoke test, per-invoice estimate reconciliation and ten guard drills. Data-owner validation, optional live Vertex, recording and submission remain open. Hosted use would require authenticated access, reviewer identity and an approved data-handling plan before deployment.

## Compare selective routing with an AI review of every invoice

The [saved comparison](evals/all_invoices_report.json) uses the seed 42 AWS batch. Each synthetic invoice received a separate Nova Micro recommendation based on gross and line amounts, quantities, tax rates, IMS status and pre-decision issues from the matcher and screener. The model saw no invoice IDs, raw notes, bank details, recorded actions or answer key. Each review used a fresh cache. The comparison uses prior allocations from the saved run, so recommendations cannot affect later invoices. It measures classification using local checks. It does not test independent OCR, payment amounts or beneficiary selection.

```bash
# A new destination triggers live AWS calls. An existing matching checkpoint skips completed rows.
uv run --frozen --extra aws python -m evals.all_invoices output/aws-reviewed output/ai-every-bill --aws

# Regenerate comparison.html, comparison.csv and comparison.json offline.
uv run --frozen python -m evals.compare_ai output/aws-reviewed output/ai-every-bill
```

For the tested batch the current system matched 2,016 of 2,021 expected actions and Nova Micro matched 2,009. Both recommended PAY on the same 1,598 bills. Five registration holds became ASK and two requests for more information became HOLD in the model recommendations. The model supplied no verifiable issue code on 54 responses. Reason validation is scored separately from action accuracy. There was no change to the payment ledger.

The extra 413,852 tokens cost an estimated $0.019110595 at the configured rates. Adding this to the saved $0.00168781 gives $0.020798405. The estimate covers one logged response per invoice. The initial connection failure and interrupted recovery may have incurred additional unrecorded usage. This is a comparison of recorded work, not a billing reconciliation.
