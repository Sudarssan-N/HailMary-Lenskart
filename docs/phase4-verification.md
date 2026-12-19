# Phase 4 verification and demo script

The [roadmap](../plan.md) runs from Phase 0 through Phase 4. This check covers the local sandbox and the AWS path. No payment was sent, reviewer sign-off entered or vendor contacted.

## What ran in the original Phase 4 rehearsal

| Phase | Evidence | Limits |
| --- | --- | --- |
| 0 · Evaluation | Replayed the exported seed 42 input in a fresh directory. The scorer found all 418 planted defects. | Synthetic labels only. |
| 1 · Matching and guard | 1,598 simulated PAY, 363 HOLD and 60 ASK. Zero wrong payments. Both local and AWS ledgers verified. | Four eligible bills lacked approved unit conversions and one scan needed review. The matching and tax rules are configured simulations. |
| 2 · Intake, AI and close | Nova Micro drafted and Nova Lite checked header fields and risk rankings. Textract read a scan. All 300 intercompany pairs balanced across 35 entities after two supplied adjustments. | Both models ran on AWS. The optional Vertex adapter has simulated test coverage. The close covers the supplied subledger. |
| 3 · Console | Manually checked PDF and scan uploads, the assistant, live and cached filters, the exception queue, a forced PAY, capture and CLI replay, the close matrix and the order overview. | Review records and regressions are tied to the batch. Uploads are for review only. |
| 4 · Rehearsal | One-command replay, seven guard scenarios, working-tree pattern scan, 115 tests and seven order snapshot checks passed. | Pattern scanning covers configured signatures in Git-visible files. It cannot certify the project as free of confidential content. |

## Cost and decision checks

The [AWS report](../evals/aws_live_report.json) covers 2,021 synthetic invoices in 18.46 seconds. The 21 provider calls used 2,311 input and 465 output tokens plus one OCR page. Ten invoices triggered calls, 121 used only cached results, and 1,890 ran locally. The models prioritized 128 multi-finding exceptions. The other 295 exceptions used local explanations.

| Component | Calls | Estimated USD |
| --- | ---: | ---: |
| Nova Micro | 10 | 0.00008743 |
| Nova Lite | 10 | 0.00010038 |
| Textract | 1 | 0.00150000 |
| Batch | 21 | 0.00168781 |

These are estimates at the configured rates for one batch. They exclude other test runs, uploads, chat, local computing and reviewer time. The run had five attachments. A workload dominated by scans would have a different average. The offline replay reproduced every decision and close journal after excluding per-run release tokens. The models have no payment authority.

A separately created PDF with a different layout, a dotted date and a box quantity linked to BILL-124. Bedrock returned the invoice, PO, date and ₹1,180 total. The upload service flagged a difference from ₹590. This check covered header extraction and linking only. The model did not resolve the packaging conversion.

The workshop order dataset is separate. The local snapshot contained 193,584 orders, with 187,061 closed, 6,050 pending and 473 exceptions under the current assumptions. The pack lacks organiser labels. The [subsequent source review](close-review.md) covers 15 selected cases. The commercial rules need data-owner validation.

## Three-minute walkthrough

1. **0:00–0:45** Open order-close Leadership and **Inspect labels**. Explain the 12 selected exceptions and three controls. Trace the ₹25 capture difference on order 5000000210 to the gateway and the matched bank batch.
2. **0:45–1:10** Show order 5000000009. The ₹100 shortfall belongs to one shared batch. Open Finance and preview **Confirm by reason**.
3. **1:10–1:55** Open the [procurement example](close-review.md). Trace BILL-401 to its approved PR, order and GRN. Record the ₹10 variance follow-up. Show **Mark false positive** and its evidence requirement.
4. **1:55–2:30** Ask for Singapore holds followed by “Same for China”. Show how the company filter and tool selection constrain the results. Open BILL-406 to illustrate why an unrecognized instruction still gets manual review.
5. **2:30–3:00** Try a new PDF. Explain what was extracted, why the intake outcome cannot authorize a payment and how the local guard checks structured evidence. Label generated AP scores as regression checks.

Use the [launch and verification commands](../README.md#see-ai-usage-on-the-synthetic-invoices). Refresh an expired workshop session in the terminal with `./scripts/aws-mfa.sh` before requesting new cloud work. A saved report remains available offline.

## Remaining work

The order assumptions need data-owner confirmation. No workshop Vertex project was configured for this run. Hosting is optional and the console is loopback-only with self-reported reviewer names. Public deployment, a hosted recording, logged-out link verification and portal submission remain outstanding.
