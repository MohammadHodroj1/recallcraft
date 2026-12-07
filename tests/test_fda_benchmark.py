"""اختبارات معيار FDA بلا شبكة وبلا Claude."""
import unittest

from backend.agent.benchmarks.fda_benchmark import (
    build_notice_text, extract_expected_lots, pick_verdict, score_record, summarize_rows)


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


if __name__ == "__main__":
    unittest.main()
