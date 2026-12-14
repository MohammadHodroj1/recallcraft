"""حراس المراجعة: اسم RxNorm المعقول، ورفض أسطر matched بدفعات ليست في البلاغ."""
import unittest

from backend.agent.rxnorm_lookup import is_name_plausible
from backend.agent.state_rules import (
    check_transition_allowed,
    list_foreign_matched_lots,
)


class NamePlausibleTests(unittest.TestCase):
    def test_misspelled_name_is_accepted(self):
        self.assertTrue(is_name_plausible("Amoxicilin", "amoxicillin 500 MG Oral Capsule"))

    def test_unrelated_or_arabic_name_is_rejected(self):
        self.assertFalse(is_name_plausible("أموكسيسيلين", "incobotulinumtoxinA"))
        self.assertFalse(is_name_plausible("Metformin", "amoxicillin 500 MG Oral Capsule"))

    def test_international_name_matches_its_us_name(self):
        # باراسيتامول هو acetaminophen في RxNorm: نفس المادة، فلا يُرفض المرشح
        self.assertTrue(is_name_plausible("Paracetamol", "acetaminophen 500 MG Oral Tablet"))
        self.assertTrue(is_name_plausible("Salbutamol", "albuterol 0.09 MG/ACTUAT Metered Dose Inhaler"))
        # والقائمة لا تفتح الباب لدواء آخر
        self.assertFalse(is_name_plausible("Paracetamol", "ibuprofen 200 MG Oral Tablet"))


class ForeignLotGuardTests(unittest.TestCase):
    def make_case(self, lines):
        return {"state": "matching", "lines": lines,
                "notice": {"lots": ["B-٢٠٤"], "needs_clarification": False}}

    def test_lists_only_matched_lots_outside_notice(self):
        case = self.make_case([{"lot": "B204", "decision": "matched"},
                               {"lot": "M77", "decision": "matched"},
                               {"lot": "X1", "decision": "excluded"}])
        self.assertEqual(list_foreign_matched_lots(case), ["M77"])

    def test_transition_rejected_when_foreign_lot_matched(self):
        case = self.make_case([{"lot": "M77", "decision": "matched"}])
        allowed, reason = check_transition_allowed(case, "awaiting_confirmation", {"find_matches"})
        self.assertFalse(allowed)
        self.assertIn("M77", reason)

    def test_transition_allowed_when_lots_belong_to_notice(self):
        case = self.make_case([{"lot": "B 204", "decision": "matched"}])
        self.assertTrue(check_transition_allowed(case, "awaiting_confirmation", {"find_matches"})[0])


if __name__ == "__main__":
    unittest.main()


class LotCleaningTests(unittest.TestCase):
    def test_label_is_removed_but_glued_prefix_kept(self):
        from backend.agent.notice_parser import clean_lots
        kept, dropped = clean_lots(["Lot DNG0559A", "Lot No. B-204", "LOT12345", "الدفعة B-٢٠٤"])
        self.assertEqual(kept, ["DNG0559A", "B-204", "LOT12345", "B-٢٠٤"])
        self.assertEqual(dropped, [])

    def test_phrase_without_digits_is_not_a_lot(self):
        from backend.agent.notice_parser import clean_lots
        self.assertEqual(clean_lots(["All lots within expiry"]), ([], ["All lots within expiry"]))
