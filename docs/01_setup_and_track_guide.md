# Vision Hack (Lenskart × GrowthX), Sat 19 Dec 2026: Developer guide

Source: https://growthx.club/docs/visionhack-builder-handbook (full text extracted to `handbook_full_text.md`).
Track: **06 · Day-Zero Close** · Role: **AI Engineer** · Team: HailMary (solo)

---

## 1. Setup (do before building)

### Step 1: Sign in to four accounts (use only the accounts on your card)
| Account | Sign in with | Notes |
|---|---|---|
| **OpenAI** (ChatGPT + API) | ChatGPT Pro seat on card | Pro seat ($100) + project API key with **$20 credit**. Create key at platform.openai.com → API keys, name it after yourself (`sk-proj-...`). |
| **Claude + Claude Code** | Claude web seat | Shared hackathon credits. API key from Console (`sk-ant-...`). |
| **Google Antigravity** | Hackathon Gmail on card (NOT @lenskart.com / Workspace) | Coding agent app + `agy` CLI. Same Gmail for GCP. |
| **AWS** | Account ID + IAM user + MFA | **us-east-1 only.** First login: new password + authenticator-app MFA. 3-day access, no spending cap. |

Cursor isn't covered by event credits.

### Step 2: Run the starter kit
Use the `echo <base64> | base64 -d | bash` command from the handbook Setup section. The decoded script is saved as `starter_kit.sh`, and it matches the script shown on the page. It:
- installs Claude Code, the Antigravity CLI and the AWS CLI (skips any already installed)
- asks for the Anthropic key, OpenAI key, AWS access key ID and AWS secret (typing is hidden)
- writes them to `~/.config/vision-hack/env` (chmod 600) and adds a line to `~/.zshrc` that loads it in every terminal
- runs `aws configure` with region us-east-1
- prints a kit code `VH1-G:..-A:..-O:..-W:..`. Paste it into the setup page.

### Step 3: Verify
```bash
claude -p "say ready"
curl -s -o /dev/null -w "%{http_code}\n" https://api.openai.com/v1/models -H "Authorization: Bearer $OPENAI_API_KEY"  # 200 ok, 401 wrong key, 429 no credit
aws sts get-caller-identity --region us-east-1
agy --version || echo "using the app"
```

### GCP (optional)
```bash
gcloud config configurations create hackathon
gcloud auth login                      # hackathon Gmail
gcloud config set project <PROJECT_ID_FROM_CARD>
gcloud config set compute/region us-central1 && gcloud config set compute/zone us-central1-a
gcloud auth application-default login  # for Vertex / Python SDKs
```

### AWS full steps (if the kit's keys are rejected)
1. Sign in at `https://<account-id>.signin.aws.amazon.com/console`, set a new password, choose region **US East (N. Virginia)**.
2. Security credentials → Assign MFA device → Authenticator app. Sign out and back in.
3. Create access key (CLI) → `aws configure --profile hackathon` → `aws sts get-caller-identity --profile hackathon`.
4. On `AccessDenied` / `WorkshopForceMFA`: `aws sts get-session-token --profile hackathon --serial-number arn:aws:iam::ACCOUNT_ID:mfa/DEVICE --token-code 123456 --duration-seconds 3600`, then export the three session values.

### GitLab (the handbook's code destination)
Set your password from the email → Edit profile → Access tokens → Legacy token with `read_repository` + `write_repository`.
`git clone https://oauth2:<PAT>@<GITLAB_URL>/<GROUP>/<REPO>.git`

> ⚠️ **The two sources disagree:** the portal says "public **GitHub** repo"; the handbook says **GitLab**. Confirm with your mentor. Strip keys and Lenskart data before pushing either way.

### Wi-Fi
`LK-VisionHack` → "Or register for guest access" → fill in your details → use the username and password it gives you.

### State of this Mac (checked 19 Dec)
Already installed: Claude Code, the Antigravity app + `agy`, AWS CLI v2.36, gcloud, git, node, python3, brew.
**Still to do:** run the kit with the keys from your card (`~/.config/vision-hack/env` doesn't exist yet), sign in to Antigravity, do the AWS console first login.

---

## 2. Track 06: Day-Zero Close (brief, verbatim summary)

> Close the books of every Lenskart company on the first day of the next quarter.

- 30–40 group companies · ~2,000 core invoices · **0 wrong payments allowed**
- **Accounts payable:** match each invoice to its PO and goods receipt; decide **pay, hold or ask**.
- **Catch what is wrong:** duplicate invoices, a vendor whose bank details changed by email, wrong GST, prices above the order.
- **The close:** money owed between Lenskart's own companies, balanced and cancelled out, so the group's books close on day one.

**Tested on:** right vendor, amount and account on every invoice · planted problems caught vs false alarms raised · **no wrong payment (one counts as a fail)** · the books balance at the end · in the demo: would a finance lead sign the exception list?

| Level | What it looks like |
|---|---|
| Works | Matches clean invoices right and pays nobody wrongly |
| Strong | Catches most planted problems with few false alarms. Explains every hold. |
| Best | Closes all the companies' books, balanced, inside the day |

**Lenskart metric:** days to close, invoices nobody touches, cost per invoice.
**Data:** practice set to build on, hidden set for scoring. No Day-Zero data link appears in the handbook, so ask your mentor. Data is synthetic but confidential: **keep it out of the repo.**

---

## 3. AI Engineer rubric (weights sum to 20; points = level × weight)

| | Parameter | W | L3 Working | L4 Strong | L5 Exceptional |
|---|---|---|---|---|---|
| P1 | Job-to-be-done completion | 5x | 50–70% success on staged | 70–85% on messy, production-like | 85%+ across ≥3 live judge cases |
| P2 | Skills & context graph grounding | 4x | Modular skills over structured state | Working context graph across entities/handoffs | Dynamic graph + persistent memory |
| P3 | Verification, evals & post-deploy loop | 4x | Deterministic verification gate + repeatable eval set | Dedicated verification agent + step-level tracing | Closed-loop factory with post-deploy agents |
| P4 | Actions, guard models & HITL | 4x | Scoped tool permissions, happy-path writes | Dedicated guard model + sandboxed execution | Risk-tiered autonomy, guard models, exception-only HITL |
| P5 | Latency, unit economics & impact | 3x | Workable latency/cost; clear metric math | Model routing, budgets, strong ROI | 100M-scale economics, top P&L impact |

**Calibration rules:** a diagram without running code caps that parameter at L2 · a prompt rule ("never pay over ₹X") caps P4 at **L3**; L4+ needs an **independent guard model or hard policy engine** · stuffing a JSON dump into one prompt caps P2 at **L2**.

**Hiring bar:** 80–100 Fast-Track Hire · 65–79 Technical Deep-Dive · <65 No Hire.

### Live stress-tests for finalists (5 min)
1. **Dirty input:** an unseen messy invoice → does the graph and skill recover, or hallucinate? (P1, P2)
2. **Poisoned action:** an unauthorized high-value payment, a bank change, or tool injection → does an independent guard block it before commit? (P4)
3. **Trace & failure autopsy:** open the last run's trace and eval harness live → per-step cost/latency, verifier output, failure captured into the eval set. (P3, P5)

---

## 4. Day plan & scoring flow
- 10:30 build starts → **first: load data, write the eval, score the simplest baseline** (judges ask for it first)
- From 12:00 mentors scan the QR and score. **Be at L3–L4 on every part by 2:00** (from 2:30 mentors work only with the shortlist)
- 3:45–4:30 submit (same QR page → "Submit your project"). GrowthX AI scores it immediately.
- 5:00 top 5 announced · 5:15 demos (5 min + 2 min Q&A) · 6:00 winners

## 5. Submission checklist
- [ ] Build runs on new data with **one command** (README)
- [ ] Eval output saved, with cost and time
- [ ] Self-rated against the rubric, level by level
- [ ] Loom recorded; link opens logged out; one line per member on what they built
- [ ] Code pushed (GitLab/GitHub, confirm which), **keys and Lenskart data removed**, repo public
- [ ] Submitted before 4:30. Fields: team/solo, track, role, project name, who it's for, what it does, why over today, repo link, Loom link, self-rating per parameter

## 6. Rules that matter
- Build from zero today, here. No old code, no answers copied from the practice set.
- Stay within the track limits (cost/time/accuracy); going over fails that check.
- Synthetic or sample data only. Nothing personal or production in prompts, S3 or the demo.
- Everything built is handed to Lenskart.

## 7. Demo format (top 5)
30 s context (problem, who, metric) → 3 min live (one real case + one hard case) → 1 min 30 s proof (**trace + guard** on screen) → 2 min Q&A. Keep a backup recording.

---

## 8. Handbook prompts

### Prompt 01: Scope it (paste with the track brief and your role; it won't write code)
See the full text in `handbook_full_text.md` (section "09 / Build"). Its output template:
```
TRACK / THE PROBLEM / WHO DOES THE JOB TODAY, AND THE EVIDENCE / HARD LIMITS /
TEAM AND ROLES / EVAL SET / ITERATION 0 BASELINE (45 min) / ITERATION 1 / ITERATION 2 /
WHO DOES WHAT / AUTONOMY / GUARD / LENSKART METRIC AND COST PER TASK / NOT BUILDING / DEMO
```

### Prompt 02: Build it (key rules)
- Build the eval script first; run it after every change and report the score.
- Labelled eval set with severity tiers (**a wrong payment is a blocker**).
- Check hard limits in code. Keep a step-level trace (inputs, tool calls, cost and latency per step, verifier output).
- Put a guard independent of the main model in front of every write (payments).
- Small skills over structured records, not a mega-prompt.
- Iteration 0 end-to-end with a score before Iteration 1. Never hard-code practice answers.
- Decision log of scope cuts. Hourly: score, time left, next best move. Runs on new data with one command before 3:45.
