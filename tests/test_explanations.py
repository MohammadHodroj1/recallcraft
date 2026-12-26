"""اختبارات شروح "لماذا" وفحص الأرقام في ملخصات Claude (بعميل مبرمج، بلا اتصال)."""
from backend.agent.agent import confirm_lines, new_case, run_step, run_until_wait
from backend.agent.explanations import (
    build_explanations,
    explain_match_line,
    explain_matching_summary,
    explain_uncovered,
)
from backend.agent.verify_numbers import (
    collect_case_numbers,
    extract_numbers,
    find_invented_numbers,
)
from backend.shared_sample import load_sample_case
from tests.fake_claude import ScriptedClient, parse_response, tool_use_response
from tests.test_agent import (
    AS_OF,
    MATCHING_SCRIPT,
    PLAN_NOTICE,
    PLANNING_SCRIPT,
    RAW,
    SUMMARY,
    AgentTestCase,
    rejection_details,
)

SAMPLE_LINES = load_sample_case()["lines"]


def finish_with(summary, next_state="awaiting_confirmation"):
    return tool_use_response("finish_step", {"next_state": next_state, "reason": "test",
                                             "summary_ar": summary})


def matching_steps():
    """الخطوات قبل finish_step في حالة matching."""
    return [tool_use_response("parse_notice", {}), parse_response(1),
            tool_use_response("find_matches", {})]


class MatchExplanationTests(AgentTestCase):
    def test_excluded_line_says_same_lot_but_different_product(self):
        text = explain_match_line(SAMPLE_LINES[2], PLAN_NOTICE)
        self.assertIn("نفس الدفعة B204 لكن المستحضر Syrup 250 mg وليس Capsules 500 mg", text)

    def test_matched_line_mentions_lot_and_quantity(self):
        text = explain_match_line(SAMPLE_LINES[0], PLAN_NOTICE)
        self.assertIn("B204", text)
        self.assertIn("40", text)

    def test_review_line_lists_failed_checks(self):
        line = {**SAMPLE_LINES[0], "decision": "review", "evidence": [
            {"check": "form", "ok": False, "detail": "الشكل غير واضح"}]}
        self.assertIn("الشكل غير واضح", explain_match_line(line, PLAN_NOTICE))

    def test_matching_summary_counts_sites_and_quantity(self):
        text = explain_matching_summary(SAMPLE_LINES)
        self.assertIn("3 مواقع", text)
        self.assertIn("170 علبة", text)

    def test_uncovered_sentence_has_site_and_missing_quantity(self):
        sentences = explain_uncovered([{"site": "Branch B", "missing_qty": 50}])
        self.assertIn("Branch B", sentences[0])
        self.assertIn("50", sentences[0])
        self.assertEqual(explain_uncovered([]), [])


class PlanExplanationTests(AgentTestCase):
    def case_with_plan(self):
        case = new_case(RAW, as_of=AS_OF)
        run_until_wait(case, ScriptedClient(MATCHING_SCRIPT))
        confirm_lines(case, [line["row_ref"] for line in case["lines"] if line["decision"] == "matched"])
        run_until_wait(case, ScriptedClient(PLANNING_SCRIPT))
        return case

    def test_reference_plan_shows_days_before_and_after(self):
        case = self.case_with_plan()
        lines = case["explanations"]["plan"]["lines"]
        self.assertIn("1.9", lines["L1"])
        self.assertIn("6.9", lines["L1"])
        self.assertIn("2.0", lines["L2"])
        self.assertIn("7.0", lines["L2"])
        self.assertIn("Warehouse", lines["L1"])
        self.assertIn("B311", lines["L1"])
        self.assertEqual(case["explanations"]["plan"]["uncovered"], [])

    def test_matching_explanations_keyed_by_row_ref(self):
        case = self.case_with_plan()
        matching = case["explanations"]["matching"]
        self.assertEqual(set(matching["lines"]), {line["row_ref"] for line in case["lines"]})
        self.assertIn("170", matching["summary"])

    def test_only_sections_with_data_are_built(self):
        case = new_case(RAW, as_of=AS_OF)
        self.assertEqual(build_explanations(case, [], None), {})
        self.assertEqual(case["explanations"], {})
        self.assertEqual(case["summaries"], {})


class ExtractNumbersTests(AgentTestCase):
    def test_ascii_and_arabic_digits(self):
        self.assertEqual(extract_numbers("٣ مواقع و١٫٩ يوم و٤٠ علبة"), ["3", "1.9", "40"])
        self.assertEqual(extract_numbers("۱۲ و 7"), ["12", "7"])

    def test_decimals_dates_and_lots_are_numbers(self):
        self.assertEqual(extract_numbers("6.9 و 2027-09 و B204"), ["6.9", "2027", "9", "204"])
        self.assertEqual(extract_numbers("2.0 و 1.96"), ["2", "1.96"])

    def test_case_numbers_ignore_hashes_and_summaries(self):
        case = {"plan": [{"qty": 40}], "snapshot_hash": "77abc", "summaries": {"matching": "ملخص 88"}}
        self.assertEqual(collect_case_numbers(case), {"40"})
        self.assertEqual(find_invented_numbers("نقل 40 و 77 و٨٨", case), ["77", "88"])


class SummaryGuardTests(AgentTestCase):
    def test_invented_number_rejected_then_corrected_summary_accepted(self):
        case = new_case(RAW, as_of=AS_OF)
        client = ScriptedClient(matching_steps() + [
            finish_with("الدفعة موجودة في 99 موقعاً."),
            finish_with("الدفعة موجودة في 3 مواقع والمجموع 170 علبة.")])
        run_step(case, client)
        self.assertIn("99", rejection_details(case)[0])
        self.assertEqual(case["state"], "awaiting_confirmation")
        self.assertEqual(case["summaries"]["matching"], "الدفعة موجودة في 3 مواقع والمجموع 170 علبة.")

    def test_missing_or_empty_summary_rejected(self):
        case = new_case(RAW, as_of=AS_OF)
        no_summary = tool_use_response("finish_step", {"next_state": "awaiting_confirmation",
                                                       "reason": "test"})
        client = ScriptedClient(matching_steps() + [no_summary, finish_with("   "), finish_with(SUMMARY)])
        run_step(case, client)
        self.assertEqual(len(rejection_details(case)), 2)
        self.assertIn("summary_ar is required", rejection_details(case)[0])
        self.assertEqual(case["state"], "awaiting_confirmation")

    def test_summaries_stored_per_state(self):
        case = new_case(RAW, as_of=AS_OF)
        run_until_wait(case, ScriptedClient(MATCHING_SCRIPT))
        confirm_lines(case, [line["row_ref"] for line in case["lines"] if line["decision"] == "matched"])
        run_until_wait(case, ScriptedClient(PLANNING_SCRIPT))
        self.assertEqual(case["summaries"], {"matching": SUMMARY, "planning": SUMMARY})

    def test_numbers_not_in_this_case_are_rejected(self):
        case = new_case(RAW, as_of=AS_OF)
        client = ScriptedClient(matching_steps() + [finish_with("تغطية 1.9 ثم 6.9 يوم.")])
        run_step(case, client)
        self.assertEqual(case["state"], "matching")  # 1.9 و6.9 ليستا في هذه الحالة بعد
        self.assertIn("1.9", rejection_details(case)[0])

    def test_schema_requires_summary_ar(self):
        case = new_case(RAW, as_of=AS_OF)
        client = ScriptedClient(matching_steps() + [finish_with(SUMMARY)])
        run_step(case, client)
        finish_schema = client.calls[0]["tools"][-1]
        self.assertIn("summary_ar", finish_schema["input_schema"]["required"])
        self.assertIn("summary_ar", client.calls[0]["system"][0]["text"])
