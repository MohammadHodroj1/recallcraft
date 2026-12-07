"""اختبارات الصيدلي المتشكك بردود منظمة وهمية (لا اتصال بالشبكة أبداً)."""
import json
import unittest
from datetime import date
from unittest.mock import patch

from backend.agent.agent_loop import execute_tool_request, store_tool_result
from backend.agent.explanations import build_plan_explanations
from backend.agent.plan_critic import CONCERN_TYPES, review_plan, verify_concern
from backend.agent.state_rules import check_tool_allowed
from backend.agent.tool_registry import (FORCED_ARGUMENT_NAMES, TOOL_FUNCTIONS, TOOL_SCHEMAS,
                                         build_forced_arguments)
from tests.fake_claude import FakeClient, ScriptedClient, text_response, tool_call_block
from tests.test_agent import (AS_OF, PLAN_LINES, PLAN_NOTICE, RAW, AgentTestCase)
from types import SimpleNamespace

TODAY = date(2026, 11, 1)


def make_row(site, lot, expiry, qty=100, **changes):
    return {"site": site, "product": "Amoxicillin", "strength": "500 mg", "form": "Capsules",
            "lot": lot, "qty": qty, "expiry": expiry, "daily_demand": 0, **changes}


ROWS = [make_row("Warehouse", "B311", "2027-09", 120), make_row("Warehouse", "B900", "2026-12", 50),
        make_row("Branch C", "B311", "2027-09", 50, daily_demand=6),
        make_row("Branch C", "X1", "2027-09", 50, product="Ibuprofen", strength="200 mg", form="Tablets")]
PLAN = [{"line_id": "L1", "from": "Warehouse", "to": "Branch A", "lot": "B311", "qty": 40, "expiry": "2027-09", "reason": "t"},
        {"line_id": "L2", "from": "Warehouse", "to": "Branch B", "lot": "B900", "qty": 10, "expiry": "2026-12", "reason": "t"},
        {"line_id": "L3", "from": "Branch C", "to": "Branch B", "lot": "X1", "qty": 10, "expiry": "2027-09", "reason": "t"}]
UNCOVERED = [{"site": "Branch B", "missing_qty": 30}]
CASE = {"plan": PLAN, "uncovered": UNCOVERED, "notice": PLAN_NOTICE}


def concern(concern_type, line_id="", site="", detail="d"):
    return {"line_id": line_id, "site": site, "concern_type": concern_type, "detail": detail}


def critique_response(concerns):
    return text_response(json.dumps({"concerns": concerns}))


class VerifyConcernTests(unittest.TestCase):
    def verify(self, item):
        return verify_concern(item, CASE, ROWS, TODAY, [])

    def test_short_shelf_life_confirmed_and_false_claim_dismissed(self):
        self.assertTrue(self.verify(concern("short_shelf_life", "L2"))[0])
        confirmed, evidence = self.verify(concern("short_shelf_life", "L1"))
        self.assertFalse(confirmed)
        self.assertIn("2027-09", evidence)

    def test_source_below_reserve(self):
        big_plan = [{**PLAN[0], "qty": 120}]
        case = {**CASE, "plan": big_plan}
        self.assertTrue(verify_concern(concern("source_below_reserve", "L1"), case, ROWS, TODAY)[0])
        self.assertFalse(self.verify(concern("source_below_reserve", "L1"))[0])

    def test_site_still_short(self):
        self.assertTrue(self.verify(concern("site_still_short", site="Branch B"))[0])
        self.assertFalse(self.verify(concern("site_still_short", site="Branch A"))[0])

    def test_wrong_product(self):
        self.assertTrue(self.verify(concern("wrong_product", "L3"))[0])
        self.assertFalse(self.verify(concern("wrong_product", "L1"))[0])

    def test_unknown_type_or_line_not_confirmed(self):
        self.assertFalse(self.verify(concern("made_up", "L1"))[0])
        self.assertFalse(self.verify(concern("short_shelf_life", "L99"))[0])


class ReviewPlanTests(unittest.TestCase):
    def review(self, concerns):
        client = FakeClient(critique_response(concerns))
        with patch("backend.agent.plan_critic.get_inventory_rows", return_value=ROWS):
            result = review_plan("c", PLAN, [], UNCOVERED, PLAN_NOTICE, [], TODAY, client)
        return result, client

    def test_confirmed_and_dismissed_with_arabic_summary(self):
        result, client = self.review([concern("short_shelf_life", "L2"),
                                      concern("short_shelf_life", "L1")])
        self.assertEqual(result["concerns_raised"], 2)
        self.assertEqual([item["line_id"] for item in result["confirmed"]], ["L2"])
        self.assertIn("evidence", result["confirmed"][0])
        self.assertEqual([item["line_id"] for item in result["dismissed"]], ["L1"])
        self.assertIn("reason", result["dismissed"][0])
        self.assertEqual(result["summary_ar"], "راجع صيدلي ثانٍ الخطة: 2 ملاحظة، تأكدت 1 ورُفضت 1.")
        schema = client.calls[0]["output_config"]["format"]["schema"]
        self.assertEqual(schema["properties"]["concerns"]["items"]["properties"]["concern_type"]["enum"],
                         CONCERN_TYPES)
        self.assertIn("<plan_data>", client.calls[0]["messages"][0]["content"])

    def test_unknown_type_dismissed(self):
        result, _ = self.review([concern("medical_advice", "L1")])
        self.assertEqual((len(result["confirmed"]), len(result["dismissed"])), (0, 1))

    def test_empty_critique(self):
        result, _ = self.review([])
        self.assertEqual(result["concerns_raised"], 0)
        self.assertEqual(result["confirmed"] + result["dismissed"], [])
        self.assertIn("لا ملاحظات", result["summary_ar"])

    def test_claude_failure_raises_runtime_error(self):
        with self.assertRaises(RuntimeError):
            review_plan("c", PLAN, [], [], PLAN_NOTICE, [], TODAY, FakeClient(error=ValueError("down")))

    def test_empty_plan_makes_no_call(self):
        client = FakeClient(critique_response([]))
        result = review_plan("c", [], [], [], PLAN_NOTICE, [], TODAY, client)
        self.assertEqual(client.calls, [])
        self.assertEqual(result["concerns_raised"], 0)


class WiringTests(AgentTestCase):
    def test_registered_and_allowed_in_planning_only(self):
        self.assertIn("review_plan", TOOL_FUNCTIONS)
        schema = next(tool for tool in TOOL_SCHEMAS if tool["name"] == "review_plan")
        self.assertEqual(list(schema["input_schema"]["properties"]), ["case_id"])
        self.assertTrue(check_tool_allowed("planning", "review_plan")[0])
        self.assertFalse(check_tool_allowed("matching", "review_plan")[0])
        self.assertEqual(FORCED_ARGUMENT_NAMES["review_plan"],
                         ["case_id", "plan", "impact", "uncovered", "notice", "suspended", "today", "client"])

    def test_forced_arguments_carry_case_values(self):
        case = self.case_in_state("planning", notice=PLAN_NOTICE, plan=PLAN_LINES, uncovered=UNCOVERED)
        forced = build_forced_arguments(case, "review_plan", "CLIENT")
        self.assertEqual(forced["plan"], PLAN_LINES)
        self.assertEqual(forced["uncovered"], UNCOVERED)
        self.assertEqual(forced["impact"], [])

    def test_execute_stores_review_counts_usage_and_new_plan_resets(self):
        case = self.case_in_state("planning", notice=PLAN_NOTICE, plan=PLAN_LINES)
        client = ScriptedClient([critique_response([concern("site_still_short", site="Nowhere")])])
        request = SimpleNamespace(name="review_plan", input={"case_id": "x"}, id="t")
        _, is_error = execute_tool_request(case, request, client, set())
        self.assertFalse(is_error)
        self.assertEqual(case["plan_review"]["concerns_raised"], 1)
        self.assertEqual(case["usage"]["calls"], 1)
        store_tool_result(case, "propose_plan", {}, {"lines": [], "uncovered": []})
        self.assertIsNone(case["plan_review"])

    def test_new_case_and_planning_entry_reset(self):
        case = self.case_in_state("awaiting_confirmation")
        self.assertIsNone(case["plan_review"])
        case["plan_review"] = {"summary_ar": "x"}
        from backend.agent.case_lifecycle import apply_transition
        apply_transition(case, "planning", "user", "t")
        self.assertIsNone(case["plan_review"])

    def test_explanations_include_review_lines(self):
        review = {"summary_ar": "ملخص", "confirmed": [{"concern_type": "short_shelf_life", "evidence": "دليل"}]}
        case = self.case_in_state("planning", notice=PLAN_NOTICE, plan=PLAN_LINES, plan_review=review)
        explained = build_plan_explanations(case, ROWS, TODAY)
        self.assertEqual(explained["review"][0], "ملخص")
        self.assertEqual(len(explained["review"]), 2)
        case["plan_review"] = None
        self.assertNotIn("review", build_plan_explanations(case, ROWS, TODAY))


if __name__ == "__main__":
    unittest.main()
