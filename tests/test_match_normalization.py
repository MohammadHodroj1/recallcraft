"""صيغ البلاغ المختلفة على المخزون الحقيقي: الدفعة والعربية والاختصارات، دون تخفيف أمان التركيز."""
import unittest

from backend.data.tools import find_matches

AMOX = {"product": "Amoxicillin", "strength": "500 mg", "form": "Capsules"}
REFERENCE = {"branch_A.csv:2", "branch_B.csv:2", "warehouse.csv:2"}  # 40 + 70 + 60 = 170


def kept(notice: dict, decision: str) -> set:
    return {row["row_ref"] for row in find_matches("T", notice) if row["decision"] == decision}


class LotFormatTests(unittest.TestCase):
    def test_slash_and_lowercase_lot_matches_like_the_parser(self):
        self.assertEqual(kept({**AMOX, "lots": ["b/204"]}, "matched"), REFERENCE)

    def test_unicode_dashes_match(self):
        matched = kept({**AMOX, "lots": ["B–204", "B‑311"]}, "matched")
        self.assertEqual(len(matched), 7)

    def test_russian_and_greek_letters_that_look_identical_match(self):
        for lot in ("\u0412-204", "\u0392-204"):  # В روسية، Β يونانية
            with self.subTest(lot=ascii(lot)):
                self.assertEqual(kept({**AMOX, "lots": [lot]}, "matched"), REFERENCE)


class WordingTests(unittest.TestCase):
    def test_arabic_notice_goes_to_review_and_syrup_stays_excluded(self):
        notice = {"product": "أموكسيسيلين", "strength": "500 ملغ", "form": "كبسولات", "lots": ["B-204"]}
        self.assertEqual(kept(notice, "review"), REFERENCE)
        self.assertEqual(kept(notice, "matched"), set())

    def test_mixed_arabic_and_english_names_require_review(self):
        notice = {"product": "أموكسيسيلين Amoxicillin", "strength": "500 mg",
                  "form": "كبسولات Capsules", "lots": ["B-204"]}
        self.assertEqual(kept(notice, "review"), REFERENCE)

    def test_extra_arabic_product_or_extra_form_requires_review(self):
        for fields in ({"product": "Amoxicillin كلافولانيك"}, {"form": "Capsules Syrup"}):
            with self.subTest(fields=fields):
                self.assertEqual(kept({**AMOX, **fields, "lots": ["B204"]}, "review"), REFERENCE)

    def test_misspelled_name_goes_to_review(self):
        notice = {"product": "Amoxicilin", "strength": "500mg", "form": "caps", "lots": ["b 204"]}
        self.assertEqual(kept(notice, "review"), REFERENCE)

    def test_close_strength_is_never_relaxed(self):
        notice = {**AMOX, "strength": "1000 mg", "lots": ["B-204"]}
        self.assertEqual(kept(notice, "matched") | kept(notice, "review"), set())


if __name__ == "__main__":
    unittest.main()
