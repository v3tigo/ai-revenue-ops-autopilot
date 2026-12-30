"""CLI demo: process sample leads end-to-end and print a clear report.

Usage:
    python -m revenue_ops demo
    python -m revenue_ops demo --leads examples/leads.json --json
"""

from __future__ import annotations

import argparse
import json
from dataclasses import asdict
from datetime import date
from pathlib import Path
from typing import Any

from .models import Invoice
from .pipeline import PipelineReport, run_pipeline

ROOT = Path(__file__).resolve().parent.parent


def _load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def load_invoices(path: Path) -> list[Invoice]:
    if not path.exists():
        return []
    invoices = []
    for raw in _load_json(path):
        invoices.append(Invoice(
            invoice_id=raw["id"], client=raw["client"], amount=float(raw["amount"]),
            currency=raw.get("currency", "USD"),
            due_date=date.fromisoformat(raw["due_date"]) if raw.get("due_date") else None,
            status=raw.get("status", "open"),
        ))
    return invoices


def render_report(report: PipelineReport) -> str:
    out: list[str] = []
    out.append("=" * 72)
    out.append("AI REVENUE OPS AUTOPILOT - demo run (prototype, sample data)")
    out.append("Drafts and decisions only: this engine sends nothing.")
    out.append("=" * 72)
    for outcome in report.outcomes:
        lead = outcome.lead
        out.append(f"\n--- {lead.lead_id}: {lead.name} @ {lead.company or '(no company)'} ---")
        out.append(f"contact: {lead.email} | {lead.phone or 'no phone'} | domain: {lead.domain or '-'}")
        budget = lead.budget
        out.append(f"budget: {budget.raw!r} -> {budget.currency} "
                   f"{budget.minimum}..{budget.maximum}")
        if lead.validation_errors:
            out.append(f"validation: {'; '.join(lead.validation_errors)}")
        out.append(f"dedupe: {outcome.dedupe.decision} - {outcome.dedupe.reason}")
        if outcome.score is None:
            continue
        score = outcome.score
        out.append(f"score: {score.total:g}/100 -> {score.tier.upper()} | routing: {score.routing}")
        if score.sla_deadline:
            out.append(f"SLA deadline: {score.sla_deadline.isoformat()}")
        for factor in score.factors:
            out.append(f"  [{factor.name}] {factor.points:g}/{factor.max_points:g} - {factor.reason}")
        for reason in score.disqualifiers:
            out.append(f"  DISQUALIFIER: {reason}")
        if outcome.proposal:
            p = outcome.proposal
            out.append(f"proposal: {p.package_name} | subtotal {p.currency} {p.subtotal:,.2f} | "
                       f"discount {p.discount_pct:g}% | total {p.currency} {p.total:,.2f} | "
                       f"{p.status} | valid until {p.valid_until.isoformat()}")
        if outcome.cadence_stop_reason:
            out.append(f"cadence: STOPPED - {outcome.cadence_stop_reason}")
        elif outcome.cadence:
            out.append("cadence (drafts only, nothing sent):")
            for touch in outcome.cadence:
                label = touch.subject or touch.body[:60]
                out.append(f"  step {touch.step} {touch.channel:9s} "
                           f"{touch.scheduled_at.strftime('%a %Y-%m-%d %H:%M %Z')} - {label}")

    out.append("\n" + "=" * 72)
    out.append("PAYMENT CHASING")
    for reminder in report.reminders:
        out.append(f"  {reminder.invoice_id}: {reminder.level} | {reminder.days_overdue}d overdue | "
                   f"late fee {reminder.late_fee:,.2f} | amount due {reminder.amount_due:,.2f} | "
                   f"{reminder.action}")
    if not report.reminders:
        out.append("  no reminders due")

    out.append("\nPIPELINE FORECAST (stage-weighted)")
    for line in report.forecast.lines:
        stale = " STALE" if line.stale else ""
        out.append(f"  {line.company}: {line.stage} | USD {line.amount:,.2f} x {line.probability:.0%} "
                   f"= USD {line.weighted:,.2f}{stale} | next: {line.next_action}")
    out.append(f"  open pipeline: USD {report.forecast.total_pipeline:,.2f} | "
               f"weighted: USD {report.forecast.weighted_pipeline:,.2f} | "
               f"stale deals: {report.forecast.stale_count}")

    out.append("\nHUMAN-APPROVAL QUEUE")
    for item in report.approvals.pending:
        out.append(f"  {item.item_id} [{item.kind}] {item.entity_id}: {item.reason}")
    if not report.approvals.pending:
        out.append("  empty")
    out.append(f"\nAudit log: {len(report.audit.entries)} append-only entries recorded.")
    return "\n".join(out)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="revenue_ops", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    demo = sub.add_parser("demo", help="run the sample leads end-to-end")
    demo.add_argument("--leads", default=str(ROOT / "examples" / "leads.json"))
    demo.add_argument("--catalogue", default=str(ROOT / "examples" / "catalogue.json"))
    demo.add_argument("--invoices", default=str(ROOT / "examples" / "invoices.json"))
    demo.add_argument("--today", default="2026-01-05",
                      help="reference date for the demo (default: sample-data date)")
    demo.add_argument("--json", action="store_true", help="emit machine-readable JSON")
    args = parser.parse_args(argv)

    leads = _load_json(Path(args.leads))
    catalogue = _load_json(Path(args.catalogue)) if Path(args.catalogue).exists() else None
    invoices = load_invoices(Path(args.invoices))
    today = date.fromisoformat(args.today)
    from datetime import datetime, timezone
    report = run_pipeline(leads, catalogue, invoices,
                          now=datetime(today.year, today.month, today.day, 9, tzinfo=timezone.utc),
                          today=today)
    if args.json:
        payload = {
            "leads": [{
                "id": o.lead.lead_id, "company": o.lead.company,
                "dedupe": o.dedupe.decision,
                "tier": o.score.tier if o.score else None,
                "score": o.score.total if o.score else None,
                "proposal_total": o.proposal.total if o.proposal else None,
                "proposal_status": o.proposal.status if o.proposal else None,
                "cadence_touches": len(o.cadence),
                "cadence_stop_reason": o.cadence_stop_reason,
            } for o in report.outcomes],
            "weighted_pipeline_usd": report.forecast.weighted_pipeline,
            "pending_approvals": [asdict(i) for i in report.approvals.pending],
            "audit_entries": len(report.audit.entries),
        }
        print(json.dumps(payload, indent=2))
    else:
        print(render_report(report))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
