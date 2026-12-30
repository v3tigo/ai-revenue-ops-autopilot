"""End-to-end orchestration: intake -> dedupe -> score -> proposal
-> cadence -> payment chasing -> forecast, with audit + approvals."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from typing import Any

from .audit import ApprovalQueue, AuditLog, IdempotencyStore, idempotency_key
from .cadence import build_cadence
from .dedupe import DedupeDecision, check_duplicate
from .forecast import Forecast, forecast
from .intake import normalise_lead
from .models import CadenceTouch, Deal, Invoice, Lead, Proposal, ScoreResult
from .payments import Reminder, reminder_for
from .proposal import build_proposal
from .scoring import score_lead


@dataclass
class LeadOutcome:
    lead: Lead
    dedupe: DedupeDecision
    score: ScoreResult | None = None
    proposal: Proposal | None = None
    cadence: list[CadenceTouch] = field(default_factory=list)
    cadence_stop_reason: str | None = None
    duplicate_submission: bool = False


@dataclass
class PipelineReport:
    outcomes: list[LeadOutcome]
    reminders: list[Reminder]
    forecast: Forecast
    approvals: ApprovalQueue
    audit: AuditLog


def run_pipeline(
    raw_leads: list[dict[str, Any]],
    catalogue: dict[str, Any] | None = None,
    invoices: list[Invoice] | None = None,
    now: datetime | None = None,
    today: date | None = None,
) -> PipelineReport:
    now = now or datetime.now(timezone.utc)
    today = today or now.date()
    audit, approvals, idempotency = AuditLog(), ApprovalQueue(), IdempotencyStore()
    accepted: list[Lead] = []
    outcomes: list[LeadOutcome] = []
    deals: list[Deal] = []

    for index, raw in enumerate(raw_leads):
        key = idempotency_key("lead-intake", raw)
        lead, was_duplicate = idempotency.process_once(
            key, lambda raw=raw, index=index: normalise_lead(raw, index))
        if was_duplicate:
            audit.record("intake", lead.lead_id, "ignored_duplicate_submission",
                         "idempotency key already processed", key)
            outcomes.append(LeadOutcome(lead, DedupeDecision(
                "merge", lead.lead_id, "duplicate submission (same idempotency key)", 1.0),
                duplicate_submission=True))
            continue
        audit.record("intake", lead.lead_id, "normalised",
                     "; ".join(lead.validation_errors) or "validation passed", key)

        dedupe = check_duplicate(lead, accepted)
        audit.record("dedupe", lead.lead_id, dedupe.decision, dedupe.reason, key)
        if dedupe.decision == "merge":
            outcomes.append(LeadOutcome(lead, dedupe))
            continue
        if dedupe.decision == "review":
            approvals.add("possible_duplicate", lead.lead_id, dedupe.reason,
                          {"matched_lead_id": dedupe.matched_lead_id})
        accepted.append(lead)

        score = score_lead(lead, now=lead.received_at or now)
        audit.record("scoring", lead.lead_id, score.tier,
                     f"score {score.total:g}/100; " + (
                         "; ".join(score.disqualifiers) or score.routing), key)

        proposal = None
        if score.tier in {"hot", "warm"}:
            proposal = build_proposal(lead, catalogue, today=today)
            audit.record("proposal", lead.lead_id, proposal.status,
                         proposal.approval_reason, key)
            if proposal.status != "auto_approved":
                approvals.add("discount", lead.lead_id, proposal.approval_reason,
                              {"proposal_id": proposal.proposal_id, "total": proposal.total})

        cadence, stop = build_cadence(lead, proposal, start=lead.received_at or now, tier=score.tier)
        audit.record("cadence", lead.lead_id,
                     "stopped" if stop else f"{len(cadence)} draft touches scheduled",
                     stop or "drafts only; nothing sent", key)

        if score.tier != "disqualify":
            stage = "proposal" if proposal else "new"
            deals.append(Deal(
                deal_id=f"deal-{lead.lead_id}", company=lead.company or lead.name,
                amount=proposal.total if proposal else 0.0, stage=stage,
                days_in_stage=int(raw.get("days_in_stage") or 0),
                tier=score.tier, has_proposal=proposal is not None,
            ))
        outcomes.append(LeadOutcome(lead, dedupe, score, proposal, cadence, stop))

    reminders = [r for inv in (invoices or []) if (r := reminder_for(inv, today)) is not None]
    for reminder in reminders:
        audit.record("payment_chasing", reminder.invoice_id, reminder.level,
                     reminder.reason or reminder.action)
    report_forecast = forecast(deals)
    audit.record("forecast", "pipeline", "computed",
                 f"weighted pipeline USD {report_forecast.weighted_pipeline:,.2f}, "
                 f"{report_forecast.stale_count} stale deal(s)")
    return PipelineReport(outcomes, reminders, report_forecast, approvals, audit)
