"""Pipeline forecast, stale-deal detection and next-best-action."""

from __future__ import annotations

from dataclasses import dataclass

from .models import Deal

STAGE_PROBABILITY = {
    "new": 0.10, "qualified": 0.25, "proposal": 0.50,
    "negotiation": 0.75, "won": 1.00, "lost": 0.00,
}
STALE_AFTER_DAYS = {"new": 3, "qualified": 7, "proposal": 7, "negotiation": 10}


@dataclass
class ForecastLine:
    deal_id: str
    company: str
    stage: str
    amount: float
    probability: float
    weighted: float
    stale: bool
    next_action: str


@dataclass
class Forecast:
    lines: list[ForecastLine]
    total_pipeline: float
    weighted_pipeline: float
    stale_count: int


def is_stale(deal: Deal) -> bool:
    threshold = STALE_AFTER_DAYS.get(deal.stage)
    return threshold is not None and deal.days_in_stage > threshold


def next_best_action(deal: Deal) -> str:
    if deal.stage in {"won", "lost"}:
        return "none: deal closed"
    if deal.overdue_invoice:
        return "chase overdue invoice before further selling"
    if deal.tier == "hot" and not deal.has_proposal:
        return "send proposal today (hot lead, SLA clock running)"
    if is_stale(deal) and deal.stage == "proposal":
        return "call: proposal stale, ask about blockers"
    if is_stale(deal):
        return f"re-engage: {deal.days_in_stage} days in {deal.stage}"
    if deal.stage == "negotiation":
        return "confirm decision date and sign-off owner"
    if deal.stage == "proposal":
        return "follow cadence; check proposal was opened"
    if deal.stage == "qualified":
        return "build and send proposal"
    return "qualify: confirm budget, timeline and decision maker"


def forecast(deals: list[Deal]) -> Forecast:
    lines: list[ForecastLine] = []
    for deal in deals:
        probability = STAGE_PROBABILITY.get(deal.stage, 0.0)
        lines.append(ForecastLine(
            deal_id=deal.deal_id, company=deal.company, stage=deal.stage,
            amount=deal.amount, probability=probability,
            weighted=round(deal.amount * probability, 2),
            stale=is_stale(deal), next_action=next_best_action(deal),
        ))
    open_lines = [l for l in lines if l.stage not in {"won", "lost"}]
    return Forecast(
        lines=lines,
        total_pipeline=round(sum(l.amount for l in open_lines), 2),
        weighted_pipeline=round(sum(l.weighted for l in open_lines), 2),
        stale_count=sum(1 for l in lines if l.stale),
    )
