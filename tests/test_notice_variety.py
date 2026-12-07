"""Offline checks for the varied notice files (no network)."""
import os
import unittest

from backend.agent.notice_parser import expand_lots, normalize_lot

NOTICES_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                           "backend", "agent", "notices")
FILES = ["case7_arabic_full.txt", "case8_brand_misspelled.txt", "case9_table_format.txt",
         "case10_other_drug_no_stock.txt", "case11_email_forward.txt", "case12_ambiguous_lot.txt"]


class NoticeVariety(unittest.TestCase):
    def test_files_valid(self):
        for name in FILES:
            path = os.path.join(NOTICES_DIR, name)
            self.assertTrue(os.path.exists(path), name)
            with open(path, "rb") as f:
                text = f.read().decode("utf-8")
            self.assertLess(len(text), 1500, name)

    def test_normalize_lot_variants(self):
        for raw in ("B-٢٠٤", "B–204", "B‑204", "b 204", "B204", "B-204"):
            self.assertEqual(normalize_lot(raw), "B204", raw)
        self.assertEqual(normalize_lot("B‑311"), "B311")
        self.assertEqual(normalize_lot("B 999"), "B999")

    def test_expand_lots_keeps_listed_lots(self):
        lots, too_large = expand_lots(["B–204", "B‑311", "B 999"])
        self.assertFalse(too_large)
        self.assertEqual([normalize_lot(x) for x in lots], ["B204", "B311", "B999"])

    def test_lot_present_in_files(self):
        def read(n):
            with open(os.path.join(NOTICES_DIR, n), encoding="utf-8") as f:
                return f.read()
        self.assertIn("B-٢٠٤", read(FILES[0]))
        self.assertIn("b 204", read(FILES[1]))
        self.assertIn("B–204", read(FILES[2]))
        self.assertIn("MH-5521", read(FILES[3]))
        self.assertIn("https://example.test/recall", read(FILES[4]))
        self.assertNotRegex(read(FILES[5]), r"[A-Za-z]-?\d{3}")


if __name__ == "__main__":
    unittest.main()
