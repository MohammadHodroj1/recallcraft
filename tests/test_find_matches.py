import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from backend.data.tools import find_matches


class FindMatchesTests(unittest.TestCase):
    def test_reference_case_and_full_product_name(self):
        notice = {"product": "Amoxicillin 500 mg Capsules", "strength": "500 mg",
                  "form": "Capsules", "lots": ["B-204"]}
        rows = find_matches("reference", notice)
        matched = {(row["site"], row["qty"]) for row in rows if row["decision"] == "matched"}
        self.assertEqual(matched, {("Branch A", 40), ("Branch B", 70), ("Warehouse", 60)})
        syrup = next(row for row in rows if row["site"] == "Branch C" and row["lot"] == "B204")
        self.assertEqual(syrup["decision"], "excluded")

    def test_different_notice_and_similar_lot(self):
        notice = {"product": "paracetamol", "strength": "500 mg", "form": "tablets", "lots": ["P100"]}
        rows = find_matches("other", notice)
        similar = next(row for row in rows if row["lot"] == "P1O0")
        self.assertEqual(similar["decision"], "review")
        self.assertIn("O", similar["evidence"][-1]["detail"])
        self.assertEqual({row["site"] for row in rows if row["decision"] == "matched"},
                         {"Branch A", "Branch B", "Warehouse"})

    def test_letter_that_looks_like_a_digit_is_reviewed_never_dropped_or_matched(self):
        pairs = [("8-204", "B204"), ("B-Z04", "B204"), ("I-388", "1388"), ("L-388", "1388"),
                 ("S5-10", "5510"), ("G-77", "677"), ("O-984", "0984")]
        for written, stocked in pairs:
            with self.subTest(written=written), tempfile.TemporaryDirectory() as directory:
                Path(directory, "stock.csv").write_text("site,product,strength,form,lot,qty,expiry\n"
                                                        f"A,Drug,1 mg,Tablet,{stocked},2,2028-01\n", encoding="utf-8")
                notice = {"product": "Drug", "strength": "1 mg", "form": "Tablet", "lots": [written]}
                with patch("backend.data.tools.INVENTORY_DIR", Path(directory)):
                    row = find_matches("case", notice)[0]
                self.assertEqual(row["decision"], "review")
                self.assertIn(stocked, row["evidence"][-1]["detail"])

    def test_different_digit_is_still_a_different_lot(self):
        notice = {"product": "Amoxicillin", "strength": "500 mg", "form": "Capsules", "lots": ["B-264"]}
        self.assertTrue(all(row["decision"] == "excluded" for row in find_matches("case", notice)))

    def test_missing_information_requires_review(self):
        rows = find_matches("missing", {})
        self.assertTrue(rows)
        self.assertTrue(all(row["decision"] == "review" for row in rows))

    def test_reads_current_csv_on_each_call(self):
        notice = {"product": "Drug", "strength": "1 mg", "form": "Tablet", "lots": ["X1"]}
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "stock.csv"
            header = "site,product,strength,form,lot,qty,expiry\n"
            with patch("backend.data.tools.INVENTORY_DIR", Path(directory)):
                path.write_text(header + "A,Drug,1 mg,Tablet,X1,2,2028-01\n", encoding="utf-8")
                self.assertEqual(find_matches("case", notice)[0]["qty"], 2)
                path.write_text(header + "A,Drug,1 mg,Tablet,X1,9,2028-01\n", encoding="utf-8")
                self.assertEqual(find_matches("case", notice)[0]["qty"], 9)


if __name__ == "__main__":
    unittest.main()
