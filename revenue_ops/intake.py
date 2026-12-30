"""Lead intake: validation and normalisation of webhook/form JSON."""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlparse

from .models import Budget, Lead

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]{2,}$")
_CURRENCY_SYMBOLS = {"$": "USD", "£": "GBP", "€": "EUR", "₦": "NGN"}
_CURRENCY_CODES = ("USD", "GBP", "EUR", "NGN", "KES", "GHS", "ZAR")
_MULTIPLIERS = {"k": 1_000.0, "m": 1_000_000.0}


def normalise_email(raw: Any) -> str:
    return str(raw or "").strip().lower()


def is_valid_email(email: str) -> bool:
    return bool(_EMAIL_RE.match(email or ""))


def normalise_phone(raw: Any, default_country_code: str = "234") -> str | None:
    """Normalise a phone number to a ``+<digits>`` form.

    ``0803 123 4567`` -> ``+2348031234567`` (default country code),
    ``0044 20 7946 0958`` -> ``+442079460958``. Returns ``None`` when
    there are too few digits to be a plausible number.
    """
    text = re.sub(r"[\s\-().]", "", str(raw or "").strip())
    if not text:
        return None
    if text.startswith("00"):
        text = "+" + text[2:]
    elif text.startswith("0"):
        text = "+" + default_country_code + text[1:]
    elif not text.startswith("+"):
        text = "+" + text
    digits = text[1:]
    if not digits.isdigit() or not (7 <= len(digits) <= 15):
        return None
    return text


def extract_domain(raw: Any, email: str = "") -> str | None:
    """Extract a bare company domain from a website URL or email."""
    text = str(raw or "").strip().lower()
    if text:
        if "://" not in text:
            text = "https://" + text
        host = urlparse(text).hostname or ""
        host = host.removeprefix("www.")
        if "." in host:
            return host
    if "@" in email:
        host = email.split("@", 1)[1]
        # Free-mail domains say nothing about the company.
        if host not in {"gmail.com", "yahoo.com", "hotmail.com", "outlook.com", "icloud.com"}:
            return host
    return None


def _parse_amount(token: str) -> float | None:
    token = token.strip().replace(",", "")
    match = re.fullmatch(r"(\d+(?:\.\d+)?)\s*([km])?", token)
    if not match:
        return None
    value = float(match.group(1))
    if match.group(2):
        value *= _MULTIPLIERS[match.group(2)]
    return value


def parse_budget(raw: Any) -> Budget:
    """Parse budgets like ``$5k-$10k``, ``₦2,000,000``, ``USD 5000`` or ``7500``."""
    if raw is None or raw == "":
        return Budget(None, None, raw=raw)
    if isinstance(raw, (int, float)):
        return Budget(float(raw), float(raw), raw=raw)
    text = str(raw).strip()
    currency = "USD"
    for symbol, code in _CURRENCY_SYMBOLS.items():
        if symbol in text:
            currency = code
            text = text.replace(symbol, " ")
    upper = text.upper()
    for code in _CURRENCY_CODES:
        if code in upper:
            currency = code
            text = re.sub(code, " ", upper, flags=re.IGNORECASE)
            break
    text = text.lower().replace("to", "-").replace("–", "-").replace("—", "-")
    parts = [p for p in (part.strip() for part in text.split("-")) if p]
    amounts = [a for a in (_parse_amount(p) for p in parts) if a is not None]
    if not amounts:
        return Budget(None, None, currency=currency, raw=raw)
    if len(amounts) == 1:
        return Budget(amounts[0], amounts[0], currency=currency, raw=raw)
    low, high = min(amounts), max(amounts)
    return Budget(low, high, currency=currency, raw=raw)


def _parse_datetime(raw: Any) -> datetime | None:
    if isinstance(raw, datetime):
        return raw
    if not raw:
        return None
    try:
        parsed = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def normalise_lead(raw: dict[str, Any], index: int = 0) -> Lead:
    """Validate and normalise one raw lead dict into a :class:`Lead`."""
    errors: list[str] = []
    email = normalise_email(raw.get("email"))
    if not is_valid_email(email):
        errors.append(f"invalid email: {raw.get('email')!r}")
    name = " ".join(str(raw.get("name") or "").split())
    if not name:
        errors.append("missing name")
    phone = normalise_phone(raw.get("phone"))
    if raw.get("phone") and phone is None:
        errors.append(f"unparseable phone: {raw.get('phone')!r}")
    needs_raw = raw.get("needs") or []
    if isinstance(needs_raw, str):
        needs = [n.strip() for n in needs_raw.split(",") if n.strip()]
    else:
        needs = [str(n).strip() for n in needs_raw if str(n).strip()]
    return Lead(
        lead_id=str(raw.get("id") or f"lead-{index + 1:03d}"),
        name=name,
        email=email,
        phone=phone,
        company=" ".join(str(raw.get("company") or "").split()),
        domain=extract_domain(raw.get("website") or raw.get("domain"), email),
        budget=parse_budget(raw.get("budget")),
        needs=needs,
        timeline_days=raw.get("timeline_days"),
        company_size=raw.get("company_size"),
        industry=str(raw.get("industry") or "").strip().lower(),
        source=str(raw.get("source") or "web_form").strip().lower(),
        message=str(raw.get("message") or ""),
        timezone=str(raw.get("timezone") or "Africa/Lagos"),
        received_at=_parse_datetime(raw.get("received_at")),
        discount_pct_requested=float(raw.get("discount_pct_requested") or 0),
        replied=bool(raw.get("replied")),
        opted_out=bool(raw.get("opted_out")),
        meeting_booked=bool(raw.get("meeting_booked")),
        validation_errors=errors,
    )
