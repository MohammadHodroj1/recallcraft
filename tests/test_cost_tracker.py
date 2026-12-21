"""اختبارات تتبع التكلفة والكاش (بلا أي اتصال)."""
import os
import tempfile
import unittest
from types import SimpleNamespace

from backend.agent.agent import new_case, run_step
from backend.agent.agent_loop import ask_claude, mark_last_tool_cacheable
from backend.agent.cost_tracker import (
    CACHE_READ_MULTIPLIER,
    CACHE_WRITE_MULTIPLIER,
    build_empty_usage,
    estimate_case_cost,
    record_usage,
)
from backend.agent.tool_registry import TOOL_SCHEMAS, get_tool_schemas_for_state
from backend.agent.verify_numbers import collect_case_numbers
from tests.fake_claude import (
    ScriptedClient,
    make_usage,
    parse_response,
    tool_use_response,
)
from tests.test_agent import MATCHING_SCRIPT, RAW

MODEL = "claude-sonnet-5-5"


class RecordUsageTests(unittest.TestCase):
    def test_adds_up_all_four_counters_and_calls(self):
        case = {"usage": build_empty_usage()}
        response = SimpleNamespace(usage=make_usage(100, 20, 300, 50))
        record_usage(case, response, "x")
        record_usage(case, response, "x")
        self.assertEqual(case["usage"], {"calls": 2, "input_tokens": 200, "output_tokens": 40,
                                         "cache_creation_input_tokens": 600,
                                         "cache_read_input_tokens": 100})

    def test_missing_usage_counts_zero_and_never_crashes(self):
        case = {}
        record_usage(case, SimpleNamespace(), "x")
        record_usage(case, SimpleNamespace(usage=SimpleNamespace(input_tokens=7)), "x")
        record_usage(case, None, "x")
        self.assertEqual(case["usage"]["calls"], 3)
        self.assertEqual(case["usage"]["input_tokens"], 7)
        self.assertEqual(case["usage"]["cache_read_input_tokens"], 0)


class EstimateCostTests(unittest.TestCase):
    def test_cost_with_and_without_cache(self):
        case = {"usage": {"calls": 2, "input_tokens": 1000, "output_tokens": 500,
                          "cache_creation_input_tokens": 2000, "cache_read_input_tokens": 4000}}
        cost = estimate_case_cost(case, MODEL)
        with_cache = (1000 * 2 + 2000 * 2 * CACHE_WRITE_MULTIPLIER
                      + 4000 * 2 * CACHE_READ_MULTIPLIER + 500 * 10) / 1e6
        without_cache = (7000 * 2 + 500 * 10) / 1e6
        self.assertEqual(cost["usd"], round(with_cache, 4))
        self.assertEqual(cost["usd_without_cache"], round(without_cache, 4))
        self.assertGreater(cost["saved_percent"], 0)

    def test_empty_usage_is_free(self):
        self.assertEqual(estimate_case_cost({"usage": build_empty_usage()}, MODEL),
                         {"usd": 0.0, "usd_without_cache": 0.0, "saved_percent": 0.0})

    def test_usage_numbers_are_not_a_source_for_summary_numbers(self):
        case = {"usage": {"input_tokens": 98765}}
        self.assertNotIn("98765", collect_case_numbers(case))


class CacheControlTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        os.environ["RECALLCRAFT_CASES_DIR"] = self.temp_dir.name
        self.addCleanup(self.temp_dir.cleanup)
        self.addCleanup(os.environ.pop, "RECALLCRAFT_CASES_DIR", None)

    def test_last_tool_marked_without_mutating_originals(self):
        tools = get_tool_schemas_for_state("matching")
        marked = mark_last_tool_cacheable(tools)
        self.assertEqual(marked[-1]["cache_control"], {"type": "ephemeral"})
        self.assertNotIn("cache_control", tools[-1])
        self.assertTrue(all("cache_control" not in tool for tool in TOOL_SCHEMAS))
        self.assertTrue(all("cache_control" not in tool for tool in marked[:-1]))

    def test_ask_claude_sends_cached_system_and_records_usage(self):
        case = new_case(RAW)
        response = tool_use_response("find_matches")
        response.usage = make_usage(10, 5, 100, 0)
        client = ScriptedClient([response])
        ask_claude(client, case, [{"role": "user", "content": "x"}])
        sent = client.calls[0]
        self.assertEqual(sent["system"][0]["cache_control"], {"type": "ephemeral"})
        self.assertEqual(sent["tools"][-1]["cache_control"], {"type": "ephemeral"})
        self.assertEqual(case["usage"]["cache_creation_input_tokens"], 100)
        self.assertEqual(case["usage"]["calls"], 1)

    def test_parse_notice_call_usage_counts_too(self):
        case = new_case(RAW)
        responses = [tool_use_response("parse_notice"), parse_response(1)]
        responses[1].usage = make_usage(40, 30, 0, 0)
        client = ScriptedClient(responses + MATCHING_SCRIPT[2:])
        run_step(case, client)
        self.assertEqual(case["usage"]["calls"], len(client.calls))
        self.assertEqual(case["usage"]["input_tokens"], 40)


if __name__ == "__main__":
    unittest.main()


class BudgetCapTests(unittest.TestCase):
    """سقف الرصيد يوقف الوكيل قبل الاستدعاء، والتشغيل المسجل مستثنى."""

    def expensive(self, case_id="CASE-1", created_at=None):
        # مليون توكن مخرجات = 10$ بسعر النموذج الافتراضي
        from datetime import datetime, timezone
        return {"case_id": case_id, "created_at": created_at or datetime.now(timezone.utc).isoformat(),
                "usage": {"calls": 1, "output_tokens": 1_000_000}}

    def test_case_over_cap_is_refused_before_the_call(self):
        from unittest.mock import patch
        from backend.agent.cost_tracker import BudgetExceeded, check_budget
        with patch.dict("os.environ", {"RECALLCRAFT_OFFLINE": "", "RECALLCRAFT_CASE_USD_CAP": "1"}):
            with self.assertRaisesRegex(BudgetExceeded, "credit cap reached"):
                check_budget(self.expensive())

    def test_recorded_mode_never_hits_the_cap(self):
        from unittest.mock import patch
        from backend.agent.cost_tracker import check_budget
        with patch.dict("os.environ", {"RECALLCRAFT_OFFLINE": "1", "RECALLCRAFT_CASE_USD_CAP": "1"}):
            check_budget(self.expensive())

    def test_daily_cap_counts_only_cases_created_today(self):
        from unittest.mock import patch
        from backend.agent.cost_tracker import BudgetExceeded, check_budget
        fresh = {"case_id": "CASE-NEW", "usage": {}}
        old = self.expensive("CASE-OLD", "2020-01-01T00:00:00+00:00")
        with patch.dict("os.environ", {"RECALLCRAFT_OFFLINE": "", "RECALLCRAFT_DAILY_USD_CAP": "5"}):
            check_budget(fresh, [old])
            with self.assertRaises(BudgetExceeded):
                check_budget(fresh, [self.expensive("CASE-TODAY")])

    def test_zero_or_bad_cap_values(self):
        from unittest.mock import patch
        from backend.agent.cost_tracker import check_budget, read_cap
        with patch.dict("os.environ", {"RECALLCRAFT_OFFLINE": "", "RECALLCRAFT_CASE_USD_CAP": "0"}):
            check_budget(self.expensive())  # 0 يعطّل السقف
        with patch.dict("os.environ", {"RECALLCRAFT_CASE_USD_CAP": "abc"}):
            self.assertEqual(read_cap("RECALLCRAFT_CASE_USD_CAP", 1.0), 1.0)

    def test_caps_are_off_unless_set_in_settings(self):
        from unittest.mock import patch
        from backend.agent.cost_tracker import check_budget
        env = {"RECALLCRAFT_OFFLINE": "", "RECALLCRAFT_CASE_USD_CAP": "", "RECALLCRAFT_DAILY_USD_CAP": ""}
        with patch.dict("os.environ", env):
            check_budget(self.expensive(), [self.expensive("CASE-TODAY")])  # بدون إعداد: لا سقف
