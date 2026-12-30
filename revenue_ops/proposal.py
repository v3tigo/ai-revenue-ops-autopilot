"""Proposal builder with a package catalogue and discount guardrails.

Guardrails: discounts up to 10% auto-approve, above 10% up to the 25%
hard cap need a human, and anything above the cap is rejected outright
(and queued so a human sees the request rather than it vanishing).
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from .models import Lead, LineItem, Proposal
from .scoring import budget_in_usd

AUTO_APPROVE_MAX_PCT = 10.0
HARD_CAP_PCT = 25.0
VALIDITY_DAYS = 14

DEFAULT_CATALOGUE: dict[str, Any] = {
    "currency": "USD",
    "packages": [
        {"name": "Starter Automation", "base_price": 1800,
         "includes": ["Lead intake + CRM sync", "Follow-up cadence (email)", "Basic reporting dashboard"]},
        {"name": "Growth Automation", "base_price": 4500,
         "includes": ["Everything in Starter", "AI inbox triage + draft replies",
                      "Proposal + invoice automation", "WhatsApp follow-up"]},
        {"name": "Scale Revenue Ops", "base_price": 9500,
         "includes": ["Everything in Growth", "Multi-pipeline forecast + stale-deal alerts",
                      "Payment chasing + escalation ladder", "Approval queues + audit log"]},
    ],
    "add_ons": [
        {"keyword": "whatsapp", "description": "WhatsApp follow-up channel", "price": 600},
        {"keyword": "invoice", "description": "Invoice + payment-chasing automation", "price": 750},
        {"keyword": "payment", "description": "Invoice + payment-chasing automation", "price": 750},
        {"keyword": "inbox", "description": "AI inbox triage with human-approved drafts", "price": 900},
        {"keyword": "booking", "description": "Booking/appointment automation", "price": 650},
        {"keyword": "appointment", "description": "Booking/appointment automation", "price": 650},
        {"keyword": "report", "description": "Weekly revenue reporting pack", "price": 500},
        {"keyword": "onboarding", "description": "Client onboarding workflow", "price": 700},
    ],
}


def select_package(lead: Lead, catalogue: dict[str, Any]) -> dict[str, Any]:
    """Pick the largest package the stated budget can cover (else smallest)."""
    packages = sorted(catalogue["packages"], key=lambda p: p["base_price"])
    usd = budget_in_usd(lead)
    if usd is None:
        return packages[len(packages) // 2]
    affordable = [p for p in packages if p["base_price"] <= usd]
    return affordable[-1] if affordable else packages[0]


def build_proposal(
    lead: Lead,
    catalogue: dict[str, Any] | None = None,
    today: date | None = None,
    discount_pct: float | None = None,
) -> Proposal:
    catalogue = catalogue or DEFAULT_CATALOGUE
    today = today or date.today()
    package = select_package(lead, catalogue)
    items = [LineItem(f"{package['name']} package", 1, float(package["base_price"]))]
    items += [LineItem(f"  included: {inc}", 1, 0.0) for inc in package.get("includes", [])]
    seen_addons: set[str] = set()
    needs_text = " ".join(lead.needs).lower()
    for add_on in catalogue.get("add_ons", []):
        if add_on["keyword"] in needs_text and add_on["description"] not in seen_addons:
            # Skip add-ons already bundled in the chosen package name tier.
            if package["name"].startswith("Scale") and "payment" in add_on["description"].lower():
                continue
            seen_addons.add(add_on["description"])
            items.append(LineItem(add_on["description"], 1, float(add_on["price"])))
    subtotal = round(sum(i.total for i in items), 2)
    pct = float(lead.discount_pct_requested if discount_pct is None else discount_pct)
    if pct <= AUTO_APPROVE_MAX_PCT:
        status, reason = "auto_approved", f"discount {pct:g}% within {AUTO_APPROVE_MAX_PCT:g}% auto-approve limit"
        applied = pct
    elif pct <= HARD_CAP_PCT:
        status = "pending_human_approval"
        reason = f"discount {pct:g}% exceeds {AUTO_APPROVE_MAX_PCT:g}% auto-approve limit"
        applied = pct
    else:
        status = "rejected_discount_over_cap"
        reason = f"discount {pct:g}% exceeds {HARD_CAP_PCT:g}% hard cap; no discount applied"
        applied = 0.0
    discount_amount = round(subtotal * applied / 100, 2)
    return Proposal(
        proposal_id=f"PROP-{lead.lead_id.upper()}",
        lead_id=lead.lead_id,
        company=lead.company or lead.name,
        package_name=package["name"],
        currency=catalogue.get("currency", "USD"),
        line_items=items,
        subtotal=subtotal,
        discount_pct=applied,
        discount_amount=discount_amount,
        total=round(subtotal - discount_amount, 2),
        status=status,
        valid_until=today + timedelta(days=VALIDITY_DAYS),
        approval_reason=reason,
    )
