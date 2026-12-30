"""Optional LLM hook interface (stub).

The deterministic engine is the default and needs no API keys. In a
real deployment an LLM could *draft* personalised first lines here,
but its output would still pass the same guardrails (human approval,
quiet hours, opt-out checks) before anything is sent. This stub makes
no network calls and fakes no LLM output.
"""

from __future__ import annotations

from typing import Protocol

from .models import Lead


class DraftPersonaliser(Protocol):
    def personalise(self, lead: Lead, draft: str) -> str:
        """Return a personalised draft, or the draft unchanged."""
        ...


class DeterministicFallback:
    """Default: returns the template draft unchanged. No API keys."""

    def personalise(self, lead: Lead, draft: str) -> str:
        return draft
