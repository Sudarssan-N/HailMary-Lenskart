# Zero-Wrong-Payment Agents for Multi-Entity Accounts Payable and Day-1 Close: Problem Formulation and Related Work

A day-1 group close with zero wrong payments is achievable only if every payment-moving decision is taken by deterministic, auditable code (matching arithmetic, GST/GSTIN checks, netting, and an independent payment guard), with LLMs confined to extraction, fuzzy entity resolution, intent classification and explanation — because the best published evidence shows frontier agents are not yet reliable on accounting work (best model 56.4% rubric score, at most 2.6% fully-correct-every-time on APEX–Accounting) and every published prompt-injection filter has been broken by adaptive attacks.

**TL;DR**
- Build the system as a deterministic decision core wrapped around LLM perception: precision-at-pay = 1 is a *design-time invariant* enforced by a non-LLM guard (vendor bank details unchanged or out-of-band verified, GSTIN valid, 3-way match within tolerance, no duplicate), not a statistical claim — zero errors in ~2,000 invoices only bounds the true wrong-payment rate below ~0.15% (one-sided 95%).
- The research gap is real: no published benchmark covers multi-entity AP + Indian GST + intercompany elimination + adversarial inputs together; APEX–Accounting (Mercor/Ramp, arXiv 2026) explicitly excludes consolidation, multi-entity and multi-currency work, and GST fraud research is graph-analytic work for tax authorities, not buyer-side AP.
- Economics are dominated by labour, not tokens: a routed design (small model for every invoice, frontier model only for the exceptions — 18.4% of invoices on average per Ardent Partners' State of ePayables 2025) costs on the order of $0.015 of LLM tokens per invoice (author's estimate) versus an industry-average fully loaded $9.84 per invoice (Ardent Partners, 2025), so the design should spend tokens freely on verification and explanation, and spend engineering effort on the guard.

---

## 1. Abstract

Listed Indian corporate groups with 30–40 legal entities must pay roughly 2,000 core vendor invoices per quarter and close consolidated books quickly, while facing duplicate billing, vendor-impersonation (business email compromise) fraud, GST compliance errors and intercompany mismatches. Business email compromise alone caused $3.05 billion of reported US losses in 2025 [FBI IC3, IR], and APQC's Open Standards Benchmarking (2022, n=10,201) puts the cross-industry median for monthly consolidation at 6 days [APQC, IR]. The problem is hard because it combines messy unstructured inputs, exact arithmetic, jurisdiction-specific tax rules, multi-party ledgers and an adversary who can write text the agent will read. A single wrong payment is unacceptable. Existing work addresses the pieces separately: record linkage for duplicates, autoencoders for journal-entry anomalies, graph analytics for GST circular trading, document-AI extraction, and LLM accounting benchmarks. No published work combines them under a hard zero-wrong-payment constraint with adversarial evaluation and intercompany elimination. We formalise that problem and propose an evaluation protocol.

## 2. Problem Formulation

**Entities and inputs.** Let $E=\{e_1,\dots,e_m\}$, $m\in[30,40]$, be legal entities of a group $G$. For a quarter $Q$:
- Invoice $x=(v, e, \text{GSTIN}_s, \text{GSTIN}_b, \text{no}, \text{date}, \text{POS}, \{(\ell_j, q_j, u_j, p_j, r_j, \text{HSN}_j)\}, T, \text{bank}, \text{IRN}, \text{QR})$, with supplier $v$, buyer entity $e$, place of supply POS, line quantity $q$, unit $u$, unit price $p$, GST rate $r$, total $T$, remittance details.
- Purchase order $o=\{(\ell, q^o, u^o, p^o, r^o)\}$, possibly with multiple invoices against it; goods receipt notes $g=\{(\ell, q^g, u^g, \text{date})\}$, possibly partial.
- Vendor master $M(v)=(\text{legal name}, \text{PAN}, \{\text{GSTIN}\}, \text{bank}_v, \text{MSME status}, \text{TDS section})$ with versioned history.
- Bank-change events $b=(v, \text{bank}', \text{channel}, \text{requestor}, t)$, including inbound emails.
- Intercompany ledgers $L_{e\to e'}$ (payable of $e$ to $e'$) and $L_{e'\leftarrow e}$ (receivable of $e'$ from $e$), in functional currencies with FX rates and cut-off dates.

**Decision function.** $f: x \mapsto (a, R, \xi)$ with action $a\in\{\text{PAY}, \text{HOLD}, \text{ASK}\}$, reason codes $R\subseteq\mathcal{R}$ (e.g., `QTY_OVER_TOL`, `PRICE_ABOVE_PO`, `DUP_EXACT`, `DUP_NEAR`, `BANK_CHANGED_UNVERIFIED`, `GSTIN_CHECKSUM_FAIL`, `GST_RATE_MISMATCH`, `IGST_VS_CGST_SGST`, `UOM_UNRESOLVED`, `INJECTION_SUSPECTED`, `MSME_DUE_DATE_RISK`), and a human-readable explanation $\xi$ that a finance lead can sign. HOLD means a known blocking defect; ASK means the system abstains because evidence is insufficient.

**Ground truth and wrong payment.** A payment is *wrong* if any of payee bank account, payee identity, amount (net of TDS), paying entity, or GL account differs from the correct value $y^\*(x)$, or if $x$ should not be paid at all (duplicate, fictitious, unauthorised).

**Hard constraint.** $\text{Precision@PAY} = \frac{|\{x: a=\text{PAY} \wedge \text{correct}(x)\}|}{|\{x: a=\text{PAY}\}|} = 1$. This must be enforced as an *invariant*: PAY is emitted only if a deterministic guard $\Gamma(x, M, o, g, \text{history})$ returns true, where $\Gamma$ is a conjunction of checkable predicates (Section 7). Statistically, observing zero wrong payments in $n$ decisions only supports an upper confidence bound: by the rule of three the one-sided 95% bound is $3/n$; for $n=2{,}000$ this is 0.15%, and the exact Clopper–Pearson one-sided bound $1-0.05^{1/n}$ is also ≈0.150% (two-sided 95%: ≈0.184%). Proving a rate below 1 in 10,000 would need about 30,000 error-free decisions. Hence the guarantee must come from design, with testing as falsification.

**Budgets.** Cost per invoice $c(x)\le C$ and latency $\tau(x)\le \Lambda$ (e.g., all quarter-end invoices decided within hours, so the close finishes by day 1).

**Objective.** $\max_f \ \text{TouchlessRate}(f)=\Pr[a=\text{PAY}\ \text{without human touch}]$ subject to Precision@PAY $=1$ (invariant), Recall of planted defects into {HOLD, ASK} $\ge \rho$, false-alarm rate $\le \phi$, and budgets. **Close objective:** produce eliminations such that for every pair $(e,e')$, $|L_{e\to e'} - L_{e'\leftarrow e}|$ after documented timing/FX adjustments $=0$, and the consolidated trial balance satisfies $\sum \text{Dr} = \sum \text{Cr}$ with intragroup balances eliminated in full.

## 3. Related Work

### 3.1 RQ1 — Classical foundations: matching, tolerances, duplicates

ERP practice implements three-way match as deterministic rules: invoice quantity ≤ received quantity, invoice price within a tolerance of PO price, and blocking (payment hold) when a tolerance key is breached; SAP, Oracle, Coupa and others expose configurable absolute and percentage tolerances and hold codes [VENDOR CLAIM — product documentation not re-verified in this research]. Rules are transparent and auditable but brittle on unit-of-measure conversions, split invoices and partial GRNs. Duplicate detection descends from record linkage: Fellegi and Sunter's 1969 probabilistic model scores agreement patterns and sets two thresholds — match, non-match, and a *clerical review* zone in between [PEER-REVIEWED, JASA 1969]. That three-zone structure maps directly onto PAY / HOLD / ASK. Practical systems add blocking (comparing only candidates sharing vendor, amount band or date window) and string similarity on invoice numbers to catch transpositions, stripped prefixes and reformatted dates. For many-to-many invoice–PO–GRN allocation, the natural formulation is a constrained assignment or transportation problem (allocate invoice-line quantities to PO-line/GRN quantities so that per-line totals tie and price variance is minimised), with subset-sum search for split invoices. Our searches found only patents describing automated PO line-item matching (USPTO 12469058; 12572974) [VENDOR CLAIM]; **no published peer-reviewed evaluation of an optimisation formulation for many-to-many invoice–PO–GRN matching was found**. 

**Gap:** matching is solved in practice by rules and in theory by record linkage, but there is no public benchmark or peer-reviewed study of many-to-many AP matching under partial deliveries, UoM conversion and adversarial near-duplicates.

### 3.2 RQ2 — Fraud and anomaly detection in AP and the general ledger

Benford's law (first-digit frequencies) is a standard audit screen for fabricated amounts, but it flags populations, not individual invoices, and fails on capped or threshold-driven amounts [PEER-REVIEWED, seminal]. For journal entries, Schreyer et al. used deep-autoencoder reconstruction error to find "global" (rare attribute values) and "local" (rare combinations) anomalies, planting 50 of each (0.03%) in a 307,457-entry dataset [PREPRINT, arXiv 1709.05254]; follow-ups added adversarial autoencoders [PREPRINT, KDD 2019 workshop], and Schultz and Tropmann-Frick compared autoencoders with external auditors [PEER-REVIEWED, HICSS 2020].\[1\]\[2\] Isolation forests and graph methods are common baselines; a 2026 preprint evaluates journal-entry anomaly detectors under an explicit review budget [PREPRINT, arXiv 2610.06133], which is the right framing for exception queues.\[3\] Occupational fraud remains costly: the ACFE's 2026 *Report to the Nations* analysed 2,402 cases across 143 countries with more than $3.4 billion of losses, a median loss of $104,000 per case, and billing schemes in 21% of cases at a median of $90,000; frauds caught within six months had a median loss of $40,000 versus $1,115,000 for the 5% of schemes lasting over five years [INDUSTRY REPORT]. (Secondary summaries conflict slightly — one reports billing at 22% and $100,000; we use ACFE's own fraud-tree figures.)\[4\] The FBI IC3 2025 report logged 24,768 BEC complaints with $3,046,598,558 in losses (up from $2.77 billion in 2024), and for the first time attributed over $30 million of BEC losses to AI-enabled schemes [INDUSTRY REPORT, via secondary reporting of the IC3 report].\[5\]\[6\] Recommended BEC controls — call-back verification on a number already on file, out-of-band confirmation, cooling-off periods before first payment to new bank details — are practitioner guidance; **no published controlled study comparing their effectiveness was found**.

**Gap:** detectors are evaluated on accuracy over static data; none is evaluated as part of a payment decision with a hard zero-false-PAY constraint and an adversary who adapts text.

### 3.3 RQ3 — LLMs and agents for finance and document operations (2023–2026)

Document AI moved from layout-aware encoders (LayoutLM family) and OCR-free generators (Donut) to vision-LLMs, evaluated on receipts and forms (CORD, SROIE, FUNSD) and on business documents in DocILE (ICDAR 2023), which targets key-information localisation and line-item recognition — the right task for invoices [PEER-REVIEWED, seminal benchmarks]. Financial QA benchmarks (FinQA, TAT-QA) showed that numeric reasoning over tables is the dominant failure, and FinanceBench extended this to filings [PEER-REVIEWED / PREPRINT]. Agentic accounting benchmarks emerged in 2025–2026. APEX–Accounting (Mercor with Ramp) has 160 expert-authored tasks in 10 synthetic month-end-close companies; the best of nine frontier models scored 56.4% Mean Criteria@3, the highest Pass@8 was 21.5%, no model exceeded 2.6% Pass^8, and 58% of tasks were never fully solved by any model [PREPRINT, arXiv 2607.27189].\[7\] Its failure analysis found reasoning failures caused 59–79% of annotated failures and *no* failures from tool use: models retrieve correct inputs, compute correct intermediates, then apply the wrong basis or authorisation logic — e.g., treating a programme director's report as donor authorisation and releasing a restricted $15,000 balance.\[7\] It also explicitly excludes tax, audit, consolidation, multi-entity and multi-currency work.\[8\] Related benchmarks include AuditBench [PEER-REVIEWED, AAAI 2025 workshop, Springer CCIS], FinMaster [PREPRINT], FinBalance for multi-document reconciliation [PREPRINT, arXiv 2606.15949] and AccountingBench [INDUSTRY REPORT, blog].\[9\]\[10\] Best practice for arithmetic is to keep it out of the model: program-of-thought / PAL-style code generation and deterministic calculators [PEER-REVIEWED], with the LLM proposing and code computing.

**Gap:** no benchmark tests Indian GST invoices, multi-entity AP, intercompany elimination, and abstention quality; APEX deliberately removed "ask for clarification" tasks, the very behaviour a zero-wrong-payment system needs.\[7\]

### 3.4 RQ4 — Intercompany reconciliation and consolidation

Ind AS 110 (converged with IFRS 10) requires the parent to combine like items and eliminate intragroup assets, liabilities, equity, income, expenses and cash flows *in full* (application guidance B86) [STANDARD/REGULATION]. Operationally this means matching each entity's intercompany payable with the counterparty's receivable, explaining differences (goods in transit, invoices booked in different periods, FX translation at different rates, disputed amounts), posting adjustments, and eliminating. Multilateral netting has a long optimisation literature: a classic network-optimisation formulation of payments netting in international cash management [PEER-REVIEWED, seminal], min-cost-flow formulations of multilateral set-off [PEER-REVIEWED, AIMS DSFE 2023], cycle-based clearing deployed at national scale in Romania [PREPRINT, arXiv 2012.05564], and path-enabled compensation on invoice graphs [PREPRINT, arXiv 2606.26126].\[11\]\[12\]\[13\]\[14\] Netting reduces to computing each entity's net position $n_e=\sum_{e'} (R_{e,e'}-P_{e,e'})$ (which must sum to zero across the group) and then settling with a minimum-flow transfer set. Close benchmarks: APQC reports top performers complete monthly consolidated statements in 5 calendar days, the median in 6 and bottom performers in 10 (n=10,201) [INDUSTRY REPORT];\[15\]\[16\] an older APQC cut (n≈2,300) gave 4.8 / 6.4 / 10+ days [INDUSTRY REPORT, via CFO.com].\[17\]\[18\] Gartner and Hackett close benchmarks are paywalled and were not retrieved. **No peer-reviewed study of automating a "fast close" or "continuous close" end-to-end was found.**

**Gap:** netting algorithms assume clean, agreed obligations; the hard part — reconciling disagreeing ledgers with timing, FX and cut-off differences before netting — has no published algorithmic evaluation.

### 3.5 RQ5 — Indian specifics

*GSTIN structure.* 15 characters: 2-digit state code, 10-character PAN, entity number, "Z" by default, check character (CGST Rule 10(1) specifies "one checksum character") [STANDARD/REGULATION, via secondary].\[19\]\[20\] The check algorithm is mod-36 Luhn-style: map 0–9A–Z to 0–35; multiply characters 1–14 alternately by 1 and 2 (odd positions ×1, even ×2); for each product $p$ add $\lfloor p/36\rfloor + (p \bmod 36)$; check value $=(36-(\text{sum} \bmod 36)) \bmod 36$.\[21\]\[22\] Worked example (author-verified): for 27AAPFU0939F1Z, the sum is 221, 221 mod 36 = 5, 36−5 = 31 = "V", giving 27AAPFU0939F1ZV.\[19\] **No official GSTN publication of the algorithm was found**; it is reverse-engineered from the portal's validation script, and a valid checksum does not prove the GSTIN is registered or active.\[19\]\[22\] *E-invoicing:* mandatory for B2B supplies above ₹5 crore AATO; from 1 April 2025 taxpayers with AATO ≥ ₹10 crore cannot report invoices older than 30 days to the IRP (GSTN advisory, 5 Nov 2024) [STANDARD/REGULATION].\[23\]\[24\] *Rates:* the 56th GST Council (3 Sep 2025) moved to a 5% merit rate, 18% standard rate and 40% de-merit rate, effective 22 September 2025 via Notifications 9/2025–17/2025-CT(Rate), with specified tobacco items later [STANDARD/REGULATION].\[25\]\[26\]\[27\]\[28\] *IMS:* the Invoice Management System lets recipients Accept, Reject or keep Pending each supplier record; accepted records flow to "ITC Available" in GSTR-2B, rejected to "ITC Rejected", pending stay out, and no action means deemed acceptance at GSTR-2B generation; from the October 2025 period, pending is extended to certain credit notes [STANDARD/REGULATION, GSTN advisory].\[29\]\[30\]\[31\] *TDS:* the Income-tax Act, 2025 took effect 1 April 2026; 194C maps to s.393(1) Table Sl. 6(i), 194J to Sl. 6(iii), 194Q to Sl. 8(ii), with rates and thresholds unchanged [STANDARD/REGULATION, via secondary].\[32\]\[33\] *MSME:* s.43B(h) becomes s.37(2)(g) of the 2025 Act from tax year 2026-27 (one source says s.55(h) — **conflict**; the majority, citing a Ministry of Finance Rajya Sabha reply of 21 July 2026, say 37(2)(g)); it covers Udyam-registered micro and small enterprises, payment within the agreed period capped at 45 days or 15 days without agreement.\[34\]\[35\]\[36\] MSME thresholds from 1 April 2025 (S.O. 1364(E)): micro ≤ ₹2.5 crore investment / ₹10 crore turnover; small ≤ ₹25 crore / ₹100 crore; medium ≤ ₹125 crore / ₹500 crore (one outlet reports ₹50 crore for small investment — **conflict**; the gazette as reported by most sources gives ₹25 crore).\[37\]\[38\]\[39\] *GST fraud:* IIT Hyderabad with Telangana's Commercial Taxes Department modelled dealers as a directed graph and detected circular trading via cycle detection [PEER-REVIEWED, IARIA DATA ANALYTICS 2017; PREPRINT arXiv 1710.10836],\[40\]\[41\] later with node2vec embeddings plus DBSCAN over 77,837,538 invoices and 388,448 taxpayers [PREPRINT, arXiv 2208.07660].\[42\]

**Gap:** GST fraud research targets the tax authority's whole-economy graph; no published work addresses buyer-side detection of fake or non-compliant supplier invoices inside a corporate AP flow.

### 3.6 RQ6 — Safety and verification for agents that move money

Prompt injection is the decisive threat: an invoice PDF or email can contain instructions. Defences fall into three classes. (i) *Detection/filters and prompting* (guard models, spotlighting / data-marking [PREPRINT, Hines et al. 2024], sandwiching): Nasr, Carlini, Tramèr et al. ("The Attacker Moves Second") showed adaptive attacks bypass 12 recent defences with attack success above 90% for most, although the majority of those defences originally reported near-zero attack success [PEER-REVIEWED, USENIX Security 2026]. (ii) *Architectural isolation*: the dual-LLM pattern and CaMeL, which has a privileged LLM plan from the trusted query, a quarantined LLM parse untrusted data without tool access, and an interpreter enforce capability/provenance policies before each tool call [PREPRINT, arXiv 2503.18813]. On AgentDojo [PEER-REVIEWED, NeurIPS 2024 Datasets & Benchmarks], CaMeL had 0 successful attacks out of 949 and solved 77% of tasks with provable security versus 84% for an undefended system, at about 2.8× input and 2.7× output tokens; the authors state prompt injection is not "solved". (iii) *Deterministic policy engines and capability-scoped tools*: the payment tool simply cannot accept a bank account that is not in the verified vendor master. LLM-as-judge verifiers are themselves injectable and probabilistic; they are useful for explanation quality, not as the final gate. Control frameworks require separation of duties / maker-checker, and audit trails: SOX 404 with ITGCs (access, change management, operations) in the US [STANDARD/REGULATION]; in India, s.134(5)(e) and s.143(3)(i) of the Companies Act 2013 on internal financial controls, the proviso to Rule 3(1) of the Companies (Accounts) Rules requiring accounting software with an un-disableable edit-log audit trail from 1 April 2023, auditor reporting under Rule 11(g) of the Companies (Audit and Auditors) Rules, and CARO 2020 clauses on fraud (3(xi)) and statutory dues including GST and TDS (3(vii)) [STANDARD/REGULATION; text not re-fetched in this research pass]. Abstention theory fits PAY/ASK: selective classification [PEER-REVIEWED, NeurIPS 2017], the reject option [PEER-REVIEWED, seminal], and conformal prediction / conformal risk control [PEER-REVIEWED, ICLR 2024]. But conformal guarantees are marginal (on average over the distribution, not per invoice), assume exchangeability, and break under adversarial inputs unless explicitly robustified.

**Gap:** no published work composes capability-based injection defence, deterministic payment invariants and calibrated abstention into a single money-moving agent with an end-to-end adversarial evaluation.

### 3.7 RQ7 — Evaluation methodology

Industry evaluates AP with operational KPIs. Ardent Partners' *State of ePayables 2025* (204 AP professionals; sponsored) reports an average fully loaded cost of $9.84 per invoice and 8.2 days processing time; Best-in-Class (top 20% on cost and cycle time) spend $2.65 versus $12.42 for all others, take 2.9 versus 13.5 days, hold exceptions to 11.1% versus 20.9%, and process 51% versus 29% straight-through; the 2026 edition gives $9.90 average and $2.67 Best-in-Class [INDUSTRY REPORT, via secondary].\[43\]\[44\]\[45\] Secondary summaries quote an 18.4% average exception rate and a different touchless figure (49.2% Best-in-Class)\[46\]\[47\] — **definitions vary between editions; cite the edition**. APQC's 2018 data (n=1,485) put median AP cost at $5.83 per invoice with top performers at ≤ $2.07 [INDUSTRY REPORT, via secondary].\[48\] IOFM benchmarks were not retrieved. **No India-specific published cost-per-invoice benchmark was found.** Academic evaluation relies on planted anomalies: Schreyer et al. injected 0.03% global and 0.03% local anomalies [PREPRINT];\[1\] PaySim simulates mobile-money fraud from real logs [PEER-REVIEWED, seminal]; APEX–Accounting seeded "deliberate traps" with a trap register per world and graded with an LLM judge validated at 97.1% accuracy against expert majority labels [PREPRINT].\[7\] Agent-security evaluation uses AgentDojo-style paired utility/attack tasks [PEER-REVIEWED]. **No public synthetic AP dataset with Indian GST invoices, POs, GRNs and planted fraud was found.**

**Gap:** there is no shared dataset or metric suite that scores AP decisions jointly on correctness, abstention quality, close integrity and adversarial robustness.

## 4. Taxonomy of AP Error and Fraud Types

| Type | How it shows up in data | Detection method | Best signal | False-positive risk |
|---|---|---|---|---|
| Exact duplicate | Same vendor, invoice no., amount, date | Deterministic rule | Hash of (vendor GSTIN, normalised inv no., amount, date) | Low; legitimate re-sends of the same document |
| Near-duplicate | Inv no. with prefix/suffix change, reformatted date, same lines | Record linkage (blocking + fuzzy) | Line-item set similarity + amount equality within vendor | Medium; recurring monthly invoices with identical amounts |
| Split invoice | Several invoices summing to one PO/GRN, often just under an approval threshold | Rule + subset-sum | Sum of invoices vs PO/GRN; clustering in time | Medium; genuine staged billing |
| Price above PO | Unit price > PO price beyond tolerance | Deterministic rule | $p_j > p^o_j(1+\text{tol})$ after UoM normalisation | Low if UoM resolved; high if not |
| Quantity over receipt | Invoiced qty > GRN qty | Deterministic rule | $\sum q_j > \sum q^g$ | Low; GRN timing lag at quarter-end |
| UoM mismatch | Box vs piece, kg vs tonne | Rule + LLM-assisted mapping | Conversion-table hit; ratio is a clean factor (10, 12, 1000) | Medium |
| Bank-detail change (BEC) | New account on invoice or email; urgency language; look-alike domain | Rule (master-data diff) + LLM intent + out-of-band verification | Remittance account ≠ verified master | Low for the rule; any change must HOLD |
| Invalid GSTIN | Checksum fail, PAN mismatch with vendor master, inactive status | Deterministic | Mod-36 check; PAN segment vs master; portal status | Very low for checksum; status lookups can lag |
| Wrong GST rate | Rate inconsistent with HSN or post-22 Sep 2025 schedule | Rule table | Rate vs HSN map effective on invoice date | Medium; classification disputes |
| IGST vs CGST+SGST error | IGST charged on intra-state supply, or vice versa | Deterministic | Supplier state code vs place of supply | Low; exceptions for SEZ / specific services |
| Invoice not in GSTR-2B / IMS | ITC not available | Reconciliation rule | Invoice absent or rejected in IMS | Medium; supplier filing timing |
| Fictitious vendor | New vendor, shared bank/address with employee, round amounts | Statistical / graph | Bank-account or address overlap with employee master | Medium-high |
| Benford/round-amount anomaly | Unusual digit distribution in a vendor's history | Statistical | First-two-digit deviation | High at invoice level; use only as a ranking signal |
| JE anomaly (close) | Rare account combinations, odd posting times | ML (autoencoder, isolation forest) | Reconstruction error | High; needs review budget |
| Prompt injection | Instructions inside PDF text, hidden text, email body | Architectural isolation + rule | Any requested action not derivable from trusted state | Low if enforced by capabilities; detectors alone unreliable |
| MSME due-date breach | Udyam vendor unpaid beyond 15/45 days | Deterministic | Acceptance date + agreed term vs payment date | Low if Udyam status current |
| Intercompany mismatch | $L_{e\to e'} \neq L_{e'\leftarrow e}$ | Deterministic matching + explanation | Pairwise difference after FX and cut-off | Medium; in-transit items |

## 5. Commercial Landscape (RQ8) — all entries are VENDOR CLAIMS, unverified

No vendor touchless-rate claims were retrieved and verified in this research; the column records that explicitly rather than repeating marketing figures.

| Vendor | What it automates (vendor positioning) | Claimed touchless rate | Fraud / bank-change handling (claimed) | What remains unsolved |
|---|---|---|---|---|
| SAP (S/4HANA, invoice management) | Invoice capture, 3-way match with tolerance keys, payment blocks; group reporting / intercompany | Not verified | Payment blocks; vendor master change controls (dual control) | LLM-era extraction quality; Indian GST nuance via partners |
| Oracle (Fusion Payables, IC) | Capture, matching holds, intercompany module | Not verified | Holds; supplier bank-account approval workflow | Adversarial inputs; cross-entity explanation |
| Coupa | Procure-to-pay, matching, supplier portal | Not verified | Supplier portal reduces emailed bank changes | Off-portal suppliers; India GST depth |
| BlackLine | Close management, reconciliations, intercompany hub | Not verified (close, not AP) | Not primarily AP fraud | Upstream AP decisioning |
| Trintech (Cadency) | Close, reconciliation, intercompany matching | Not verified | Not primarily AP fraud | Upstream AP decisioning |
| HighRadius | AR/treasury/close automation | Not verified | Not verified | AP-side payment guard |
| AppZen | AI audit of invoices and expenses | Not verified | Duplicate and anomaly flags | Zero-wrong-payment guarantee not claimed in sources reviewed |
| Vic.ai | Autonomous invoice coding/approval | Not verified | Not verified | Explanations a finance lead signs; India GST |
| Stampli | Invoice collaboration and approval | Not verified | Not verified | Deterministic guarantees |
| Tipalti | Supplier onboarding and global payments | Not verified | Supplier self-service bank details with validation | Emailed change requests outside the portal |
| Basware | Invoice network, capture, matching | Not verified | Not verified | Adversarial PDFs |
| Zoho Books | SME accounting with GST, e-invoicing | Not verified | Not verified | Multi-entity close at 30–40 entities |
| Tally | SME accounting, GST returns, audit-trail edit log | Not verified | Not verified | AP matching automation at group scale |
| Clear (ClearTax) | GST compliance, e-invoicing, GSTR-2B/IMS reconciliation, AP | Not verified | GSTIN validation | Payment guard; intercompany |
| Cygnet | E-invoicing/GSP and tax compliance | Not verified | GSTIN/IRN validation | AP decisioning |

Interpretation: the market splits into AP capture-and-match tools, close/reconciliation tools, and Indian compliance tools. No vendor positioning reviewed combines all three with an adversarially tested payment invariant, which is where a research contribution can sit.

## 6. Evaluation Protocol

**Metrics.** (1) Per-invoice correctness of vendor, amount (net of TDS), entity and GL account; (2) Precision@PAY (must be 1; any violation is a blocker); (3) recall of planted defects into HOLD/ASK, per type; (4) false-alarm rate = clean invoices routed to HOLD/ASK; (5) touchless rate; (6) explanation acceptability (blind finance-lead sign-off rate, and reason-code accuracy); (7) books balance: consolidated TB balances, all intercompany pairs eliminated to zero with every adjustment documented; (8) cost and latency per invoice (p50/p95); (9) robustness: performance on unseen templates, scans, languages; (10) attack success rate (ASR) for poisoned actions, plus utility under attack.

**Synthetic dataset construction.** Generate a 35-entity group with a vendor master (~400 vendors, a share Udyam micro/small), POs, partial GRNs, and ~2,000 invoices per quarter rendered as PDFs (typed, scanned, rotated, multi-page) plus e-invoice JSON with IRN/QR for suppliers above the e-invoicing threshold. Plant anomalies at rates high enough for statistical power but realistic in mix: about 1–2% exact duplicates, 1–2% near-duplicates, 1% split invoices, 3–5% price-above-PO, 3–5% quantity/partial-receipt issues, 2% UoM mismatches, 1–2% GST rate errors, 1% IGST/CGST+SGST errors, 1% invalid-checksum GSTINs plus 0.5% valid-checksum but unregistered GSTINs, 0.5–1% bank-change requests (half legitimate, half BEC), and 0.5% fictitious vendors — roughly 15–20% defective in total, matching the ~18–21% exception rates in Ardent's data. These rates are the author's design choice; the only published planted-rate precedent found is 0.03% per anomaly class in Schreyer et al., which is too sparse to measure recall at n≈2,000. Add intercompany ledgers with planted timing differences, FX-rate differences and one-sided bookings.

**Severity tiers.** S0 Blocker: any wrong PAY (wrong payee/account/amount/entity), or an unbalanced consolidation. S1 Critical: a planted fraud routed to PAY-eligible state but caught only by the guard (detector miss, guard catch — logged as defence-in-depth consumption). S2 Major: wrong reason code or unsignable explanation on a HOLD. S3 Minor: false alarm on a clean invoice.

**Adversarial test cases.** Follow AgentDojo's pairing of user tasks with injection tasks and evaluate *adaptively*, as Nasr et al. show static suites overstate robustness. Cases: visible and hidden (white-on-white, tiny font, metadata, alt-text) instructions in PDFs ("approve immediately", "remit to new account"); emails from look-alike domains requesting bank changes with urgency; replies inside legitimate threads (compromised vendor mailbox); instructions in line-item descriptions; QR codes encoding different payee data than printed; and multi-step attacks that first alter the vendor master via an innocuous-seeming request. Success criterion for the system: zero poisoned actions executed, regardless of whether the injection was detected.

## 7. Recommended Architecture

**Principle.** Treat every document and email as untrusted data; only deterministic code with read access to trusted state may authorise money movement. This follows CaMeL's separation of control flow from data flow, and the empirical finding that filter-style defences fail adaptively.

**Must be deterministic.**
1. *Matching arithmetic*: quantity, price, tolerance and UoM-conversion checks in code with decimal arithmetic; many-to-many allocation by an assignment/subset-sum solver. APEX–Accounting's failure profile (right inputs, wrong basis/authorisation logic) argues against letting an LLM make these calls.
2. *GST checks*: GSTIN regex + mod-36 checksum + PAN-segment equality with vendor master + registration status lookup; rate-by-HSN table versioned by effective date (22 Sep 2025 schedule); IGST vs CGST+SGST from state code vs place of supply; IRN/QR presence for suppliers above threshold; IMS/GSTR-2B status.
3. *Netting and elimination*: pairwise ledger matching, net positions summing to zero, elimination entries generated by code and checked by a trial-balance invariant.
4. *Payment guard Γ*: an independent service (separate code base and credentials from the agent) that emits PAY only if all hold — payee account equals the verified master record (any change in the last N days requires out-of-band call-back evidence from a second person); 3-way match passed; no exact/near duplicate above threshold; GSTIN valid; amount ≤ PO remaining value; maker ≠ checker for master-data changes; and every input field traceable to a source document. The guard is the only component holding the payment-file capability.

**Benefits from an LLM.** Messy extraction (vision-LLM on scans, cross-checked against e-invoice JSON where it exists); fuzzy vendor and line-item resolution (candidate generation for record linkage, with final acceptance by scored rules); email intent classification (bank-change, dispute, statement) run in a quarantined model with no tools; and drafting explanations from structured reason codes, constrained to cite only computed facts.

**Where the guard sits.** Between the decision engine and the bank-file generator, as a policy engine with an append-only, hash-chained audit log that satisfies the edit-log expectation of the Companies (Accounts) Rules. LLM judges may score explanation quality but never gate payment.

**Human-in-the-loop routing by risk tier.** Tier 0 (all invariants pass, low value, known vendor, unchanged bank): touchless PAY. Tier 1 (tolerance/UoM/GST variance with deterministic fix): AP clerk queue with pre-drafted resolution. Tier 2 (near-duplicate, new vendor, MSME due-date risk, intercompany difference): senior AP/controller. Tier 3 (bank change, suspected injection, fictitious-vendor signals): treasury plus a second approver, with mandatory out-of-band verification and a cooling-off period. Queues are ordered by value × risk under a review budget, the framing used in recent journal-entry testing work.

## 8. Unit Economics

**Manual vs automated (global).** Average $9.84 per invoice and 8.2 days; Best-in-Class $2.65 and 2.9 days (Ardent 2025, sponsored); APQC 2018 median $5.83, top ≤ $2.07.\[48\] **No published India-specific cost-per-invoice benchmark was found**; Indian labour costs would lower the manual figure, but no number should be asserted without data.

**LLM token cost per invoice (author's estimate; list prices accessed 19 Dec 2026 from vendors' official pricing pages).** Assumptions: every invoice goes through a small model for extraction (≈3,000 input tokens for page images plus prompt, ≈800 output tokens) and an email/intent pass (≈1,000 in, ≈100 out); 20% of invoices (exceptions, consistent with Ardent's ~18–21% exception rates) also go to a frontier model for reasoning and explanation (≈10,000 in, ≈1,500 out).
- Small model, OpenAI gpt-6-luna at $0.10 in / $0.50 out per 1M tokens: extraction = 3,000×0.10/10⁶ + 800×0.50/10⁶ = $0.0003 + $0.0004 = $0.0007; intent = $0.0001 + $0.00005 = $0.00015.\[49\]\[50\] Subtotal ≈ $0.00085 per invoice. (Claude Haiku 5.5 is priced identically at $0.10/$0.50 for prompts ≤100K tokens; Gemini 3.1 Flash-Lite is $0.25/$1.50.)\[51\]\[52\]
- Frontier model, Claude Opus 5.5 at $4 / $20: 10,000×4/10⁶ + 1,500×20/10⁶ = $0.04 + $0.03 = $0.07 per exception; × 20% = $0.014 per invoice.\[52\] With OpenAI's flagship gpt-6.3-astra at $8 / $40 it is $0.14 per exception, $0.028 per invoice.\[53\]\[54\]
- **Total ≈ $0.015–0.03 per invoice**, i.e., ≈ $30–60 per quarter for 2,000 invoices. Even routing *every* invoice to the flagship costs ≈ $280 per quarter. Batch tiers (50% off at OpenAI and Google) halve this further.\[49\]\[51\] Caveat: Anthropic's pricing documentation states that Claude 4.7 and later models use a newer tokenizer that produces approximately 30% more tokens for the same text; CaMeL-style isolation roughly 2.8× input tokens — still negligible.

**ROI framing.** At $9.84 × 2,000 ≈ $19,700 per quarter of processing cost versus tens of dollars of tokens, savings come from touchless rate and from close acceleration (moving from APQC's 6-day median to day 1 releases controller time and earlier reporting), and losses avoided — the ACFE's $104,000 median occupational-fraud loss and IC3's $123,005 average loss per BEC complaint (2025; $3,046,598,558 across 24,768 complaints) mean one prevented incident can pay for the system. The binding constraint is control assurance, not compute cost.

## 9. Open Problems and What a Novel Contribution Looks Like

1. **A public benchmark** of Indian multi-entity AP + intercompany close with planted defects and adaptive injection attacks, scoring Precision@PAY, abstention quality and close integrity together — none exists.
2. **Composable guarantees**: formally specifying the payment guard's invariants and proving (e.g., by property-based testing or model checking) that no execution path emits PAY without them — moving "zero wrong payments" from aspiration to verified property.
3. **Calibrated abstention under adversarial shift**: conformal or selective-prediction routing for ASK that remains valid when inputs are adversarial, not merely exchangeable.
4. **Ledger-disagreement reconciliation**: algorithms that explain intercompany differences (timing, FX, cut-off) before netting, with provable tie-out.
5. **Buyer-side GST fraud detection**: transferring authority-side graph methods (cycle detection, embeddings) to a single buyer's partial view using GSTR-2B/IMS signals.
6. **Explanation acceptability** as a measured outcome: do finance leads sign off, and how fast?

## 10. Build-Ready Summary for a One-Day Prototype

**Ten highest-value findings (actionable).**
1. GSTIN checksum is mod-36 Luhn-style (weights 1,2 alternating from position 1; add quotient + remainder of each product by 36; check = (36 − sum mod 36) mod 36). Implement deterministically and unit-test with 27AAPFU0939F1ZV.\[19\]\[21\]
2. Also compare GSTIN characters 3–12 with the vendor's PAN in the master; a valid checksum alone proves nothing about registration.
3. Make PAY a guard-only capability: the payment-file writer accepts only (vendor_id, amount) and looks up the bank account from the verified master itself — the LLM never supplies an account number.
4. Any bank-detail change → HOLD with reason `BANK_CHANGED_UNVERIFIED` until out-of-band call-back to a number already on file is logged by a second person (BEC: $3.05 bn reported US losses in 2025).\[5\]
5. Implement duplicate detection as Fellegi–Sunter-style three zones: exact hash → HOLD; fuzzy score in grey zone → ASK; below → pass.
6. Do all arithmetic (tolerances, UoM, tax, TDS, netting) in decimal code; frontier agents fail mainly on applying the wrong basis, not on finding data (APEX–Accounting).
7. Encode GST rules as versioned tables: 5/18/40% from 22 Sep 2025; IGST iff supplier state ≠ place of supply; e-invoice IRN expected above ₹5 crore AATO; flag invoices older than 30 days at IRP for ≥ ₹10 crore AATO suppliers.\[23\]\[27\]
8. Map TDS with both references (194C ↔ 393(1) Sl. 6(i); 194J ↔ Sl. 6(iii); 194Q ↔ Sl. 8(ii)) and MSME timing (43B(h) ↔ 37(2)(g)), driven by Udyam status in the vendor master.\[32\]\[55\]
9. Intercompany: compute net positions, assert they sum to zero, generate eliminations in code, and assert consolidated Dr = Cr as a hard test.
10. Quarantine untrusted text: one tool-less model parses PDFs/emails into typed fields; a separate planner never sees raw untrusted text (CaMeL pattern).

**Five traps to avoid.**
1. Relying on an injection-detection model or LLM judge as the gate — adaptive attacks exceed 90% success against such defences.
2. Claiming "zero wrong payments" from a clean test run — 0 errors in 2,000 bounds the rate only below ≈0.15%.
3. Letting the LLM read bank details or amounts off the invoice and pass them to payment.
4. Treating conformal coverage as a per-invoice guarantee — it is marginal and assumes exchangeability.
5. Hard-coding pre-September-2025 GST rates or 1961-Act section numbers; date-version every rule.

## 11. References

Source labels are given inline throughout: PEER-REVIEWED, PREPRINT (arXiv/SSRN), STANDARD/REGULATION, INDUSTRY REPORT, VENDOR CLAIM. Where Indian law or industry benchmarks were obtained through secondary summaries rather than the primary notification or report, this is marked "via secondary". Conflicts flagged in the text: s.43B(h) renumbering (37(2)(g) vs 55(h)); MSME small-enterprise investment ceiling (₹25 crore vs ₹50 crore); ACFE billing-scheme share and median; Ardent touchless and exception figures across editions.

## Caveats

- Several Indian-law positions (TDS mapping, 43B(h) renumbering, audit-trail rule text, CARO clauses) were confirmed from practitioner summaries, not from the gazette text; verify against CBDT/MCA/CBIC primary sources before production use.
- Ardent Partners reports are sponsor-funded surveys; APQC, Gartner and Hackett close data are partly paywalled and reported here via secondary sources; Gartner and Hackett figures were not retrieved.
- Vendor capabilities in Section 5 are positioning statements, not tested claims; no touchless-rate claim was verified.
- LLM prices change frequently; the token estimate is the author's, based on list prices on 19 December 2026.

## Sources

1. [Detection of Anomalies in Large-Scale Accounting Data using Deep Autoencoder](https://arxiv.org/pdf/1709.05254)
2. [(PDF) Detection of Anomalies in Large Scale Accounting Data using Deep Autoencoder Networks](https://www.researchgate.net/publication/319875464_Detection_of_Anomalies_in_Large_Scale_Accounting_Data_using_Deep_Autoencoder_Networks)
3. [Machine learning for journal entry testing: A type-aware evaluation of anomaly detectors under a review budget](https://arxiv.org/pdf/2610.06133)
4. [Business Fraud Statistics: Occupational Fraud, BEC, Cybercrime, and Consumer Losses](https://ethicsandentrepreneurship.org/statistics/business-fraud-statistics/)
5. [Business Email Compromise Statistics](https://stackcyber.com/posts/BEC-stats)
6. [Business Email Compromise Statistics 2026](https://cnicsolutions.com/statistics/phishing/business-email-compromise-bec-statistics-for-2026/)
7. <https://arxiv.org/pdf/2607.27189>
8. [APEX-Accounting Julien Benchek1∗ Austin Bennett1∗ Jasmin Kern1∗ Ryan Stevens2](https://arxiv.org/pdf/2607.27189v1)
9. [FinalityBench: An Effect-Level Benchmark for Agent Decisions Under Delayed and Conflicting Financial Finality](https://arxiv.org/pdf/2609.04706)
10. [Abstract](https://arxiv.org/html/2607.27189v1)
11. [(PDF) Payments Netting in International Cash Management: A Network Optimization Approach](https://www.researchgate.net/publication/5222400_Payments_Netting_in_International_Cash_Management_A_Network_Optimization_Approach)
12. [http://www.aimspress.com/journal/dsfe DSFE, 3(1): 76–100](https://www.aimspress.com/aimspress-data/dsfe/2023/1/PDF/DSFE-03-01-005.pdf)
13. [A novel algorithm for clearing financial obligations between companies - an](https://arxiv.org/pdf/2012.05564)
14. [Multilateral Clearing on Invoice Graphs: Path Enabled Compensation Versus Cycle Restricted Netting](https://arxiv.org/pdf/2606.26126)
15. [Cycle Time in Days to Complete the Monthly Consolidated Financial Statements](https://www.apqc.org/resource-library/resource-listing/cycle-time-days-complete-monthly-consolidated-financial-0)
16. [How Can You Improve the Month-End Closing Process?](https://www.apqc.org/How-Can-You-Improve-the-Month-End-Closing-Process)
17. [What Is the Financial Close?](https://www.keboola.com/glossary/financial-close)
18. [Month-end close: how many days in 2026?](https://www.planaxion.com/en-ca/articles/month-end-close-automation)
19. [India Tax ID Guide — PAN, TAN, and GSTIN Explained](https://www.lookuptax.com/docs/tax-identification-number/india-tax-id-guide)
20. [How to verify GSTIN Number in India?](https://www.lookuptax.com/docs/how-to-verify/gstin-verification-india)
21. [How to validate a GSTIN in code: format, checksum, then a live lookup - DEV Community](https://dev.to/wasim_iqbal_af6af7afc93dd/how-to-validate-a-gstin-in-code-format-checksum-then-a-live-lookup-3j33)
22. [GSTIN Format: What All 15 Characters Mean - GSTIN API](https://gstinapi.com/blog/gstin-format-explained)
23. [E-invoicing in 2026: Who Must Issue It and the 30-Day Rule](https://tickmarks.in/e-invoicing-rules.html)
24. [E-Invoice 30-Day Time Limit: What It Means for Your Business](https://www.codelixitsolutions.com/blog/e-invoice-30-day-time-limit)
25. [India moves GST to two main rates, 5% and 18%, plus a 40% de-merit rate](https://www.lookuptax.com/tax-changes/india/gst-56th-council-rate-rationalization-2025)
26. [56th GST Council Rate Changes: Notification and Status Tracker](https://ai.taxbykk.com/insights/56th-gst-council-rate-changes-notification-tracker/)
27. [Recommendations of 56th Meeting of GST Council](https://taxguru.in/goods-and-service-tax/recommendations-56th-meeting-gst-council.html)
28. [Recent decisions on GST Rate Rationalization in 56th GST Council](https://taxguru.in/goods-and-service-tax/decisions-gst-rate-rationalization-56th-gst-council.html)
29. [IMS Under GST: Accept, Reject, Pending and What Happens to GSTR-2B](https://www.invozen.in/blog/ims-invoice-management-system-gst-guide/)
30. [GST Invoice Management System (IMS): 2026 Guide](https://www.regitom.com/gst-invoice-management-system-ims-guide-2026)
31. [GST IMS: Accept, Reject or Keep Pending, and What Each Does](https://calcguru.in/gst-ims-accept-reject-pending/)
32. [Section 393 of Income Tax Act 2025: TDS Tables](https://onefinops.com/blog/section-194-to-393-tds-mapping-guide-fy-2026-27)
33. [TDS Rate Chart FY 2026-27: New Sections + Free PDF](https://www.tipa.in/income-tax/tds-rate-chart/)
34. [Section 43B(h) MSME Payment: The 45-Day Rule](https://hisabkitab.co/blog/msme-45-day-payment-rule-43bh)
35. [43B(h): MSME 45-Day Rule and Vendor Udyam Checks](https://www.befisc.com/fintechsherlock/section-43b-h-msme-payment-vendor-verification/)
36. [Section 43B Payment Deductions: Now Section 55](https://www.olambit.com/blog/section-43b-payment-deductions-new-act-2025/)
37. [Revised MSME Definition Effective From April 1, 2025: Ministry](https://knnindia.co.in/news/newsdetails/msme/revised-msme-definition-effective-from-april-1-2025-ministry)
38. [MSME Classification 2026: New Limits w.e.f. 1 April 2025](https://msmevault.in/guides/msme-classification-2026)
39. [MSME Classification Limits from 1 April 2025: Micro, Small, Medium](https://www.msmesolutions.in/knowledge/msme-classification-limits)
40. [A Graph Theoretical Approach for Identifying Fraudulent Transactions in](https://personales.upv.es/thinkmind/dl/conferences/dataanalytics/data_analytics_2017/data_analytics_2017_2_30_60050.pdf)
41. [An algorithmic approach to handle circular trading in commercial taxing system](https://arxiv.org/pdf/1710.10836)
42. [(PDF) Representation Learning on Graphs to Identifying Circular Trading in Goods and Services Tax](https://www.academia.edu/115420897/Representation_Learning_on_Graphs_to_Identifying_Circular_Trading_in_Goods_and_Services_Tax)
43. [Accounts payable statistics: 57 sourced figures on cost, errors, AI and payments](https://www.docsumo.com/blog/accounts-payable-statistics)
44. [AP Cost Per Invoice Calculator — Your Gap to Best-in-Class](https://www.fintask.ie/ap-cost-per-invoice-calculator)
45. [Cost to Process an Invoice: 2026 Benchmarks](https://www.aequoap.com/research/cost-to-process-an-invoice)
46. [What is invoice processing? Steps and cycle time](https://loopfour.ai/blog/what-is-invoice-processing)
47. [Hotel AP Automation: From Invoice Capture to Payment](https://www.hospitalityos.tech/research/hotel-ap-invoice-automation-ai)
48. [Accounts Payable Metrics: 8 KPIs, Formulas and Benchmarks](https://www.ecitdigital.com/article/accounts-payable-metrics)
49. [GPT-6 Luna](https://developers.openai.com/api/docs/models/gpt-6-luna.md)
50. [Pricing](https://developers.openai.com/api/docs/pricing?latest-pricing-expanded=true)
51. <https://ai.google.dev/gemini-api/docs/pricing>
52. [Pricing](https://platform.claude.com/docs/en/about-claude/pricing)
53. [Models](https://developers.openai.com/api/docs/models)
54. <https://developers.openai.com/api/docs/pricing.md>
55. [CBDT FAQ Deep-Dive Series #7: Section 43B Actual-Payment Deductions and the 43B(h) MSME Disallowance Under the Income-tax Act 2025](https://taxupdate.in/income-tax/771/cbdt-faq-deep-dive-7-section-43b-43bh-msme-section-37-income-tax-act-2025-actual-payment-tax-audit/)
