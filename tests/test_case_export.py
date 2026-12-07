"""اختبارات تصدير القضية إلى XML وPDF (قضية جاهزة، بلا Claude وبلا اتصال)."""
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

from backend.agent.case_export import (compute_export_fingerprint, export_case, export_case_xml,
                                       find_arabic_font)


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
