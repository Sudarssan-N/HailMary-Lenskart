# Research prompt: Day-Zero Close (paste into a research-mode chat)

It contains no Lenskart data or keys, so it's safe to paste into an outside chat.

Tips:
- If output is capped, ask first for sections 2, 7, 10 and the taxonomy table.
- Follow up with: "List the 5 claims in your report you are least confident about and re-verify each with a primary source."
- Feed section 10 together with the handbook's "Scope it" prompt.

```
ROLE
You are a research assistant writing the "Related Work + Problem Formulation" sections of a systems paper. The paper's system is an agent that automates accounts payable and the quarter-end financial close for a multi-entity corporate group. Be rigorous. Cite every claim with a working link. Label each source as PEER-REVIEWED, PREPRINT (arXiv/SSRN), STANDARD/REGULATION, INDUSTRY REPORT, or VENDOR CLAIM, and treat vendor claims as unverified.

THE PROBLEM (what the paper's system must do)
A listed Indian company group has 30–40 legal entities and about 2,000 core vendor invoices a quarter. It wants the group's books closed on day 1 of the next quarter. The system must:
1. Three-way match: match each invoice to its purchase order (PO) and goods receipt note (GRN). Handle partial deliveries, split invoices, quantity and price tolerances, and unit-of-measure mismatches. Decide PAY / HOLD / ASK-HUMAN for each invoice.
2. Detect anomalies and fraud: duplicate invoices (exact and near-duplicate: changed invoice numbers, reformatted dates, split amounts), vendor bank-detail changes requested by email (business email compromise / vendor impersonation), wrong GST (wrong rate, wrong GSTIN, IGST vs CGST+SGST place-of-supply errors, invalid GSTIN checksum), and invoice price above the PO price.
3. Intercompany close: reconcile balances that group entities owe each other, net and eliminate them, and produce a balanced consolidated trial balance.
4. Hard constraint: ZERO wrong payments. A single wrong payment fails the system. Every hold must come with a human-readable explanation that a finance lead would sign off.
5. It is evaluated on: right vendor/amount/account per invoice, recall of planted problems, false-alarm rate, books balancing, cost and latency per invoice, and robustness to messy unseen inputs and adversarial "poisoned" actions (e.g., prompt injection inside an invoice PDF or email asking to change bank details or approve a payment).

RESEARCH QUESTIONS. Answer each with a synthesis, not a list of links.

RQ1: Classical foundations. How are 3-way matching, tolerance rules, and duplicate-payment detection done in ERP practice (SAP, Oracle, Coupa, etc.) and in the academic literature? Cover the approaches: rule-based, record linkage / entity resolution (Fellegi–Sunter, fuzzy matching, blocking), and optimisation/assignment formulations for many-to-many invoice-PO-GRN matching.

RQ2: Fraud and anomaly detection in accounts payable and the general ledger. Cover Benford's law, journal-entry anomaly detection (autoencoders, isolation forests, graph methods), duplicate-payment audits, and vendor master-data fraud. Cover BEC: what the FBI IC3 and ACFE reports say about prevalence and loss sizes, and which controls actually work (call-back verification, cooling-off periods, out-of-band confirmation).

RQ3: LLMs and agents for finance and document operations (2023–2026). This is the cutting edge, so prioritise recent work. Cover: invoice/document extraction (LayoutLM-family, Donut, vision-LLMs, benchmarks like CORD, SROIE, DocILE, FUNSD); LLM agents for accounting, auditing and reconciliation; tabular reasoning and financial QA benchmarks (FinQA, TAT-QA, FinanceBench, and any agentic finance or accounting benchmarks); and where LLMs fail on arithmetic and numbers. What is the current best practice for keeping LLMs out of the arithmetic path (tool use, program-of-thought, deterministic calculators)?

RQ4: Intercompany reconciliation and consolidation. Cover the accounting rules: Ind AS 110 / IFRS 10 consolidation and elimination of intercompany balances. Cover algorithms for multilateral netting, matching intercompany transactions with timing, FX and cut-off differences, and tie-out. Has anyone published research on automating the "fast close" or "continuous close"? Give the published benchmarks for days-to-close (e.g., APQC, Gartner, Hackett).

RQ5: Indian specifics. Cover the GST invoice rules and e-invoicing (IRN, QR code, IRP), the GSTIN structure and checksum algorithm, GSTR-2B / input tax credit reconciliation, TDS on vendor payments, MSME 45-day payment rule (Section 43B(h)), and any published work on GST fraud (fake invoices, circular trading) and its detection, including the graph-based approaches used by tax authorities.

RQ6: Safety and verification for agents that move money. Cover guard models and independent verifiers (LLM-as-judge vs deterministic policy engines), prompt-injection defences for agents that read untrusted documents and email (e.g., dual-LLM / CaMeL-style designs, spotlighting, capability-scoped tools), risk-tiered autonomy, human-in-the-loop exception queues, separation of duties / maker-checker as a control, and the audit trail requirements (SOX-style ITGCs, Indian Companies Act internal financial controls / CARO). How should "zero wrong payments" be formalised: precision-at-pay = 1, with abstention to HOLD/ASK? Cite selective prediction / abstention / conformal-prediction literature that fits.

RQ7: Evaluation methodology. How do papers and industry evaluate AP automation? Cover metrics (straight-through-processing rate, touchless rate, exception rate, cost per invoice, duplicate-payment recovery rate), how synthetic AP datasets with planted anomalies are built, and any public datasets (e.g., synthetic invoice datasets, PaySim-like generators, public procurement/vendor data) usable for evaluation. Give the industry benchmarks for cost per invoice and processing time (APQC, Ardent Partners, IOFM).

RQ8: Commercial landscape. In one table, compare SAP, Oracle, Coupa, BlackLine, Trintech, HighRadius, AppZen, Vic.ai, Stampli, Tipalti, Basware, and Indian players (e.g., Zoho Books, Tally, ClearTax/Clear, Cygnet). Columns: what each automates, claimed touchless rate, how they handle fraud and bank-change risk, and what remains unsolved. Label these as vendor claims.

OUTPUT FORMAT (write it like a paper)
1. Abstract (150 words): the problem, why it is hard, the gap in existing work.
2. Problem formulation: formal definitions. The inputs (invoice, PO, GRN, vendor master, bank-change events, intercompany ledgers), the decision function invoice → {PAY, HOLD, ASK} with reason codes, constraints (zero wrong payments, cost/latency budgets), and the objective (maximise touchless rate subject to precision-at-pay = 1).
3. Related work: one subsection per RQ1–RQ7, each ending with a "Gap" sentence.
4. Taxonomy table of AP error/fraud types. Columns: type, how it shows up in data, detection method (deterministic rule / statistical / ML / LLM), the best signal, and a false-positive risk.
5. Commercial landscape table (RQ8).
6. Evaluation protocol: metrics, how to generate a synthetic dataset with planted anomalies (which anomalies, at what rates), severity tiers (a wrong payment is a blocker), and how adversarial / prompt-injection test cases should be built.
7. Recommended architecture with justification from the literature. Specifically argue which parts must be deterministic (matching arithmetic, GST checks, netting, the payment guard) and which parts benefit from an LLM (messy extraction, fuzzy vendor matching, explanations, email intent). Cover where an independent guard sits, and how human-in-the-loop exceptions are routed by risk tier.
8. Unit economics: realistic cost per invoice today (manual vs automated, India and global), LLM token cost per invoice for a routed design (small model for most, frontier model only for exceptions), and the ROI framing for days-to-close.
9. Open problems / what a novel contribution would look like.
10. A build-ready summary for a one-day prototype: the 10 highest-value findings as bullet points, each one actionable (e.g., "GSTIN checksum is mod-36 Luhn-style. Implement it deterministically"), plus the 5 traps to avoid.
11. References: full list, grouped by source type, with links. Prefer 2022–2026 for LLM/agent work. Include seminal older work for record linkage, Benford, and fraud.

RULES
- Do not invent papers, numbers, or links. If you cannot find evidence for something, say "no published evidence found".
- Separate what is established, what is promising, and what is only vendor marketing.
- Prefer primary sources (papers, standards, government notifications such as CBIC/GSTN for GST) over blogs.
- Keep each related-work subsection dense: around 200–300 words, with citations inline.
```
