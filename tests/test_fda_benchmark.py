"""اختبارات معيار FDA بلا شبكة وبلا Claude."""
import unittest

from backend.agent.benchmarks.fda_benchmark import (
    ANALYSIS_MARKER,
    build_notice_text,
    classify_missing,
    compare_runs,
    extract_expected_lots,
    pick_verdict,
    render_analysis_markdown,
    run_stability,
    score_record,
    summarize_rows,
    summarize_stability,
    tabulate_missing,
    text_evidence,
    write_analysis_sections,
)


class ExtractExpectedLotsTests(unittest.TestCase):
    def test_lot_hash_with_expiry(self):
        self.assertEqual(extract_expected_lots("Lot #: 23A456, Exp 03/2026"), ["23A456"])

    def test_several_lots_comma_separated(self):
        self.assertEqual(extract_expected_lots("Lot Numbers: AB1234, AB1235 and AB1236; Exp 01/2027"),
                         ["AB1234", "AB1235", "AB1236"])

    def test_lot_no_and_ndc_stop(self):
        self.assertEqual(extract_expected_lots("NDC 12345-678-90, Lot No. 5K0022 EXP 11/2025"), ["5K0022"])

    def test_multiple_labels(self):
        self.assertEqual(extract_expected_lots("Lot: X1001 Exp 05/25; Lot: X1002 Exp 06/25"), ["X1001", "X1002"])

    def test_no_lot_label_gives_empty(self):
        self.assertEqual(extract_expected_lots("See package insert, UPC 0123456789"), [])

    def test_empty_input(self):
        self.assertEqual(extract_expected_lots(None), [])


class BuildNoticeTextTests(unittest.TestCase):
    def test_labelled_lines(self):
        text = build_notice_text({"product_description": "Metformin 500 mg tablets", "code_info": "Lot 123456",
                                  "reason_for_recall": "Contamination", "classification": "Class II",
                                  "recalling_firm": "Acme Pharma"})
        self.assertIn("Product: Metformin 500 mg tablets", text)
        self.assertIn("Lot / Code information: Lot 123456", text)
        self.assertIn("Recalling firm: Acme Pharma", text)

    def test_missing_fields_skipped(self):
        self.assertNotIn("Classification", build_notice_text({"product_description": "X", "code_info": "Lot 1234"}))


class ScoreRecordTests(unittest.TestCase):
    CODE = "Lot #: AB-1234, AB-1235, Exp 03/2026"

    def test_all_correct_with_normalization(self):
        score = score_record({"lots": ["ab1234", "AB 1235"], "product": "X"}, ["AB-1234", "AB-1235"], self.CODE)
        self.assertTrue(score["lots_correct"])
        self.assertFalse(score["lots_partial"])
        self.assertEqual(score["lots_wrong"], 0)
        self.assertTrue(score["product_found"])

    def test_partial(self):
        score = score_record({"lots": ["AB-1234"]}, ["AB-1234", "AB-1235"], self.CODE)
        self.assertTrue(score["lots_partial"])
        self.assertFalse(score["lots_correct"])
        self.assertEqual(pick_verdict(score), "partial")

    def test_wrong_lot_not_in_source(self):
        score = score_record({"lots": ["ZZ9999"]}, ["AB-1234"], self.CODE)
        self.assertEqual(score["lots_wrong"], 1)
        self.assertEqual(pick_verdict(score), "WRONG LOT")

    def test_clarification_and_no_ground_truth(self):
        score = score_record({"lots": [], "needs_clarification": True}, [], "see insert")
        self.assertTrue(score["asked_clarification"])
        self.assertFalse(score["has_ground_truth"])
        self.assertEqual(pick_verdict(score), "no ground truth")

    def test_missed(self):
        score = score_record({"lots": []}, ["AB-1234"], self.CODE)
        self.assertEqual(pick_verdict(score), "missed")

    def test_summary_percentages(self):
        good = score_record({"lots": ["AB1234"], "product": "X"}, ["AB1234"], "AB1234")
        bad = score_record({"lots": []}, ["AB1234"], "AB1234")
        totals = summarize_rows([{"score": good}, {"score": bad}])
        self.assertEqual(totals["lots_correct"], 1)
        self.assertEqual(totals["lots_correct_pct"], 50.0)


class ClassifyMissingTests(unittest.TestCase):
    def test_absent_when_no_pattern_in_text(self):
        parsed = {"missing": ["strength", "form"], "rejected": []}
        reasons = classify_missing(parsed, "Product: foamgle Mouthwash Super Mint\nLot: EF10A")
        self.assertEqual(reasons["strength"], "absent_in_text")
        self.assertEqual(reasons["form"], "not_extracted")  # كلمة mouthwash موجودة

    def test_not_extracted_when_pattern_exists(self):
        reasons = classify_missing({"missing": ["strength"], "rejected": []}, "Product: Dasatinib Tablets, 100 mg")
        self.assertEqual(reasons["strength"], "not_extracted")

    def test_rejected_by_verify_quotes(self):
        parsed = {"missing": ["form"], "rejected": [{"field": "form", "reason": "quote_not_in_notice"}]}
        self.assertEqual(classify_missing(parsed, "Tablets")["form"], "rejected:quote_not_in_notice")

    def test_range_too_large(self):
        parsed = {"missing": ["lots"], "rejected": [{"field": "lots", "reason": "range_too_large"}]}
        self.assertEqual(classify_missing(parsed, "Lot 1 through 900")["lots"], "range_too_large")

    def test_text_evidence_arabic_and_percent(self):
        self.assertTrue(text_evidence("strength", "التركيز 500 ملغ"))
        self.assertTrue(text_evidence("strength", "benzoyl peroxide 10%"))
        self.assertFalse(text_evidence("strength", "Lot 123456"))

    def test_tabulate(self):
        table = tabulate_missing([{"strength": "absent_in_text", "form": "rejected:x"}, {}, {"strength": "absent_in_text"}])
        self.assertEqual(table["records"], 3)
        self.assertEqual(table["records_with_missing"], 2)
        self.assertEqual(table["by_field"], {"strength": 2, "form": 1})
        self.assertEqual(table["by_reason"], {"absent_in_text": 2, "rejected": 1})
        self.assertEqual(table["by_pair"]["strength|absent_in_text"], 2)


class StabilityTests(unittest.TestCase):
    def _run(self, lots=("A1",), strength="5 mg", clar=False):
        return {"product": "X", "strength": strength, "form": "tablets", "lots": list(lots),
                "lots_normalized": [lot.upper() for lot in lots], "needs_clarification": clar}

    def test_identical_runs(self):
        flags = compare_runs([self._run(), self._run(), self._run()])
        self.assertTrue(all(flags.values()))

    def test_detects_difference_per_field(self):
        flags = compare_runs([self._run(), self._run(strength=None, clar=True), self._run()])
        self.assertFalse(flags["strength"])
        self.assertFalse(flags["needs_clarification"])
        self.assertTrue(flags["lots"])
        self.assertTrue(flags["product"])

    def test_whitespace_and_case_of_lots_ignored(self):
        a, b = self._run(), self._run()
        b["lots_normalized"] = ["A1"]
        b["strength"] = "5  mg"
        self.assertTrue(all(compare_runs([a, b]).values()))

    def test_summary(self):
        same = compare_runs([self._run(), self._run()])
        diff = compare_runs([self._run(), self._run(lots=("B2",))])
        summary = summarize_stability({"a": same, "b": diff})
        self.assertEqual(summary["fully_identical_records"], 1)
        self.assertEqual(summary["per_field"]["lots"], 1)
        self.assertEqual(summary["overall_pct"], 90.0)  # 9 من 10 خلايا

    def test_run_stability_with_fake_parser(self):
        from unittest import mock
        calls = []

        def fake_parse(name, text, client=None):
            calls.append(name)
            return self._run()

        with mock.patch("backend.agent.benchmarks.fda_benchmark.parse_notice", fake_parse):
            result = run_stability({"n1": "t1", "n2": "t2"}, 3, client=None, first_runs={"n1": self._run()})
        self.assertEqual(len(calls), 5)  # n1 يحتاج 2 فقط
        self.assertEqual(result["calls"], 5)
        self.assertEqual(result["summary"]["overall_pct"], 100.0)


class AnalysisDocTests(unittest.TestCase):
    def test_render_and_replace_sections(self):
        import tempfile
        from pathlib import Path
        clar = tabulate_missing([{"strength": "absent_in_text"}])
        stab = run_stability.__globals__["summarize_stability"]({"a": {f: True for f in (
            "lots", "product", "strength", "form", "needs_clarification")}})
        stability = {"repeat": 5, "inputs": 1, "calls": 4, "per_input": {"a": {f: True for f in (
            "lots", "product", "strength", "form", "needs_clarification")}}, "summary": stab}
        markdown = render_analysis_markdown(clar, stability, {"cost_note": "$0.01"})
        self.assertIn(ANALYSIS_MARKER, markdown)
        self.assertIn("## Stability (5 runs)", markdown)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "b.md"
            path.write_text("# T\n\n## Limitations\n- x\n", encoding="utf-8")
            write_analysis_sections(markdown, path)
            write_analysis_sections(markdown, path)  # مرتان لا تكرران القسم
            text = path.read_text(encoding="utf-8")
        self.assertEqual(text.count(ANALYSIS_MARKER), 1)
        self.assertIn("## Limitations", text)


if __name__ == "__main__":
    unittest.main()
