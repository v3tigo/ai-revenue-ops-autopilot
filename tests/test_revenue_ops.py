"""Unit tests for ai-revenue-ops-autopilot (stdlib unittest)."""

from __future__ import annotations

import unittest
from datetime import date, datetime, time, timezone
from zoneinfo import ZoneInfo

from revenue_ops.audit import ApprovalQueue, AuditLog, IdempotencyStore, idempotency_key
from revenue_ops.cadence import build_cadence, next_business_moment, respect_quiet_hours
from revenue_ops.dedupe import check_duplicate
from revenue_ops.forecast import forecast, is_stale, next_best_action
from revenue_ops.intake import normalise_lead, normalise_phone, parse_budget
from revenue_ops.models import Deal, Invoice
from revenue_ops.payments import late_fee, reminder_for
from revenue_ops.pipeline import run_pipeline
from revenue_ops.proposal import build_proposal
from revenue_ops.scoring import score_lead

MONDAY = datetime(2026, 1, 5, 9, 0, tzinfo=timezone.utc)  # a Monday


def make_lead(**overrides):
    raw = {
        "id": "lead-x", "name": "Adaeze Okafor", "email": "adaeze@brightclinic.ng",
        "phone": "0803 123 4567", "company": "BrightClinic Ltd",
        "website": "brightclinic.ng", "budget": "$7,500",
        "needs": ["CRM follow-up", "WhatsApp reminders"],
        "timeline_days": 10, "company_size": 85, "industry": "healthcare",
        "source": "referral", "timezone": "Africa/Lagos",
        "received_at": "2026-01-05T08:15:00+01:00",
    }
    raw.update(overrides)
    return normalise_lead(raw)


class IntakeTests(unittest.TestCase):
    def test_budget_range_with_k_suffix(self):
        budget = parse_budget("$5k-$10k")
        self.assertEqual((budget.minimum, budget.maximum, budget.currency), (5000, 10000, "USD"))
        self.assertEqual(budget.midpoint, 7500)

    def test_budget_naira_and_codes(self):
        self.assertEqual(parse_budget("₦2,000,000").currency, "NGN")
        self.assertEqual(parse_budget("₦2,000,000").midpoint, 2_000_000)
        self.assertEqual(parse_budget("USD 12,000").midpoint, 12_000)
        self.assertEqual(parse_budget("£4k").currency, "GBP")
        self.assertIsNone(parse_budget("ask me").midpoint)

    def test_phone_normalisation(self):
        self.assertEqual(normalise_phone("0803 123 4567"), "+2348031234567")
        self.assertEqual(normalise_phone("0044 20 7946 0958"), "+442079460958")
        self.assertIsNone(normalise_phone("123"))

    def test_email_and_domain_normalisation(self):
        lead = make_lead(email="  Adaeze@BrightClinic.NG ", website="https://www.brightclinic.ng/x")
        self.assertEqual(lead.email, "adaeze@brightclinic.ng")
        self.assertEqual(lead.domain, "brightclinic.ng")
        self.assertEqual(lead.validation_errors, [])

    def test_invalid_email_flagged(self):
        lead = make_lead(email="broken")
        self.assertTrue(any("invalid email" in e for e in lead.validation_errors))


class DedupeTests(unittest.TestCase):
    def test_exact_email_merges(self):
        decision = check_duplicate(make_lead(id="b"), [make_lead(id="a")])
        self.assertEqual(decision.decision, "merge")
        self.assertIn("email", decision.reason)

    def test_exact_phone_merges(self):
        other = make_lead(id="b", email="different@other.com", company="Other Co")
        decision = check_duplicate(other, [make_lead(id="a")])
        self.assertEqual(decision.decision, "merge")
        self.assertIn("phone", decision.reason)

    def test_fuzzy_company_goes_to_review_not_merge(self):
        candidate = make_lead(id="b", email="a.okafor@bright-clinic.ng",
                              phone="+2347015550199", company="Bright Clinics Limited")
        decision = check_duplicate(candidate, [make_lead(id="a")])
        self.assertEqual(decision.decision, "review")
        self.assertGreaterEqual(decision.similarity, 0.85)

    def test_unrelated_lead_is_new(self):
        candidate = make_lead(id="b", name="Musa Ibrahim", email="musa@ventures.com",
                              phone="+2348105550100", company="Musa Ventures", website="ventures.com")
        self.assertEqual(check_duplicate(candidate, [make_lead(id="a")]).decision, "new")


class ScoringTests(unittest.TestCase):
    def test_every_point_is_attributable(self):
        result = score_lead(make_lead(), now=MONDAY)
        self.assertEqual(result.total, sum(f.points for f in result.factors))
        self.assertTrue(all(f.reason for f in result.factors))
        self.assertEqual({f.name for f in result.factors},
                         {"budget_fit", "company_size", "need_match", "timeline",
                          "contact_completeness", "industry_fit", "source_quality"})

    def test_strong_lead_is_hot_with_sla(self):
        result = score_lead(make_lead(), now=MONDAY)
        self.assertEqual(result.tier, "hot")
        self.assertEqual(result.sla_hours, 2)
        self.assertIsNotNone(result.sla_deadline)

    def test_opt_out_disqualifies_regardless_of_score(self):
        result = score_lead(make_lead(opted_out=True), now=MONDAY)
        self.assertEqual(result.tier, "disqualify")
        self.assertTrue(any("opted out" in d for d in result.disqualifiers))

    def test_tiny_budget_disqualifies(self):
        result = score_lead(make_lead(budget="$200"), now=MONDAY)
        self.assertEqual(result.tier, "disqualify")


class ProposalTests(unittest.TestCase):
    def test_small_discount_auto_approved(self):
        proposal = build_proposal(make_lead(discount_pct_requested=10), today=date(2026, 1, 5))
        self.assertEqual(proposal.status, "auto_approved")
        self.assertAlmostEqual(proposal.total, proposal.subtotal * 0.9, places=2)
        self.assertEqual(proposal.valid_until, date(2026, 1, 19))

    def test_mid_discount_needs_human(self):
        proposal = build_proposal(make_lead(discount_pct_requested=18), today=date(2026, 1, 5))
        self.assertEqual(proposal.status, "pending_human_approval")

    def test_over_cap_discount_rejected_and_not_applied(self):
        proposal = build_proposal(make_lead(discount_pct_requested=30), today=date(2026, 1, 5))
        self.assertEqual(proposal.status, "rejected_discount_over_cap")
        self.assertEqual(proposal.discount_pct, 0)
        self.assertEqual(proposal.total, proposal.subtotal)

    def test_needs_become_line_items_and_markdown_renders(self):
        proposal = build_proposal(make_lead(), today=date(2026, 1, 5))
        descriptions = " ".join(i.description for i in proposal.line_items)
        self.assertIn("WhatsApp", descriptions)
        self.assertIn("BrightClinic", proposal.to_markdown())


class CadenceTests(unittest.TestCase):
    def test_stops_on_reply_opt_out_and_meeting(self):
        for flag in ("replied", "opted_out", "meeting_booked"):
            touches, reason = build_cadence(make_lead(**{flag: True}), start=MONDAY)
            self.assertEqual(touches, [])
            self.assertIsNotNone(reason)

    def test_touches_are_drafts_with_merge_fields_filled(self):
        lead = make_lead()
        proposal = build_proposal(lead, today=date(2026, 1, 5))
        touches, reason = build_cadence(lead, proposal, start=MONDAY, tier="hot")
        self.assertIsNone(reason)
        self.assertEqual(len(touches), 6)
        self.assertTrue(all(t.draft_only for t in touches))
        self.assertIn("Adaeze", touches[0].body)
        self.assertNotIn("{first_name}", touches[0].body)

    def test_no_weekend_or_quiet_hour_scheduling(self):
        friday = datetime(2026, 1, 2, 9, 0, tzinfo=ZoneInfo("Africa/Lagos"))
        touches, _ = build_cadence(make_lead(), start=friday, tier="warm")
        for touch in touches:
            self.assertLess(touch.scheduled_at.weekday(), 5)
            self.assertGreaterEqual(touch.scheduled_at.time(), time(8, 0))
            self.assertLess(touch.scheduled_at.time(), time(21, 0))

    def test_quiet_hours_and_business_day_helpers(self):
        late = datetime(2026, 1, 5, 22, 30, tzinfo=ZoneInfo("Africa/Lagos"))
        moved = respect_quiet_hours(late)
        self.assertEqual((moved.day, moved.hour, moved.minute), (6, 9, 30))
        saturday = datetime(2026, 1, 3, 10, 0, tzinfo=ZoneInfo("Africa/Lagos"))
        self.assertEqual(next_business_moment(saturday).weekday(), 0)  # Monday


class PaymentTests(unittest.TestCase):
    def test_escalation_ladder_and_late_fee(self):
        invoice = Invoice("INV-1", "Acme", 1000, due_date=date(2026, 1, 1))
        self.assertEqual(reminder_for(invoice, date(2025, 12, 30)).level, "friendly_reminder")
        self.assertEqual(reminder_for(invoice, date(2026, 1, 15)).level, "final_notice")
        # 37 days overdue -> 30 billable days after grace -> exactly 1.5%.
        self.assertEqual(late_fee(invoice, date(2026, 2, 7)), 15.0)
        # Fee is capped at 10% however late it gets.
        self.assertEqual(late_fee(invoice, date(2027, 1, 1)), 100.0)

    def test_dispute_pauses_chasing_and_paid_is_silent(self):
        disputed = Invoice("INV-2", "Acme", 1000, due_date=date(2025, 12, 1), status="disputed")
        reminder = reminder_for(disputed, date(2026, 1, 5))
        self.assertTrue(reminder.paused)
        self.assertEqual(reminder.late_fee, 0)
        paid = Invoice("INV-3", "Acme", 1000, due_date=date(2025, 12, 1), status="paid")
        self.assertIsNone(reminder_for(paid, date(2026, 1, 5)))


class ForecastTests(unittest.TestCase):
    def test_weighted_forecast_math(self):
        deals = [Deal("d1", "A", 10_000, "proposal"), Deal("d2", "B", 4_000, "negotiation"),
                 Deal("d3", "C", 99_000, "lost")]
        result = forecast(deals)
        self.assertEqual(result.weighted_pipeline, 10_000 * 0.5 + 4_000 * 0.75)
        self.assertEqual(result.total_pipeline, 14_000)  # lost deal excluded

    def test_stale_detection_and_next_action(self):
        stale = Deal("d1", "A", 5000, "proposal", days_in_stage=12, has_proposal=True)
        self.assertTrue(is_stale(stale))
        self.assertIn("call", next_best_action(stale))
        hot = Deal("d2", "B", 5000, "qualified", tier="hot", has_proposal=False)
        self.assertIn("proposal today", next_best_action(hot))


class GuardrailTests(unittest.TestCase):
    def test_idempotency_processes_once(self):
        store, calls = IdempotencyStore(), []
        key = idempotency_key("lead-intake", {"email": "a@b.com"})
        first, dup1 = store.process_once(key, lambda: calls.append(1) or "done")
        second, dup2 = store.process_once(key, lambda: calls.append(1) or "again")
        self.assertEqual((first, dup1, second, dup2), ("done", False, "done", True))
        self.assertEqual(len(calls), 1)

    def test_audit_log_is_append_only_from_outside(self):
        log = AuditLog()
        log.record("intake", "lead-1", "normalised", "ok")
        log.entries.clear()  # mutating the copy must not affect the log
        self.assertEqual(len(log.entries), 1)

    def test_approval_queue_decides_once(self):
        queue = ApprovalQueue()
        item = queue.add("discount", "lead-1", "18% exceeds limit")
        self.assertEqual(queue.decide(item.item_id, approve=True).status, "approved")
        with self.assertRaises(ValueError):
            queue.decide(item.item_id, approve=False)

    def test_pipeline_end_to_end_with_duplicate_submission(self):
        raw = {"id": "lead-1", "name": "Adaeze Okafor", "email": "adaeze@brightclinic.ng",
               "phone": "0803 123 4567", "company": "BrightClinic Ltd", "budget": "$7,500",
               "needs": ["CRM follow-up"], "timeline_days": 10, "company_size": 85,
               "industry": "healthcare", "source": "referral",
               "received_at": "2026-01-05T08:15:00+01:00", "discount_pct_requested": 18}
        report = run_pipeline([raw, dict(raw)], now=MONDAY, today=date(2026, 1, 5))
        self.assertTrue(report.outcomes[1].duplicate_submission)
        self.assertEqual(report.outcomes[0].score.tier, "hot")
        self.assertEqual(len(report.approvals.pending), 1)  # the 18% discount
        self.assertGreater(len(report.audit.entries), 3)
        self.assertGreater(report.forecast.weighted_pipeline, 0)


if __name__ == "__main__":
    unittest.main()
