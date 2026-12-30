"""Follow-up cadence engine.

Builds a multi-touch *draft* schedule. It sends nothing: every touch
is a draft for a human (or a downstream tool like n8n) to approve.
Stops immediately on reply, opt-out or a booked meeting, skips
weekends, and never schedules inside quiet hours in the lead's timezone.
"""

from __future__ import annotations

from datetime import datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .models import CadenceTouch, Lead, Proposal

QUIET_START = time(21, 0)
QUIET_END = time(8, 0)
SEND_TIME = time(9, 30)

# (day offset, channel, subject template, body template)
SEQUENCE: list[tuple[int, str, str, str]] = [
    (0, "email", "Your automation proposal, {first_name}",
     "Hi {first_name}, thanks for enquiring about automation for {company}. "
     "I've drafted a proposal totalling {proposal_total}, valid until {valid_until}. "
     "Want a 15-minute walkthrough this week?"),
    (2, "whatsapp", "",
     "Hi {first_name}, quick nudge on the {company} proposal ({proposal_total}). "
     "Happy to answer questions here."),
    (5, "email", "Where {company} is likely losing follow-ups",
     "Hi {first_name}, most teams lose deals in the gap between enquiry and first "
     "follow-up. The draft for {company} closes that gap. Shall I hold the "
     "{valid_until} validity date for you?"),
    (9, "call_task", "Call {first_name} at {company}",
     "Call task: check whether the proposal landed, ask about blockers, "
     "offer a shorter pilot if budget is the issue."),
    (14, "email", "Proposal expires {valid_until}",
     "Hi {first_name}, the {company} proposal ({proposal_total}) expires on "
     "{valid_until}. Reply 'extend' and I'll reissue it."),
    (21, "whatsapp", "",
     "Hi {first_name}, closing the loop on {company}. If timing is off, "
     "tell me a better month and I'll check back then."),
]


def stop_reason(lead: Lead, tier: str = "") -> str | None:
    if lead.opted_out:
        return "contact opted out"
    if lead.meeting_booked:
        return "meeting already booked"
    if lead.replied:
        return "contact already replied"
    if tier == "disqualify":
        return "lead disqualified"
    return None


def _tz(name: str) -> ZoneInfo:
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        return ZoneInfo("UTC")


def respect_quiet_hours(moment: datetime) -> datetime:
    """Move a local datetime out of 21:00-08:00 quiet hours to 09:30."""
    local_time = moment.time()
    if local_time >= QUIET_START:
        return (moment + timedelta(days=1)).replace(
            hour=SEND_TIME.hour, minute=SEND_TIME.minute, second=0, microsecond=0)
    if local_time < QUIET_END:
        return moment.replace(hour=SEND_TIME.hour, minute=SEND_TIME.minute, second=0, microsecond=0)
    return moment


def next_business_moment(moment: datetime) -> datetime:
    """Skip weekends, then respect quiet hours (in the moment's timezone)."""
    while moment.weekday() >= 5:  # Saturday / Sunday
        moment = (moment + timedelta(days=1)).replace(
            hour=SEND_TIME.hour, minute=SEND_TIME.minute, second=0, microsecond=0)
    moment = respect_quiet_hours(moment)
    while moment.weekday() >= 5:
        moment = (moment + timedelta(days=1)).replace(
            hour=SEND_TIME.hour, minute=SEND_TIME.minute, second=0, microsecond=0)
    return moment


def build_cadence(
    lead: Lead,
    proposal: Proposal | None = None,
    start: datetime | None = None,
    tier: str = "",
) -> tuple[list[CadenceTouch], str | None]:
    """Return ``(touches, stop_reason)``; touches are drafts only."""
    reason = stop_reason(lead, tier)
    if reason:
        return [], reason
    tz = _tz(lead.timezone)
    start = start or lead.received_at or datetime.now(timezone.utc)
    local_start = start.astimezone(tz).replace(
        hour=SEND_TIME.hour, minute=SEND_TIME.minute, second=0, microsecond=0)
    fields = {
        "first_name": lead.first_name,
        "company": lead.company or "your team",
        "proposal_total": (f"{proposal.currency} {proposal.total:,.2f}" if proposal else "the scoped package"),
        "valid_until": (proposal.valid_until.isoformat() if proposal else "the date in the proposal"),
    }
    sequence = SEQUENCE
    if proposal is None:  # nurture wording: no proposal exists yet
        sequence = [
            (0, "email", "Quick intro, {first_name}",
             "Hi {first_name}, thanks for enquiring about automation for {company}. "
             "Mind if I send a short breakdown of what we'd automate first?"),
            (7, "email", "One follow-up gap worth closing at {company}",
             "Hi {first_name}, most teams lose enquiries between first contact and "
             "first follow-up. Happy to show how that gap gets closed."),
            (21, "whatsapp", "",
             "Hi {first_name}, closing the loop on {company}. If timing is off, "
             "tell me a better month and I'll check back then."),
        ]
    touches: list[CadenceTouch] = []
    for step, (offset, channel, subject, body) in enumerate(sequence, start=1):
        when = next_business_moment(local_start + timedelta(days=offset))
        touches.append(CadenceTouch(
            step=step, channel=channel, scheduled_at=when,
            subject=subject.format(**fields), body=body.format(**fields),
        ))
    return touches, None
