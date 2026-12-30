"""Deduplication: exact contact matches plus fuzzy company/name matching."""

from __future__ import annotations

import re
from dataclasses import dataclass
from difflib import SequenceMatcher

from .models import Lead

_LEGAL_SUFFIXES = {"ltd", "limited", "inc", "llc", "plc", "co", "company", "group", "holdings"}


@dataclass
class DedupeDecision:
    decision: str  # new | merge | review
    matched_lead_id: str | None
    reason: str
    similarity: float = 0.0


def _company_key(company: str) -> str:
    tokens = re.sub(r"[^a-z0-9 ]", " ", company.lower()).split()
    return " ".join(t for t in tokens if t not in _LEGAL_SUFFIXES)


def _similarity(a: str, b: str) -> float:
    if not a or not b:
        return 0.0
    return SequenceMatcher(None, a, b).ratio()


def check_duplicate(candidate: Lead, existing: list[Lead]) -> DedupeDecision:
    """Decide whether ``candidate`` duplicates an existing lead.

    Exact email/phone matches merge automatically. A very similar
    company plus a similar name (or the same domain) goes to human
    review rather than being merged silently.
    """
    for other in existing:
        if candidate.email and candidate.email == other.email:
            return DedupeDecision("merge", other.lead_id, "exact email match", 1.0)
        if candidate.phone and candidate.phone == other.phone:
            return DedupeDecision("merge", other.lead_id, "exact phone match", 1.0)
    best: DedupeDecision | None = None
    for other in existing:
        company_sim = _similarity(_company_key(candidate.company), _company_key(other.company))
        name_sim = _similarity(candidate.name.lower(), other.name.lower())
        same_domain = bool(candidate.domain and candidate.domain == other.domain)
        if company_sim >= 0.85 and (name_sim >= 0.80 or same_domain):
            reason = (
                f"fuzzy match: company similarity {company_sim:.2f}, "
                f"name similarity {name_sim:.2f}, same domain: {same_domain}"
            )
            decision = DedupeDecision("review", other.lead_id, reason, round(company_sim, 3))
            if best is None or decision.similarity > best.similarity:
                best = decision
    return best or DedupeDecision("new", None, "no exact or fuzzy match found")
