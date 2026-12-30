"""Explainable ICP/qualification scoring.

Every point is attributable to a named factor with a human-readable
reason, so a salesperson can see *why* a lead is hot, warm, cold or
disqualified instead of trusting an opaque number.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from .intake import is_valid_email
from .models import Lead, ScoreFactor, ScoreResult

# Illustrative fixed conversion rates for scoring only (not live FX).
USD_RATES = {"USD": 1.0, "EUR": 1.08, "GBP": 1.27, "NGN": 0.00065, "KES": 0.0078, "GHS": 0.08, "ZAR": 0.055}
FIT_INDUSTRIES = {"healthcare", "ecommerce", "agency", "saas", "logistics", "professional services", "real estate", "education"}
NEED_KEYWORDS = ("crm", "follow-up", "follow up", "invoice", "lead", "inbox", "email", "whatsapp",
                 "proposal", "booking", "appointment", "report", "support", "onboarding", "payment")
SOURCE_POINTS = {"referral": 5, "partner": 5, "webinar": 4, "web_form": 3, "website": 3, "ads": 2, "cold_list": 0}
TIER_ROUTING = {
    "hot": ("senior closer: call task + proposal today", 2.0),
    "warm": ("account exec: proposal + standard cadence", 24.0),
    "cold": ("long nurture cadence, no proposal yet", 72.0),
    "disqualify": ("archive with reason, no outreach", None),
}


def budget_in_usd(lead: Lead) -> float | None:
    midpoint = lead.budget.midpoint
    if midpoint is None:
        return None
    return midpoint * USD_RATES.get(lead.budget.currency, 1.0)


def _sla_deadline(start: datetime, sla_hours: float | None) -> datetime | None:
    if sla_hours is None:
        return None
    deadline = start + timedelta(hours=sla_hours)
    # Roll a weekend deadline forward to Monday 09:00 UTC.
    while deadline.weekday() >= 5:
        deadline = (deadline + timedelta(days=1)).replace(hour=9, minute=0, second=0, microsecond=0)
    return deadline


def score_lead(lead: Lead, now: datetime | None = None) -> ScoreResult:
    now = now or lead.received_at or datetime.now(timezone.utc)
    factors: list[ScoreFactor] = []
    disqualifiers: list[str] = []

    if not is_valid_email(lead.email):
        disqualifiers.append("invalid email address")
    if lead.opted_out:
        disqualifiers.append("contact has opted out")
    usd = budget_in_usd(lead)
    if usd is not None and usd < 500:
        disqualifiers.append(f"budget below minimum engagement (~USD {usd:,.0f} < USD 500)")

    # Budget fit (25)
    if usd is None:
        factors.append(ScoreFactor("budget_fit", 3, 25, "budget unknown; needs discovery"))
    elif usd >= 10_000:
        factors.append(ScoreFactor("budget_fit", 25, 25, f"budget ~USD {usd:,.0f} covers scale package"))
    elif usd >= 5_000:
        factors.append(ScoreFactor("budget_fit", 20, 25, f"budget ~USD {usd:,.0f} covers growth package"))
    elif usd >= 2_500:
        factors.append(ScoreFactor("budget_fit", 12, 25, f"budget ~USD {usd:,.0f} covers starter package"))
    elif usd >= 1_000:
        factors.append(ScoreFactor("budget_fit", 5, 25, f"budget ~USD {usd:,.0f} is tight"))
    else:
        factors.append(ScoreFactor("budget_fit", 0, 25, f"budget ~USD {usd:,.0f} below starter package"))

    # Company size (15)
    size = lead.company_size
    if size is None:
        factors.append(ScoreFactor("company_size", 4, 15, "company size unknown"))
    elif 51 <= size <= 500:
        factors.append(ScoreFactor("company_size", 15, 15, f"{size} staff: core ICP band"))
    elif 11 <= size <= 50:
        factors.append(ScoreFactor("company_size", 12, 15, f"{size} staff: good fit"))
    elif size > 500:
        factors.append(ScoreFactor("company_size", 10, 15, f"{size} staff: enterprise, longer cycle"))
    elif size >= 2:
        factors.append(ScoreFactor("company_size", 8, 15, f"{size} staff: small team"))
    else:
        factors.append(ScoreFactor("company_size", 3, 15, "solo operator"))

    # Need / catalogue match (20): 5 points per matched need keyword.
    matched = sorted({kw for need in lead.needs for kw in NEED_KEYWORDS if kw in need.lower()})
    points = min(20, 5 * len(matched))
    factors.append(ScoreFactor("need_match", points, 20,
                               f"matched needs: {', '.join(matched) if matched else 'none stated'}"))

    # Timeline (15)
    days = lead.timeline_days
    if days is None:
        factors.append(ScoreFactor("timeline", 4, 15, "timeline unknown"))
    elif days <= 14:
        factors.append(ScoreFactor("timeline", 15, 15, f"wants to start within {days} days"))
    elif days <= 30:
        factors.append(ScoreFactor("timeline", 12, 15, f"starts within {days} days"))
    elif days <= 90:
        factors.append(ScoreFactor("timeline", 6, 15, f"starts within {days} days"))
    else:
        factors.append(ScoreFactor("timeline", 2, 15, f"starts in {days} days: far out"))

    # Contact completeness (10)
    completeness, bits = 0, []
    if is_valid_email(lead.email):
        completeness += 4; bits.append("email")
    if lead.phone:
        completeness += 3; bits.append("phone")
    if lead.domain:
        completeness += 3; bits.append("company domain")
    factors.append(ScoreFactor("contact_completeness", completeness, 10,
                               f"reachable via: {', '.join(bits) if bits else 'nothing usable'}"))

    # Industry fit (10)
    if lead.industry in FIT_INDUSTRIES:
        factors.append(ScoreFactor("industry_fit", 10, 10, f"{lead.industry} is a served vertical"))
    elif lead.industry:
        factors.append(ScoreFactor("industry_fit", 3, 10, f"{lead.industry} is outside core verticals"))
    else:
        factors.append(ScoreFactor("industry_fit", 3, 10, "industry unknown"))

    # Source quality (5)
    source_points = SOURCE_POINTS.get(lead.source, 2)
    factors.append(ScoreFactor("source_quality", source_points, 5, f"source: {lead.source}"))

    total = round(sum(f.points for f in factors), 1)
    if disqualifiers:
        tier = "disqualify"
    elif total >= 75:
        tier = "hot"
    elif total >= 50:
        tier = "warm"
    else:
        tier = "cold"
    routing, sla_hours = TIER_ROUTING[tier]
    return ScoreResult(
        lead_id=lead.lead_id, total=total, tier=tier, factors=factors,
        disqualifiers=disqualifiers, routing=routing, sla_hours=sla_hours,
        sla_deadline=_sla_deadline(now, sla_hours),
    )
