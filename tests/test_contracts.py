"""اختبارات العقود: كل أداة وهمية تعيد المفاتيح الموثقة، والحالة المرجعية سليمة الشكل."""
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

from backend.agent.agent import TOOL_FUNCTIONS, TOOLS
from backend.agent.tool_registry import FORCED_ARGUMENT_NAMES
from backend.agent.tools import parse_notice, propose_plan, validate_plan
from backend.api.alerts import send_alert
from backend.data.tools import (
    compute_impact,
    find_matches,
    inventory_snapshot_hash,
    log_event,
)
from backend.shared_sample import load_sample_case
from tests.fake_claude import FakeClient, tool_use

STATES = {"matching", "needs_clarification", "awaiting_confirmation", "planning",
          "awaiting_plan_approval", "executing", "awaiting_receipt", "closed"}
TOP_KEYS = {"case_id", "state", "close_reason", "notice", "lines", "impact", "plan",
            "coverage_after", "alerts", "tasks", "audit"}
LINE_KEYS = {"row_ref", "site", "product", "strength", "form", "lot", "qty", "expiry",
             "decision", "evidence"}
IMPACT_KEYS = {"site", "daily_demand", "available", "days_cover", "dispensed_before_stop",
               "below_threshold", "shortage_date"}
PLAN_KEYS = {"line_id", "from", "to", "lot", "qty", "expiry", "reason"}
PARSE_KEYS = {"product", "strength", "form", "manufacturer", "lots", "expiry",
              "recall_class", "quotes", "needs_clarification", "missing",
              "reason", "rejected", "absent_optional", "lots_normalized",
              "uncertainties", "other_products"}

sample = load_sample_case()
RAW = sample["notice"]["raw_text"]


def fake_parse(text):
    # parse_notice بعميل وهمي: حقول case1 الجاهزة، والتحقق من الاقتباس يتم فعلاً
    fields = {name: dict(entry) for name, entry in sample["notice"]["fields"].items()}
    return parse_notice("CASE-001", text, client=FakeClient(tool_use(fields)))


class SampleCaseTests(unittest.TestCase):
    def test_top_level_keys(self):
        self.assertTrue(TOP_KEYS <= set(sample))

    def test_state_valid(self):
        self.assertIn(sample["state"], STATES)
        self.assertEqual(sample["state"], "awaiting_confirmation")

    def test_close_reason_valid(self):
        self.assertIn(sample["close_reason"], (None, "done", "no_impact"))

    def test_lines_and_impact_shapes(self):
        for line in sample["lines"]:
            self.assertEqual(set(line), LINE_KEYS)
            self.assertIn(line["decision"], {"matched", "review", "excluded"})
        for row in sample["impact"]:
            self.assertEqual(set(row), IMPACT_KEYS)

    def test_plan_lines(self):
        for line in sample["plan"]["lines"]:
            self.assertTrue(PLAN_KEYS <= set(line))
            self.assertIn(line["approval"], {"pending", "approved", "rejected"})

    def test_audit_entries(self):
        for e in sample["audit"]:
            self.assertEqual(set(e), {"time", "actor", "action", "details"})


class ToolStubTests(unittest.TestCase):
    def test_parse_notice_clear(self):
        r = fake_parse(RAW)
        self.assertEqual(set(r), PARSE_KEYS)
        self.assertEqual(r["lots"], ["B-204"])
        self.assertFalse(r["needs_clarification"])
        self.assertEqual(r["missing"], [])
        self.assertEqual(r["quotes"]["lots"], "Lot: B-204")

    def test_parse_notice_missing_lot(self):
        # بلاغ بلا دفعة: verify_quotes يرفض الاقتباس فيُطلب توضيح
        text = RAW.replace("Lot: B-204\n", "")
        r = fake_parse(text)
        self.assertTrue(r["needs_clarification"])
        self.assertEqual(r["missing"], ["lots"])
        self.assertEqual(r["lots"], [])

    def test_find_matches(self):
        rows = find_matches("CASE-001", fake_parse(RAW))
        self.assertTrue(rows)
        for row in rows:
            self.assertEqual(set(row), LINE_KEYS)

    def test_compute_impact(self):
        notice = fake_parse(RAW)
        confirmed = [row["row_ref"] for row in find_matches("CASE-001", notice)
                     if row["decision"] == "matched"]
        for row in compute_impact("CASE-001", notice, confirmed):
            self.assertEqual(set(row), IMPACT_KEYS)

    def test_snapshot_hash(self):
        h = inventory_snapshot_hash("CASE-001")
        self.assertEqual(set(h), {"hash"})
        self.assertEqual(len(h["hash"]), 64)
        self.assertEqual(h, inventory_snapshot_hash("CASE-001"))

    def test_propose_and_validate_plan(self):
        notice = {"product": "Amoxicillin", "strength": "500 mg", "form": "Capsules",
                  "lots_normalized": ["B204"]}
        result = propose_plan("CASE-001", [], notice=notice, today=date(2026, 12, 5))
        self.assertEqual(set(result), {"lines", "uncovered", "sources"})
        for source in result["sources"]:
            self.assertEqual(set(source), {"site", "stock", "keep", "movable"})
        plan = result["lines"]
        self.assertTrue(plan)
        for line in plan:
            self.assertEqual(set(line), PLAN_KEYS)
        for r in validate_plan(plan, notice=notice, constraints=[], today=date(2026, 12, 5)):
            self.assertEqual(set(r), {"line_id", "valid", "invalid_reason"})
            self.assertTrue(r["valid"])

    def test_validate_plan_rejects_bad_line(self):
        notice = {"product": "Amoxicillin", "strength": "500 mg", "form": "Capsules",
                  "lots_normalized": ["B204"]}
        bad = [{"line_id": "L9", "from": "Warehouse", "to": "Branch A", "qty": 0}]
        r = validate_plan(bad, notice=notice, today=date(2026, 12, 5))[0]
        self.assertFalse(r["valid"])
        self.assertTrue(r["invalid_reason"])

    def test_log_event(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch("backend.data.tools.AUDIT_DB", Path(directory) / "audit.sqlite3"):
                r = log_event("CASE-001", "agent", "test", "details")
                self.assertEqual(set(r), {"event_id", "time"})
                with self.assertRaises(ValueError):
                    log_event("CASE-001", "robot", "test", "details")

    def test_send_alert(self):
        for channel in ("email", "dashboard"):
            r = send_alert("branch_a@example.com", "s", "b", "CASE-001", channel)
            self.assertEqual(set(r) - {"error"}, {"alert_id", "status"})
        with self.assertRaises(ValueError):
            send_alert("x", "s", "b", "CASE-001", "sms")


class AgentSkeletonTests(unittest.TestCase):
    def test_all_tools_match_functions(self):
        names = {t["name"] for t in TOOLS}
        self.assertEqual(len(TOOLS), 12)
        self.assertEqual(names, set(TOOL_FUNCTIONS))
        for t in TOOLS:
            self.assertEqual(t["input_schema"]["type"], "object")

    def test_compute_impact_inputs_are_forced_by_code(self):
        # قرار الصفوف المؤكدة للإنسان: الكود يفرضها، وClaude لا يراها ولا يستطيع تغييرها
        schema = next(t["input_schema"] for t in TOOLS if t["name"] == "compute_impact")
        self.assertEqual(set(schema["properties"]), {"case_id"})
        self.assertEqual(set(FORCED_ARGUMENT_NAMES["compute_impact"]),
                         {"case_id", "notice", "confirmed_rows", "rejected_rows", "today"})


if __name__ == "__main__":
    unittest.main()
