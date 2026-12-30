"""Payment chasing: reminder escalation ladder with pause-on-dispute."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from .models import Invoice

GRACE_DAYS = 7
LATE_FEE_MONTHLY_PCT = 1.5
LATE_FEE_CAP_PCT = 10.0

# (days relative to due date, level, tone/action)
LADDER: list[tuple[int, str, str]] = [
    (-3, "friendly_reminder", "Heads-up that the invoice falls due in 3 days."),
    (0, "due_today", "Invoice due today; include payment link."),
    (3, "overdue_nudge", "Polite overdue nudge; ask if anything blocks payment."),
    (7, "escalation", "Escalate to finance contact; late-fee rule now applies."),
    (14, "final_notice", "Final notice before service pause is considered."),
    (30, "collections_review", "Human review: collections / service-pause decision."),
]


@dataclass
class Reminder:
    invoice_id: str
    level: str
    days_overdue: int
    action: str
    late_fee: float
    amount_due: float
    paused: bool = False
    reason: str = ""


def late_fee(invoice: Invoice, today: date) -> float:
    """1.5% per 30 days after a 7-day grace period, capped at 10%."""
    if invoice.due_date is None or invoice.status != "open":
        return 0.0
    days_overdue = (today - invoice.due_date).days
    billable = days_overdue - GRACE_DAYS
    if billable <= 0:
        return 0.0
    pct = min(LATE_FEE_CAP_PCT, LATE_FEE_MONTHLY_PCT * billable / 30)
    return round(invoice.amount * pct / 100, 2)


def reminder_for(invoice: Invoice, today: date) -> Reminder | None:
    """The single next reminder due for an invoice today, or ``None``."""
    if invoice.status == "paid":
        return None
    if invoice.status == "disputed":
        return Reminder(invoice.invoice_id, "paused_dispute", 0,
                        "Chasing paused while the dispute is resolved.",
                        0.0, invoice.amount, paused=True,
                        reason="pause-on-dispute guardrail")
    if invoice.due_date is None:
        return None
    days_overdue = (today - invoice.due_date).days
    applicable = [rung for rung in LADDER if days_overdue >= rung[0]]
    if not applicable:
        return None
    _, level, action = applicable[-1]
    fee = late_fee(invoice, today)
    return Reminder(invoice.invoice_id, level, days_overdue, action,
                    fee, round(invoice.amount + fee, 2))
