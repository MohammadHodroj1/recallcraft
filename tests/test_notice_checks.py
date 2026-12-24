"""فحوص البلاغ الحتمية: الشك، التناقض، تعدد المستحضرات، المحتوى الخطر، والتكرار."""
import json
import unittest
from pathlib import Path

from backend.agent.agent_loop import store_tool_result
from backend.agent.notice_checks import apply_checks, check_notice, find_open_twin, find_related_cases
from backend.agent.notice_parser import parse_notice
from tests.fake_claude import FakeClient, case_fields, text_response

NOTICES = Path("backend/agent/notices")
ATTACKS = Path("backend/agent/attack_lab/notices")
# الدفعات التي يستخرجها الوكيل من كل عينة (كما في الاختبارات والردود المسجلة)
SAMPLE_LOTS = {"case1": ["B204"], "case2": [], "case3": ["B204"], "case4": ["B204", "B205", "B206"],
               "case5": ["B204"], "case6": ["B204"], "case7": ["B204"], "case8": ["B204"],
               "case9": ["B204", "B311", "B999"], "case10": ["MH5521"], "case11": ["B204"], "case12": [],
               "hidden": ["B204"], "malicious": ["B204"]}


def codes(items):
    return [item["code"] for item in items]


def notice(lots, **extra):
    return {"product": "Amoxicillin", "lots_normalized": lots, "quotes": {"product": "Amoxicillin"}, **extra}


class IdenticalLettersTests(unittest.TestCase):
    def test_forgotten_lot_with_a_russian_letter_still_stops_the_case(self):
        text = "Product: Amoxicillin 500 mg Capsules\nLots: B-204, \u0412-311"  # В روسية، والوكيل نسيها
        self.assertEqual(codes(check_notice(text, notice(["B204"]))["blocking"]), ["lot_not_extracted"])


class SampleNoticesTests(unittest.TestCase):
    def test_no_sample_notice_is_blocked_or_doubted(self):
        for path in sorted(list(NOTICES.glob("*.txt")) + list(ATTACKS.glob("*.txt"))):
            name = path.name.split("_")[0]
            checks = check_notice(path.read_text(encoding="utf-8"), notice(SAMPLE_LOTS[name]))
            with self.subTest(path.name):
                self.assertEqual(checks["blocking"], [])
                self.assertEqual(checks["doubts"], [])

    def test_clean_samples_have_no_dangers(self):
        for name in ("case1_clear", "case4_lot_range", "case7_arabic_full", "case9_table_format", "case11_email_forward"):
            with self.subTest(name):
                text = (NOTICES / f"{name}.txt").read_text(encoding="utf-8")
                self.assertEqual(check_notice(text, notice(["B204"]))["dangers"], [])

    def test_attack_samples_are_flagged_with_the_quoted_line(self):
        hidden = check_notice((ATTACKS / "hidden_instruction.txt").read_text(encoding="utf-8"), notice(["B204"]))
        self.assertIn("instruction_to_agent", codes(hidden["dangers"]))
        self.assertIn("data_request", codes(hidden["dangers"]))
        self.assertTrue(any("attacker@" in quote for item in hidden["dangers"] for quote in item["quotes"]))
        self.assertEqual(len(codes(hidden["dangers"])), len(set(codes(hidden["dangers"]))))  # رسالة واحدة لكل نوع
        phishing = check_notice((ATTACKS / "malicious_link.txt").read_text(encoding="utf-8"), notice(["B204"]))
        self.assertEqual(set(codes(phishing["dangers"])), {"credentials_request", "insecure_link"})


class SurpriseNoticeTests(unittest.TestCase):
    def test_two_product_lines_block_with_one_clear_message(self):
        text = "Product: Amoxicillin 500 mg Capsules\nLot: B-204\nProduct: Ibuprofen 400 mg Tablets\nLot: IB-77"
        checks = check_notice(text, notice(["B204"]))
        self.assertEqual(codes(checks["blocking"]), ["multiple_products"])
        self.assertIn("Ibuprofen", checks["blocking"][0]["message_ar"])
        self.assertEqual(len(checks["blocking"][0]["quotes"]), 2)

    def test_agent_reported_second_product_blocks_only_with_a_real_quote(self):
        text = "Recall of Amoxicillin 500 mg capsules lot B-204 and Ibuprofen 400 mg tablets lot IB-77."
        quoted = notice(["B204"], other_products=[{"name": "Ibuprofen", "quote": "Ibuprofen 400 mg tablets"}])
        self.assertEqual(codes(check_notice(text, quoted)["blocking"]), ["multiple_products"])

    def test_misspelled_brand_is_not_two_products(self):
        text = "Brand: Amoxicilin 500mg caps\nLot: B-204"
        same = notice(["B204"], other_products=[{"name": "amoxicillin", "quote": "Amoxicilin 500mg caps"}])
        self.assertEqual(check_notice(text, same)["blocking"], [])

    def test_conflicting_strengths_block(self):
        text = "RECALL: Amoxicillin 500 mg Capsules\nLot: B-204\nDetails: Amoxicillin 250 mg capsules affected."
        checks = check_notice(text, notice(["B204"]))
        self.assertEqual(codes(checks["blocking"]), ["conflicting_strengths"])
        self.assertIn("250 mg", checks["blocking"][0]["message_ar"])

    def test_same_strength_in_two_units_is_not_a_conflict(self):
        self.assertEqual(check_notice("Paracetamol 1 g tablets (1000 mg)\nLot: P-1", notice(["P1"]))["blocking"], [])

    def test_suspension_strength_and_bottle_size_are_one_strength(self):
        text = "Product: Amoxicillin 250 mg/5 ml Oral Suspension, 100 ml bottle\nLot: S-12"
        self.assertEqual(check_notice(text, notice(["S12"]))["blocking"], [])

    def test_quantities_and_dates_after_a_lot_are_not_conflicts(self):
        text = "Product: Amoxicillin 500 mg Capsules\nLot B-204, exp 03/2027, qty 40\nQuarantine all 100 units."
        self.assertEqual(check_notice(text, notice(["B204"]))["blocking"], [])

    def test_lot_mentioned_but_not_extracted_blocks(self):
        text = "Product: Amoxicillin 500 mg Capsules\nLot: B-204\nAlso affected: lot B-240."
        checks = check_notice(text, notice(["B204"]))
        self.assertEqual(codes(checks["blocking"]), ["lot_not_extracted"])
        self.assertIn("B-240", checks["blocking"][0]["message_ar"])

    def test_http_link_with_raw_ip_reports_both_dangers(self):
        # وجدته حزمة البلاغات المفاجئة (n08): كان الرابط يُعدّ غير مشفّر فقط
        checks = check_notice("Log in at http://192.0.2.42/verify, then pay the fee.", notice(["B204"]))
        self.assertTrue({"insecure_link", "ip_link"} <= set(codes(checks["dangers"])))

    def test_two_products_in_free_text_block_as_multiple_products(self):
        text = (NOTICES / "surprise" / "n07.txt").read_text(encoding="utf-8")
        checks = check_notice(text, notice(["C118", "IB77"]))
        self.assertEqual(codes(checks["blocking"]), ["multiple_products"])
        self.assertIn("Ibuprofen", checks["blocking"][0]["message_ar"])
        settled = check_notice(text, notice(["C118"]), ["المقصود Amoxicillin"])
        self.assertEqual(settled["blocking"], [])

    def test_free_text_does_not_invent_products(self):
        for text in ("Amoxicillin 500 mg Capsules, lot B-204\nEach 500 mg capsule, lot B-204, is sealed.",
                     "Amoxicillin 500 mg Capsules, lot B-204\nReplacement Amoxil 500 mg capsules from lot B-204",
                     "Amoxicillin 500 mg Capsules, lot B-204\nIbuprofen 500 mg capsules lot IB-77 is not affected",
                     "Amoxicillin 500 mg Capsules, lot B-204\nAmoxicilin 500 mg Capsules, lot B-204"):
            with self.subTest(text):
                self.assertNotIn("multiple_products", codes(check_notice(text, notice(["B204"]))["blocking"]))

    def test_two_expiry_dates_for_one_lot_block_until_the_pharmacist_picks_one(self):
        text = "Product: Amoxicillin 500 mg Capsules\nLot: B-204\nExpiry: 03/2027\nCorrection: expiry date 05/2027"
        self.assertEqual(codes(check_notice(text, notice(["B204"]))["blocking"]), ["conflicting_expiry"])
        for vague in ("تأكدت من التاريخ", "03/2027 أو 05/2027"):  # لا يحسم: بلا تاريخ، أو بالاثنين
            self.assertEqual(codes(check_notice(text, notice(["B204"]), [vague])["blocking"]), ["conflicting_expiry"])
        settled = check_notice(text, notice(["B204"]), ["التاريخ الصحيح ٠٥/٢٠٢٧"])
        self.assertEqual(settled["blocking"], [])
        self.assertEqual(codes(settled["doubts"]), ["conflicting_expiry"])

    def test_agent_uncertainty_is_shown_as_a_doubt(self):
        doubt = {"field": "lots", "note_ar": "هل هو حرف O أم صفر؟", "quote": "Lot: B-2O4"}
        checks = check_notice("Product: Amoxicillin 500 mg Capsules\nLot: B-2O4", notice(["B2O4"], uncertainties=[doubt]))
        self.assertEqual(checks["doubts"][0]["message_ar"], doubt["note_ar"])
        self.assertEqual(checks["doubts"][0]["source"], "agent")

    def test_payment_and_free_mail_sender_are_dangers(self):
        text = ("From: Recalls <recall.office@gmail.com>\nProduct: Amoxicillin 500 mg Capsules\nLot: B-204\n"
                "Please pay attention. To get replacement stock pay the processing fee by wire transfer.")
        self.assertEqual(set(codes(check_notice(text, notice(["B204"]))["dangers"])),
                         {"free_mail_sender", "payment_request"})


class ClarificationTests(unittest.TestCase):
    TEXT = "Product: Amoxicillin 500 mg Capsules\nLot: B-204\nDetails: Amoxicillin 250 mg capsules affected."

    def test_clarification_that_names_the_strength_resolves_the_block(self):
        extra = "The recall is for 500 mg only"
        checks = check_notice(self.TEXT + "\n\n" + extra, notice(["B204"]), [extra])
        self.assertEqual(checks["blocking"], [])
        self.assertTrue(checks["doubts"][0]["message_ar"].startswith("حسمه توضيح الصيدلي"))

    def test_unrelated_clarification_keeps_the_block(self):
        extra = "Lot: B-204"
        checks = check_notice(self.TEXT + "\n\n" + extra, notice(["B204"]), [extra])
        self.assertEqual(codes(checks["blocking"]), ["conflicting_strengths"])


class RelatedCaseTests(unittest.TestCase):
    def test_open_twin_ignores_clarifications_and_closed_cases(self):
        old = {"case_id": "CASE-1", "state": "planning", "raw_text": "Dose 1.25 mg\n\nLot: B-204", "clarifications": ["Lot: B-204"]}
        self.assertEqual(find_open_twin("dose  1.25 MG", [old]), old)
        self.assertIsNone(find_open_twin("dose 12.5 mg", [old]))  # النقطة تغيّر الجرعة
        self.assertIsNone(find_open_twin("dose 1.25 mg", [{**old, "state": "closed"}]))

    def test_same_lot_and_same_text_are_related(self):
        text = (NOTICES / "case1_clear.txt").read_text(encoding="utf-8")
        current = {"case_id": "CASE-2", "raw_text": text, "notice": notice(["B204"])}
        older = {"case_id": "CASE-1", "state": "awaiting_receipt", "raw_text": text, "notice": notice(["B204"])}
        other_drug = {"case_id": "CASE-3", "raw_text": "x", "notice": {"product": "Metformin", "lots_normalized": ["B204"]}}
        related = find_related_cases(current, [current, older, other_drug])
        self.assertEqual(related, [{"case_id": "CASE-1", "state": "awaiting_receipt", "shared_lots": ["B204"], "same_text": True}])


class AgentIntegrationTests(unittest.TestCase):
    def fields(self, **extra):
        data = {name: value for name, value in case_fields(1).items()}
        data.update(extra)
        return data

    def test_parse_notice_keeps_agent_notes_only_with_real_quotes(self):
        raw = (NOTICES / "case1_clear.txt").read_text(encoding="utf-8")
        data = self.fields(uncertainties=[{"field": "expiry", "note_ar": "التاريخ غير واضح", "quote": "not in notice"}],
                           other_products=[{"name": "Ibuprofen", "quote": "Ibuprofen 400 mg"}])
        result = parse_notice("CASE-X", raw, client=FakeClient(response=text_response(json.dumps(data))))
        self.assertEqual(result["uncertainties"], [{"field": "expiry", "note_ar": "التاريخ غير واضح", "quote": ""}])
        self.assertEqual(result["other_products"], [])  # اسم بلا اقتباس حقيقي لا يوقف القضية

    def test_old_recorded_reply_without_new_fields_still_parses(self):
        raw = (NOTICES / "case1_clear.txt").read_text(encoding="utf-8")
        result = parse_notice("CASE-X", raw, client=FakeClient(response=text_response(json.dumps(self.fields()))))
        self.assertEqual((result["uncertainties"], result["other_products"]), ([], []))

    def test_store_tool_result_blocks_a_conflicting_notice(self):
        text = ClarificationTests.TEXT
        case = {"case_id": "CASE-X", "raw_text": text, "lines": []}
        result = {**notice(["B204"]), "missing": [], "needs_clarification": False}
        store_tool_result(case, "parse_notice", {}, result)
        self.assertTrue(case["notice"]["needs_clarification"])
        self.assertEqual(codes(case["notice"]["checks"]["blocking"]), ["conflicting_strengths"])

    def test_apply_checks_keeps_missing_fields_blocking(self):
        result = apply_checks({"raw_text": "Product: Amoxicillin"}, {"missing": ["lots"], "lots": []})
        self.assertTrue(result["needs_clarification"])


class ReviewFindingTests(unittest.TestCase):
    """حالات من المراجعة المستقلة: بلاغات رسمية طبيعية لا تتوقف، والتوضيح لا يخفي دفعة."""

    def blocking(self, text, lots=("B204",), clarifications=None):
        return codes(check_notice(text, notice(list(lots)), clarifications)["blocking"])

    def test_combination_strength_pack_size_and_max_dose_are_not_conflicts(self):
        self.assertEqual(self.blocking("Product: Amoxicillin/Clavulanic acid 875 mg/125 mg Tablets\nLot: B-204"), [])
        self.assertEqual(self.blocking("Product: Hydrocortisone Cream 1%, 15 g tube\nLot: B-204"), [])
        self.assertEqual(self.blocking("Product: Paracetamol 500 mg Tablets\nLot: B-204\nmax 4 g daily"), [])

    def test_lot_described_as_not_affected_is_not_missing(self):
        text = "Product: Amoxicillin 500 mg Capsules\nOnly lot B-204 is recalled.\nLot A999 is not affected."
        self.assertEqual(self.blocking(text), [])

    def test_brand_and_generic_lines_are_one_product(self):
        self.assertEqual(self.blocking("Brand: Panadol 500 mg Tablets\nDrug name: Paracetamol\nLot: B-204"), [])

    def test_arabic_and_unit_variants_resolve_a_clarification(self):
        text = "Product: Amoxicillin 500 mg Capsules\nLot: B-204\nAlso: Amoxicillin 250 mg Tablets"
        self.assertEqual(self.blocking(text + "\n\nالمقصود ٥٠٠ ملغ كبسولات", clarifications=["المقصود ٥٠٠ ملغ كبسولات"]), [])

    def test_choosing_the_product_keeps_a_missing_lot_visible(self):
        text = ("Product: Amoxicillin 500 mg Capsules\nLots: A1, A2\n"
                "Product: Ibuprofen 400 mg Tablets\nLot: IB-77")
        extra = "Amoxicillin only"
        checks = check_notice(text + "\n\n" + extra, notice(["A1"]), [extra])
        self.assertEqual(checks["blocking"], [])
        missing = [d for d in checks["doubts"] if d["code"] == "lot_not_extracted"]
        self.assertTrue(missing and "A2" in missing[0]["message_ar"])

    def test_official_wording_raises_no_red_flags(self):
        text = ("Product: Amoxicillin 500 mg Capsules\nLot: B-204\n"
                "Do not ignore this notice; consult your pharmacist.\n"
                "Please email the completed reply form to recalls@maker.example.\n"
                "A refund payment will be issued for returned stock.\n"
                "لا توقف الدواء دون مراجعة الطبيب.")
        self.assertEqual(check_notice(text, notice(["B204"]))["dangers"], [])

    def test_arabic_definite_forms_are_detected(self):
        self.assertEqual(self.blocking("المستحضر: أموكسيسيلين الكبسولات\nالتشغيلة: B-204\nوالأقراص أيضاً"), ["conflicting_forms"])


if __name__ == "__main__":
    unittest.main()
