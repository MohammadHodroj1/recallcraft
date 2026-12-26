"""اختبارات المطابقة والتخطيط من صفوف المخزون، بعميل وهمي حصراً."""
import unittest
from copy import deepcopy
from datetime import date
from pathlib import Path
from unittest.mock import patch

from backend.agent import agent, case_store
from backend.agent.case_export import build_approval_1_section
from backend.agent.inventory_source import get_inventory_rows
from backend.agent.plan_validator import validate_plan_lines
from backend.agent.product_text import canonical
from backend.agent.tool_registry import build_forced_arguments
from backend.data import tools
from tests.fake_claude import ScriptedClient, field, tool_use, tool_use_response
from tests.test_agent import AS_OF, NOTICES_DIR, PLAN_NOTICE, PLANNING_SCRIPT, AgentTestCase, finish


class MatchingRegressions(unittest.TestCase):
    def decision(self, **fields):
        rows = tools.find_matches("test", {**PLAN_NOTICE, **fields})
        return next(row["decision"] for row in rows if row["row_ref"] == "branch_A.csv:2")

    def test_strength_preserves_decimal_value(self):
        for strength in ("50.0 mg", "5.00 mg", "1000 mg", "٥٠٫٠ ملغ"):
            with self.subTest(strength=strength):
                self.assertEqual(self.decision(strength=strength), "excluded")
        self.assertEqual(self.decision(strength="500.0 mg"), "matched")
        for number, expected in (("50.0", "50"), ("5.00", "5"), ("500.0", "500"), ("0.5", "0.5")):
            self.assertEqual(canonical(number), expected)
        self.assertEqual(canonical("tab."), "tablet")

    def test_bilingual_name(self):
        self.assertEqual(self.decision(product="أموكسيسيلين Amoxicillin"), "review")

    def test_combination_requires_review(self):
        for product in ("Amoxicillin Clavulanate", "Clavulanate + Amoxicillin", "Amoxicillin S"):
            with self.subTest(product=product):
                self.assertEqual(self.decision(product=product), "review")

    def test_name_with_own_strength_still_matches(self):
        self.assertEqual(self.decision(product="Amoxicillin 500 mg"), "matched")
        self.assertEqual(self.decision(product="Amoxicillin 500mg Capsules"), "matched")
        # تركيز مختلف داخل الاسم ليس من الصف: الإنسان يقرر
        self.assertEqual(self.decision(product="Amoxicillin 250 mg"), "review")

    def test_split_shipments_cannot_exceed_stock_of_one_lot(self):
        notice = {**PLAN_NOTICE, "product": "Paracetamol", "form": "Tablets",
                  "lots": ["P100"], "lots_normalized": ["P100"]}
        plan = [{"from": "Branch D", "to": "Branch A", "lot": "P1O0", "qty": 10},
                {"from": "Branch D", "to": "Branch B", "lot": "P1-O0", "qty": 10}]
        args = (get_inventory_rows(), notice, [], date.fromisoformat(AS_OF))
        self.assertTrue(validate_plan_lines(plan[:1], *args)[0]["valid"])
        for result in validate_plan_lines(plan, *args):
            self.assertFalse(result["valid"])
            self.assertIn("يحمل 18", result["invalid_reason"])


class ConfirmedIdentityTests(AgentTestCase):
    def setUp(self):
        super().setUp()
        self.enterContext(patch.object(tools, "AUDIT_DB", Path(self.temp_dir.name) / "audit.sqlite3"))

    def arabic_case(self):
        raw = (Path(NOTICES_DIR) / "case7_arabic_full.txt").read_text(encoding="utf-8")
        product_line = "اسم المنتج: أموكسيسيلين ٥٠٠ ملغ كبسولات"
        parsed = tool_use({"product": field("أموكسيسيلين", product_line),
                           "strength": field("٥٠٠ ملغ", product_line),
                           "form": field("كبسولات", product_line),
                           "lots": field(["B-٢٠٤"], "رقم التشغيلة (Lot): B-٢٠٤")})
        case = agent.new_case(raw, as_of=AS_OF)
        agent.run_until_wait(case, ScriptedClient([
            tool_use_response("parse_notice"), parsed, tool_use_response("find_matches"),
            finish("awaiting_confirmation")]))
        self.assertEqual(case["state"], "awaiting_confirmation", case["error"])
        refs = [row["row_ref"] for row in case["lines"] if row["decision"] == "review"]
        self.assertEqual(len(refs), 3)
        return case, refs

    def test_arabic_notice_plans_from_confirmed_stock_after_reload(self):
        case, refs = self.arabic_case()
        raw, original = case["raw_text"], deepcopy(case["notice"])
        agent.confirm_lines(case, refs)
        case = case_store.load_case(case["case_id"])
        agent.run_until_wait(case, ScriptedClient(PLANNING_SCRIPT))
        self.assertEqual(case["state"], "awaiting_plan_approval", case["error"])
        self.assertEqual(case["raw_text"], raw)
        self.assertEqual(case["notice"], original)
        self.assertEqual([(line["to"], line["qty"]) for line in case["plan"]],
                         [("Branch A", 40), ("Branch B", 50)])
        self.assertEqual([row["valid"] for row in case["validation"]], [True, True])
        self.assertIn("1.9", case["explanations"]["plan"]["lines"]["L1"])
        review = build_forced_arguments(case, "review_plan", None)
        self.assertEqual(review["notice"]["product"], "Amoxicillin")
        self.assertEqual(review["notice"]["lots"], original["lots"])

    def test_partial_confirmation_does_not_free_recalled_lot(self):
        case, refs = self.arabic_case()
        agent.confirm_lines(case, refs[:1])
        agent.run_until_wait(case, ScriptedClient(PLANNING_SCRIPT))
        self.assertIsNone(case["error"])
        available = {row["site"]: row["available"] for row in case["impact"]}
        self.assertEqual((available["Branch A"], available["Branch B"]), (15, 20))

    def test_ambiguous_lot_still_depends_on_human_review_after_resolving_name(self):
        notice = {**PLAN_NOTICE, "product": "باراسيتامول", "form": "أقراص",
                  "lots": ["P100"], "lots_normalized": ["P100"]}
        rows = tools.find_matches("test", notice)
        for lots, expected in (({"P100"}, 60), ({"P100", "P1O0"}, 42)):
            with self.subTest(lots=lots):
                case = self.case_in_state("awaiting_confirmation", notice=notice, lines=rows)
                agent.confirm_lines(case, [row["row_ref"] for row in rows if row["lot"] in lots])
                args = build_forced_arguments(case, "compute_impact", None)
                impact = tools.compute_impact(**args)
                branch = next(row for row in impact if row["site"] == "Branch D")
                self.assertEqual(branch["available"], expected)

    def test_conflicting_identity_needs_clarification_without_approval(self):
        for key in ("product", "strength", "form"):
            with self.subTest(key=key):
                first = {**PLAN_NOTICE, "row_ref": "a", "decision": "review"}
                second = {**first, "row_ref": "b", key: "different"}
                case = self.case_in_state("awaiting_confirmation", notice=PLAN_NOTICE,
                                          lines=[first, second])
                agent.confirm_lines(case, ["a", "b"])
                self.assertEqual(case["state"], "needs_clarification")
                self.assertFalse(case["confirmed_rows"])
                self.assertNotIn("confirmed_at", dict(build_approval_1_section(case)["fields"]))
                agent.clarify(case, "Amoxicillin 500 mg Capsules")
                self.assertEqual(case["state"], "matching")

    def test_unresolved_empty_plan_does_not_close(self):
        case = self.case_in_state("awaiting_plan_approval", confirmed_rows=["a"], plan=[],
                                  notice={**PLAN_NOTICE, "product": "أموكسيسيلين"})
        agent.approve_plan(case)
        self.assertEqual(case["state"], "needs_clarification")
        self.assertIsNone(case["close_reason"])

    def test_resolved_empty_plan_can_close(self):
        case, refs = self.arabic_case()
        agent.confirm_lines(case, refs)
        case["constraints"] = [{"type": "exclude_lot", "value": "B311"}]
        agent.run_until_wait(case, ScriptedClient(PLANNING_SCRIPT))
        self.assertEqual(case["plan"], [])
        agent.approve_plan(case)
        self.assertEqual(case["close_reason"], "no_transfer")
