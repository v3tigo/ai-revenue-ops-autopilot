"""Append-only audit log, idempotency keys and the human-approval queue."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable


def idempotency_key(namespace: str, payload: Any) -> str:
    """Stable key for a payload, so a retried webhook is processed once."""
    canonical = json.dumps(payload, sort_keys=True, default=str)
    digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]
    return f"{namespace}:{digest}"


@dataclass
class AuditEntry:
    timestamp: str
    event: str
    entity_id: str
    decision: str
    reason: str
    key: str


class AuditLog:
    """Append-only: entries can be added and read, never edited/removed."""

    def __init__(self) -> None:
        self._entries: list[AuditEntry] = []

    def record(self, event: str, entity_id: str, decision: str, reason: str, key: str = "") -> AuditEntry:
        entry = AuditEntry(
            timestamp=datetime.now(timezone.utc).isoformat(timespec="seconds"),
            event=event,
            entity_id=entity_id,
            decision=decision,
            reason=reason,
            key=key,
        )
        self._entries.append(entry)
        return entry

    @property
    def entries(self) -> list[AuditEntry]:
        return list(self._entries)  # copy: callers cannot mutate the log


class IdempotencyStore:
    """Remembers processed keys; a repeat returns the first result."""

    def __init__(self) -> None:
        self._seen: dict[str, Any] = {}

    def process_once(self, key: str, fn: Callable[[], Any]) -> tuple[Any, bool]:
        """Return ``(result, was_duplicate)``."""
        if key in self._seen:
            return self._seen[key], True
        result = fn()
        self._seen[key] = result
        return result, False


@dataclass
class ApprovalItem:
    item_id: str
    kind: str
    entity_id: str
    reason: str
    payload: dict[str, Any] = field(default_factory=dict)
    status: str = "pending"  # pending | approved | rejected


class ApprovalQueue:
    """Human-in-the-loop queue for anything above the guardrails."""

    def __init__(self) -> None:
        self._items: list[ApprovalItem] = []
        self._counter = 0

    def add(self, kind: str, entity_id: str, reason: str, payload: dict[str, Any] | None = None) -> ApprovalItem:
        self._counter += 1
        item = ApprovalItem(f"approval-{self._counter:03d}", kind, entity_id, reason, payload or {})
        self._items.append(item)
        return item

    def decide(self, item_id: str, approve: bool) -> ApprovalItem:
        for item in self._items:
            if item.item_id == item_id:
                if item.status != "pending":
                    raise ValueError(f"{item_id} already decided ({item.status})")
                item.status = "approved" if approve else "rejected"
                return item
        raise KeyError(item_id)

    @property
    def pending(self) -> list[ApprovalItem]:
        return [i for i in self._items if i.status == "pending"]

    @property
    def items(self) -> list[ApprovalItem]:
        return list(self._items)
