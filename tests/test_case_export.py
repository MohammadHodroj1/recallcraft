"""اختبارات تصدير القضية إلى XML وPDF (قضية جاهزة، بلا Claude وبلا اتصال)."""
import json
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

from backend.agent.audit_chain import FIRST_PREVIOUS_HASH, compute_entry_hash
from backend.agent.case_export import (
    PDF_TITLE,
    build_export_sections,
    compute_export_fingerprint,
    export_case,
    export_case_xml,
    find_arabic_font,
)

NONCE = "deadbeefcafe1234"
CHAIN_STEPS = [
    ("10:00:05", "agent", "transition", "matching -> awaiting_confirmation: matches found"),
    ("10:03:42", "user", "transition", "awaiting_confirmation -> planning: confirmed rows: ['r1']"),
    ("10:05:00", "agent", "phone_approval_sent", "notification sent to phone"),
    ("10:06:10", "user", "phone_approved", "plan approved from phone"),
    ("10:06:11", "user", "transition", "awaiting_plan_approval -> executing: plan approved"),
    ("10:07:00", "agent", "transition", "executing -> awaiting_receipt: alerts sent"),
    ("10:20:00", "user", "receipt_confirmed", "Branch A"),
    ("10:30:00", "user", "transition", "awaiting_receipt -> closed: all destinations confirmed receipt"),
]


def build_chain(steps):
    chain, previous = [], FIRST_PREVIOUS_HASH
    for index, (clock, actor, action, details) in enumerate(steps):
        entry = {"index": index, "time": f"2026-11-01T{clock}", "actor": actor, "action": action,
                 "details": details, "previous_hash": previous}
        entry["hash"] = compute_entry_hash(previous, entry)
        chain.append(entry)
        previous = entry["hash"]
    return chain


def closed_case(demo_mode="live"):
    """قضية مغلقة واقعية: كل أقسام تقرير الإغلاق ممتلئة، مع nonce سري يجب ألا يظهر."""
    case = full_case()
    chain = build_chain(CHAIN_STEPS)
    case.update({
        "demo_mode": demo_mode, "audit_chain": chain, "created_at": "2026-11-01T10:00:00",
        "notice": {**case["notice"], "manufacturer": "Acme Pharma",
                   "quotes": {"product": "Amoxicillin <script>", "lots": "Lot B-204",
                              "reason": "تلوث"},
                   "rejected": [{"field": "lots", "reason": "not_a_lot_number", "value": "ABC"}],
                   "absent_optional": ["expiry"], "missing": ["manufacturer"],
                   "needs_clarification": True},
        "drug_identity": {"found": True, "rxcui": "723", "official_name": "Amoxicillin 500 MG",
                          "source": "recorded"},
        "fda_check": {"total_found": 4, "lot_found": True, "matching_lots": ["B-204"],
                      "recalls": [], "source": "recorded"},
        "link_check": {"urls_checked": 1, "unsafe": [], "source": "live"},
        "lines": [{"row_ref": "r1", "site": "Warehouse", "lot": "B204", "qty": 40,
                   "decision": "matched"},
                  {"row_ref": "r2", "site": "Branch C", "lot": "B2040", "qty": 5,
                   "decision": "maybe"}],
        "confirmed_rows": ["r1"], "close_reason": "done", "received_sites": ["Branch A"],
        "validated_hash": "abc123",
        "plan_review": {"concerns_raised": 2, "summary_ar": "راجع صيدلي ثانٍ الخطة.",
                        "confirmed": [{"concern_type": "short_shelf_life", "line_id": "L1",
                                       "site": "", "detail": "short expiry",
                                       "evidence": "expiry 2027-05 below minimum"}],
                        "dismissed": [{"concern_type": "wrong_product", "line_id": "L1",
                                       "site": "", "detail": "same drug?",
                                       "reason": "source differs from notice product"}]},
        "uncovered": [{"site": "Branch B", "missing_qty": 10}],
        "usage": {"calls": 5, "input_tokens": 12000, "output_tokens": 900,
                  "cache_creation_input_tokens": 3000, "cache_read_input_tokens": 9000},
        "phone_approval": {"nonce": NONCE, "state": "awaiting_plan_approval",
                           "plan_hash": "abc123", "sent_at": "t", "used": True},
        "events": [{"time": "t", "actor": "agent", "action": "transition", "details": "x"}],
    })
    return case


def full_case():
    return {
        "case_id": "CASE-exp1", "state": "closed", "close_reason": "done",
        "created_at": "2026-11-01T10:00:00", "as_of": "2026-11-01",
        "notice": {"product": "Amoxicillin <script>", "strength": "500 mg", "form": "Capsules",
                   "manufacturer": None, "lots": ["B-204"], "expiry": None,
                   "recall_class": "II", "reason": "تلوث"},
        "lines": [{"row_ref": "r1", "site": "Warehouse", "lot": "B204", "qty": 40,
                   "decision": "matched"}],
        "plan": [{"line_id": "L1", "from": "Warehouse", "to": "Branch A", "lot": "B311",
                  "expiry": "2027-05", "qty": 30}],
        "uncovered": [], "constraints": [{"type": "cap", "max_qty": 30}],
        "approved_hash": "abc123", "confirmed_rows": ["r1"],
        "alerts": [{"site": "Branch A", "channel": "email", "subject": "Recall",
                    "to": "secret@example.com"}],
        "summaries": {"matching": "تمت الخطوة بنجاح."},
        "explanations": {"matching": {"summary": "الدفعة موجودة في موقع واحد.",
                                      "lines": {"r1": "مطابق: الدفعة B204."}},
                         "plan": {"lines": {"L1": "نقل 30 علبة إلى Branch A."},
                                  "uncovered": []}},
        "events": [{"time": "t", "actor": "agent", "action": "transition", "details": "x"}],
    }


class CaseExportTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)

    def test_xml_parses_back_with_plan_lines(self):
        root = ET.fromstring(export_case_xml(full_case()).encode("utf-8"))
        self.assertEqual(root.get("id"), "CASE-exp1")
        plan = root.find("section[@name='plan']")
        cells = {cell.get("name"): cell.text for cell in plan.iter("cell")}
        self.assertEqual(cells["line_id"], "L1")
        self.assertEqual(cells["qty"], "30")

    def test_xml_escapes_markup_in_text(self):
        text = export_case_xml(full_case())
        self.assertNotIn("<script>", text)
        self.assertIn("&lt;script&gt;", text)

    def test_xml_does_not_leak_alert_addresses(self):
        self.assertNotIn("secret@example.com", export_case_xml(full_case()))

    def test_fingerprint_is_stable_and_changes_with_case(self):
        case = full_case()
        self.assertEqual(compute_export_fingerprint(case), compute_export_fingerprint(full_case()))
        case["state"] = "planning"
        self.assertNotEqual(compute_export_fingerprint(case),
                            compute_export_fingerprint(full_case()))

    def test_pdf_file_is_created(self):
        try:
            find_arabic_font()
        except RuntimeError:
            self.skipTest("no Arabic font available")
        path = export_case(full_case(), "pdf", self.folder.name)
        self.assertEqual(path, Path(self.folder.name) / "CASE-exp1.pdf")
        self.assertTrue(path.read_bytes().startswith(b"%PDF"))

    def sections(self, case):
        return {section["name"]: section for section in build_export_sections(case)}

    def test_closure_report_has_all_sections(self):
        names = self.sections(closed_case())
        for name in ("case", "time_to_safety", "cost", "notice", "notice_quotes",
                     "notice_rejected", "external_checks", "approval_1", "plan", "plan_review",
                     "plan_review_dismissed", "uncovered", "approval_2", "alerts", "receipts",
                     "events", "audit_chain"):
            self.assertIn(name, names)
        self.assertEqual(PDF_TITLE, "RecallCraft \u2014 Case closure report")

    def test_notice_quotes_and_rejections_are_shown(self):
        sections = self.sections(closed_case())
        quotes = sections["notice_quotes"]["table"]["rows"]
        self.assertIn(["lots", "B-204", "Lot B-204"], quotes)
        self.assertEqual(sections["notice_rejected"]["table"]["rows"], [["lots", "not_a_lot_number", "ABC"]])
        fields = dict(sections["notice"]["fields"])
        self.assertEqual(fields["missing"], "manufacturer")

    def test_external_checks_summary(self):
        fields = dict(self.sections(closed_case())["external_checks"]["fields"])
        self.assertEqual(fields["rxnorm_rxcui"], "723")
        self.assertEqual(fields["fda_total_found"], "4")
        self.assertEqual(fields["fda_lot_found"], "True")
        self.assertEqual(fields["fda_source"], "recorded")
        self.assertEqual(fields["links_checked"], "1")

    def test_reports_never_keep_the_google_link_result(self):
        case = {**closed_case(), "link_check": {"urls_checked": 1, "source": "live", "unsafe": [{"url": "https://phish.example.test/a"}]}}
        self.assertNotIn("phish.example.test", json.dumps(self.sections(case), ensure_ascii=False))

    def test_approvals_come_from_the_audit_chain(self):
        sections = self.sections(closed_case())
        first = dict(sections["approval_1"]["fields"])
        self.assertEqual(first["confirmed_by"], "user")
        self.assertEqual(first["confirmed_at"], "2026-11-01T10:03:42")
        self.assertEqual(sections["approval_1"]["table"]["rows"][0][0], "r2")  # المستبعد
        second = dict(sections["approval_2"]["fields"])
        self.assertEqual(second["approved_at"], "2026-11-01T10:06:11")
        self.assertEqual(second["approved_hash"], "abc123")
        self.assertEqual(second["phone_approval_used"], "yes")

    def test_review_receipts_and_cost(self):
        sections = self.sections(closed_case())
        self.assertEqual(len(sections["plan_review"]["table"]["rows"]), 1)
        self.assertEqual(len(sections["plan_review_dismissed"]["table"]["rows"]), 1)
        self.assertEqual(sections["uncovered"]["table"]["rows"], [["Branch B", "10"]])
        self.assertEqual(sections["receipts"]["table"]["rows"], [["Branch A", "2026-11-01T10:20:00"]])
        self.assertIn(("calls", "5"), sections["cost"]["fields"])
        self.assertIn("usd", dict(sections["cost"]["fields"]))
        self.assertEqual(dict(sections["audit_chain"]["fields"])["valid"], "True")

    def test_no_phone_when_never_used(self):
        case = closed_case()
        case["audit_chain"] = build_chain([step for step in CHAIN_STEPS if "phone" not in step[2]])
        fields = dict(self.sections(case)["approval_2"]["fields"])
        self.assertEqual(fields["phone_approval_used"], "no")

    def test_nonce_never_appears_in_xml_or_pdf(self):
        case = closed_case()
        self.assertNotIn(NONCE, export_case_xml(case))
        try:
            find_arabic_font()
        except RuntimeError:
            return
        path = export_case(case, "pdf", self.folder.name)
        self.assertNotIn(NONCE.encode(), path.read_bytes())

    def test_demo_mode_flag_is_shown(self):
        recorded = dict(self.sections(closed_case("recorded"))["case"]["fields"])["demo_mode"]
        self.assertTrue(recorded.startswith("recorded"))
        self.assertIn("RECORDED DEMO", recorded)
        self.assertEqual(dict(self.sections(closed_case("live"))["case"]["fields"])["demo_mode"], "live")
        self.assertIn('name="demo_mode"', export_case_xml(closed_case("recorded")))

    def test_closed_case_pdf_is_created(self):
        try:
            find_arabic_font()
        except RuntimeError:
            self.skipTest("no Arabic font available")
        path = export_case(closed_case("recorded"), "pdf", self.folder.name)
        self.assertTrue(path.read_bytes().startswith(b"%PDF"))

    def test_unsafe_case_id_is_rejected(self):
        case = {**full_case(), "case_id": "../evil"}
        with self.assertRaises(ValueError):
            export_case(case, "xml", self.folder.name)

    def test_unknown_format_is_rejected(self):
        with self.assertRaises(ValueError):
            export_case(full_case(), "docx", self.folder.name)

    def test_missing_optional_fields_do_not_crash(self):
        case = {"case_id": "CASE-min", "state": "matching", "events": []}
        path = export_case(case, "xml", self.folder.name)
        self.assertIn("CASE-min", path.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
