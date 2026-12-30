# AI Revenue Ops Autopilot

An end-to-end revenue-operations automation engine: **lead intake → deduplication → explainable qualification → proposal → follow-up cadence → payment chasing → pipeline forecast**, with guardrails and a human-approval queue at every point where money or customer contact is involved.

> **Status: working prototype on sample data.** This is a portfolio project by [Daniel Kienabere-Kalada (v3tigo)](https://github.com/v3tigo), a final-year MBBS student and AI automation builder. It is not a deployed client system, it sends nothing, and it makes no client-results or ROI claims. Every number in the demo comes from the fictional sample leads in `examples/`. Currency conversion rates used for scoring are illustrative fixed values, not live FX.

## The problem

Small sales teams lose revenue in the gaps between tools: a form submission sits unread, the same company enquires twice and gets two reps, a discount is promised with no approval, follow-ups stop after one email (or worse, continue after the prospect replied or opted out), invoices age quietly, and nobody can say what the pipeline is actually worth. Each gap is small; together they are the difference between a pipeline and a pile of leads.

This project models the whole chain as one deterministic, testable engine, so every decision — score, tier, discount, next touch, reminder, forecast — is explainable and auditable before any of it is wired to a real CRM.

## Architecture

```mermaid
flowchart TD
    A[Webhook / form JSON] --> B[Intake: validate + normalise<br/>email, phone, domain, budget]
    B --> C{Idempotency key<br/>already seen?}
    C -- yes --> C1[Ignore duplicate submission<br/>+ audit entry]
    C -- no --> D[Dedupe: exact email/phone merge<br/>fuzzy company/name → review]
    D -- merge --> D1[Merge into existing lead]
    D -- review --> Q[Human-approval queue]
    D -- new --> E[Explainable ICP scoring<br/>7 named factors, tiers + SLA]
    E -- disqualify --> E1[Archive with reason<br/>no outreach]
    E -- hot / warm --> F[Proposal builder<br/>catalogue + add-ons]
    F --> G{Discount guardrail}
    G -- "≤10%" --> G1[Auto-approved]
    G -- "10–25%" --> Q
    G -- ">25% hard cap" --> G2[Rejected, no discount applied<br/>+ queued for visibility]
    E -- cold --> H[Nurture cadence drafts]
    G1 --> H2[Follow-up cadence drafts<br/>business days, quiet hours, timezone]
    H2 --> S{Reply / opt-out /<br/>meeting booked?}
    S -- yes --> S1[Cadence stops immediately]
    S -- no --> T[Draft touches for human to send]
    I[Open invoices] --> J[Payment-chasing ladder<br/>late-fee rule, pause on dispute]
    F --> K[Stage-weighted forecast<br/>stale deals + next best action]
    B -.-> L[(Append-only audit log<br/>every decision)]
    E -.-> L
    F -.-> L
    J -.-> L
```

## Features

- **Intake & normalisation** — validates webhook/form JSON; normalises email, phone (`0803 123 4567` → `+2348031234567`), company domain, and budgets including ranges and currency symbols (`$6k-$9k`, `₦6,500,000`, `USD 12,000`, `£4k`).
- **Deduplication** — exact email/phone matches merge automatically; fuzzy company/name matches (difflib) go to human review with similarity scores and a stated reason, never a silent merge.
- **Explainable qualification** — 100 points across 7 named factors (budget fit, company size, need match, timeline, contact completeness, industry fit, source quality). Every point carries a reason. Tiers (hot/warm/cold/disqualify) map to routing and an SLA deadline; opt-outs, invalid emails and below-minimum budgets disqualify outright.
- **Proposal builder** — package catalogue with pricing rules, scope line items derived from the lead's stated needs, validity date, rendered Markdown. Discount guardrails: ≤10% auto-approves, 10–25% needs a human, above the 25% hard cap is rejected and queued.
- **Follow-up cadence engine** — 6-touch multi-channel sequence (email / WhatsApp / call task) with merge-field draft templates. Stops on reply, opt-out or booked meeting; skips weekends; never schedules in 21:00–08:00 quiet hours in the lead's timezone. **Drafts only — it sends nothing.**
- **Payment chasing** — reminder escalation ladder from −3 days to +30 days, a late-fee rule (1.5%/30 days after a 7-day grace, capped at 10%), and pause-on-dispute.
- **Pipeline forecast** — stage-weighted expected revenue, stale-deal detection per stage, and a next-best-action per deal.
- **Guardrails throughout** — idempotency keys so a retried webhook is processed once, an append-only audit log of every decision, and a human-approval queue for anything above the limits.
- **Optional LLM hook (stub)** — `revenue_ops/llm_hook.py` defines the interface where an LLM could personalise drafts in a real deployment. The deterministic fallback is the default; there are no API keys and no faked LLM calls.

## Quickstart

Python 3.11+, standard library only, no installs, runs offline.

```bash
git clone https://github.com/v3tigo/ai-revenue-ops-autopilot.git
cd ai-revenue-ops-autopilot

# End-to-end demo on the sample leads
python -m revenue_ops demo

# Machine-readable output
python -m revenue_ops demo --json

# Your own leads / catalogue
python -m revenue_ops demo --leads examples/leads.json --catalogue examples/catalogue.json

# Tests (29 unit tests)
python -m unittest discover -s tests -v
```

## Sample demo output

Real output from `python -m revenue_ops demo` on the fictional sample data (trimmed):

```text
========================================================================
AI REVENUE OPS AUTOPILOT - demo run (prototype, sample data)
Drafts and decisions only: this engine sends nothing.
========================================================================

--- lead-001: Adaeze Okafor @ BrightClinic Ltd ---
contact: adaeze@brightclinic.ng | +2348031234567 | domain: brightclinic.ng
budget: '$6k-$9k' -> USD 6000.0..9000.0
dedupe: new - no exact or fuzzy match found
score: 95/100 -> HOT | routing: senior closer: call task + proposal today
SLA deadline: 2026-01-05T10:15:00+01:00
  [budget_fit] 20/25 - budget ~USD 7,500 covers growth package
  [company_size] 15/15 - 85 staff: core ICP band
  [need_match] 20/20 - matched needs: crm, follow-up, inbox, invoice, payment, whatsapp
  [timeline] 15/15 - wants to start within 10 days
  [contact_completeness] 10/10 - reachable via: email, phone, company domain
  [industry_fit] 10/10 - healthcare is a served vertical
  [source_quality] 5/5 - source: referral
proposal: Growth Automation | subtotal USD 6,750.00 | discount 5% | total USD 6,412.50 | auto_approved | valid until 2026-01-19
cadence (drafts only, nothing sent):
  step 1 email     Mon 2026-01-05 09:30 WAT - Your automation proposal, Adaeze
  step 2 whatsapp  Wed 2026-01-07 09:30 WAT - Hi Adaeze, quick nudge on the BrightClinic Ltd proposal (USD
  step 3 email     Mon 2026-01-12 09:30 WAT - Where BrightClinic Ltd is likely losing follow-ups
  step 4 call_task Wed 2026-01-14 09:30 WAT - Call Adaeze at BrightClinic Ltd
  step 5 email     Mon 2026-01-19 09:30 WAT - Proposal expires 2026-01-19
  step 6 whatsapp  Mon 2026-01-26 09:30 WAT - Hi Adaeze, closing the loop on BrightClinic Ltd. If timing i

... (duplicate merged, fuzzy match queued for review, 18% discount held
     for approval, 30% discount rejected at the hard cap, replied lead's
     cadence stopped, opted-out lead disqualified) ...

PAYMENT CHASING
  INV-1001: final_notice | 16d overdue | late fee 20.25 | amount due 4,520.25 | Final notice before service pause is considered.
  INV-1002: friendly_reminder | -2d overdue | late fee 0.00 | amount due 1,800.00 | Heads-up that the invoice falls due in 3 days.
  INV-1003: paused_dispute | 0d overdue | late fee 0.00 | amount due 9,500.00 | Chasing paused while the dispute is resolved.

PIPELINE FORECAST (stage-weighted)
  BrightClinic Ltd: proposal | USD 6,412.50 x 50% = USD 3,206.25 | next: follow cadence; check proposal was opened
  Swift Logistics: proposal | USD 2,419.00 x 50% = USD 1,209.50 STALE | next: call: proposal stale, ask about blockers
  Bright Clinics Limited: proposal | USD 4,500.00 x 50% = USD 2,250.00 | next: follow cadence; check proposal was opened
  Musa Ventures: new | USD 0.00 x 10% = USD 0.00 | next: qualify: confirm budget, timeline and decision maker
  ShopNova: proposal | USD 11,100.00 x 50% = USD 5,550.00 | next: follow cadence; check proposal was opened
  open pipeline: USD 24,431.50 | weighted: USD 12,215.75 | stale deals: 1

HUMAN-APPROVAL QUEUE
  approval-001 [discount] lead-002: discount 18% exceeds 10% auto-approve limit
  approval-002 [possible_duplicate] lead-004: fuzzy match: company similarity 0.92, name similarity 1.00, same domain: True
  approval-003 [discount] lead-006: discount 30% exceeds 25% hard cap; no discount applied

Audit log: 38 append-only entries recorded.
```

## How this maps to a real deployment

The engine is the decision layer; the tools around it are interchangeable:

| Layer | This prototype | Production options |
|---|---|---|
| Trigger / orchestration | CLI demo | **n8n** (see `n8n/workflow.json`), Make, or Zapier webhook → engine → actions |
| CRM / pipeline | In-memory deals | HubSpot, Pipedrive, or Google Sheets for a lightweight start |
| Sending | Drafts only, nothing sent | Gmail/Outlook, WhatsApp Business API — after human approval |
| Payments | Sample invoices + ladder | Stripe or Paystack invoice webhooks feeding the chasing ladder |
| Approvals | In-memory queue | Slack approval messages with approve/reject buttons |
| Audit | In-memory append-only log | Postgres/Sheets append-only table |
| AI drafting | Deterministic templates + LLM hook stub | LLM personalisation behind the same guardrails |

`n8n/workflow.json` is an importable workflow (Webhook → normalise/score → validation error branch → discount-guardrail branch → Slack human approval → CRM upsert → cadence draft tasks, plus a daily payment-chasing schedule). All credentials in it are placeholders (`REPLACE_ME`).

## Guardrails & human-in-the-loop

- Nothing is ever sent by this engine; cadence touches and reminders are drafts/tasks.
- Discounts above 10% cannot proceed without a human; above 25% they are rejected outright.
- Fuzzy duplicates are reviewed by a human, not merged silently.
- Opt-out, reply and meeting-booked stop all follow-up immediately.
- Quiet hours (21:00–08:00 lead-local) and weekends are never scheduled into.
- Disputed invoices pause chasing; paid invoices are silent.
- Idempotency keys make webhook retries safe; every decision lands in the audit log with its reason.

## Project layout

```text
revenue_ops/
  intake.py     validation + normalisation (email/phone/domain/budget)
  dedupe.py     exact + fuzzy duplicate detection
  scoring.py    explainable ICP scoring, tiers, routing, SLA
  proposal.py   catalogue, pricing rules, discount guardrails
  cadence.py    follow-up sequence, stop conditions, quiet hours
  payments.py   reminder ladder, late-fee rule, pause-on-dispute
  forecast.py   stage-weighted forecast, stale deals, next action
  audit.py      audit log, idempotency, approval queue
  pipeline.py   end-to-end orchestration
  llm_hook.py   optional LLM personalisation interface (stub)
  cli.py        `python -m revenue_ops demo`
examples/       sample leads, invoices, catalogue config
n8n/            importable workflow (placeholder credentials)
tests/          29 unittest tests
```

## Roadmap

- [ ] HTTP service wrapper so n8n/Make can call the engine directly
- [ ] HubSpot/Pipedrive adapters behind the CRM interface
- [ ] Persistent audit log + approval queue (SQLite/Postgres)
- [ ] Reply/opt-out webhook listeners that stop cadences in real time
- [ ] Stripe/Paystack invoice sync for the chasing ladder
- [ ] LLM draft personalisation behind the existing hook, with approval retained

## Licence

MIT — see [LICENSE](LICENSE).
