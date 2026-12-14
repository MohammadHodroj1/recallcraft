import csv
import tempfile
import unittest
from pathlib import Path
from datetime import date
from unittest.mock import patch

from backend.data.tools import compute_impact, find_matches


class ComputeImpactTests(unittest.TestCase):
    def test_shortage_date_uses_supplied_case_date(self):
        notice = {"product": "Amoxicillin", "strength": "500 mg",
                  "form": "Capsules", "lots": ["B204"]}
        refs = [row["row_ref"] for row in find_matches("case", notice) if row["decision"] == "matched"]
        rows = {row["site"]: row for row in compute_impact("case", notice, refs, today=date(2026, 12, 1))}
        self.assertEqual(rows["Branch A"]["shortage_date"], "2026-12-03")

    def test_reference_and_unconfirmed_exact_match(self):
        notice = {"product": "Amoxicillin 500 mg Capsules", "strength": "500 mg",
                  "form": "Capsules", "lots": ["B-204"]}
        matches = find_matches("case", notice)
        refs = [row["row_ref"] for row in matches if row["decision"] == "matched"]
        rows = {row["site"]: row for row in compute_impact("case", notice, refs)}
        self.assertEqual((rows["Branch A"]["available"], rows["Branch A"]["days_cover"]), (15, 1.9))
        self.assertEqual((rows["Branch B"]["available"], rows["Branch B"]["days_cover"]), (20, 2.0))
        self.assertEqual((rows["Branch C"]["available"], rows["Branch C"]["days_cover"]), (50, 8.3))
        self.assertIsNone(rows["Warehouse"]["days_cover"])
        self.assertIsNone(rows["Warehouse"]["below_threshold"])
        partial = {row["site"]: row for row in compute_impact("case", notice, refs[1:])}
        # الدفعة المسحوبة غير المؤكدة لا تُحسب متاحة: نفس سياسة المخطط (لا 6.9 هنا و1.9 هناك)
        self.assertEqual(partial["Branch A"]["available"], rows["Branch A"]["available"])
        self.assertEqual(partial["Branch A"]["dispensed_before_stop"], 0)

    def test_other_notice_dispensing_and_review(self):
        notice = {"product": "Paracetamol", "strength": "500 mg", "form": "Tablets", "lots": ["P100"]}
        rows = find_matches("case", notice)
        confirmed = [row["row_ref"] for row in rows if row["decision"] in ("matched", "review")]
        review_ref = next(row["row_ref"] for row in rows if row["decision"] == "review")
        with self.assertRaisesRegex(ValueError, "requires review"):
            compute_impact("case", notice, [ref for ref in confirmed if ref != review_ref])
        impact = {row["site"]: row for row in compute_impact("case", notice, confirmed)}
        self.assertEqual((impact["Branch A"]["available"], impact["Branch A"]["dispensed_before_stop"]), (45, 3))
        self.assertEqual((impact["Branch D"]["available"], impact["Branch D"]["dispensed_before_stop"]), (42, 2))
        accepted = [ref for ref in confirmed if ref != review_ref]
        rejected = {row["site"]: row for row in compute_impact("case", notice, accepted, [review_ref])}
        self.assertEqual(rejected["Branch D"]["available"], 60)

    def test_missing_case_data_and_invalid_reference(self):
        with self.assertRaises(ValueError):
            compute_impact("unknown")
        notice = {"product": "Amoxicillin", "strength": "500 mg", "form": "Capsules", "lots": ["B204"]}
        with self.assertRaises(ValueError):
            compute_impact("case", notice, ["missing.csv:2"])

    def test_threshold_uses_unrounded_coverage(self):
        notice = {"product": "Drug", "strength": "1 mg", "form": "Tablet", "lots": ["X"]}
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "stock.csv"
            with path.open("w", encoding="utf-8", newline="") as file:
                writer = csv.writer(file)
                writer.writerow(["site", "product", "strength", "form", "lot", "qty", "expiry", "daily_demand", "dispensed_before_stop"])
                writer.writerow(["A", "Drug", "1 mg", "Tablet", "X", 1, "2028-01", 20, 0])
                writer.writerow(["A", "Drug", "1 mg", "Tablet", "Y", 99, "2028-01", 20, 0])
            with patch("backend.data.tools.INVENTORY_DIR", Path(directory)):
                result = compute_impact("case", notice, ["stock.csv:2"])[0]
            self.assertEqual(result["days_cover"], 5.0)
            self.assertTrue(result["below_threshold"])


if __name__ == "__main__":
    unittest.main()
