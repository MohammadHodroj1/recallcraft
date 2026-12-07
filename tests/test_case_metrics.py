"""اختبارات مقاييس الوقت للأمان (سلسلة تدقيق مبنية يدوياً بأوقات مثبتة)."""
import unittest
import xml.etree.ElementTree as ET
from datetime import datetime
from unittest import mock

from backend.agent.audit_chain import append_chained_entry
from backend.agent.case_export import build_export_sections, export_case_xml
from backend.agent.case_metrics import (build_case_metrics, find_first_event_time,
                                        format_duration_ar, time_to_alerts, time_to_close,
                                        time_to_suspension)
from backend.agent.explanations import build_explanations

CREATED = "2026-11-01T10:00:00"


class FixedClock:
    """يستبدل datetime في audit_chain بوقت قابل للتحديد."""
    current = CREATED

    @classmethod
    def now(cls):
        return datetime.fromisoformat(cls.current)


def add_event(case, time_text, action, details, actor="user"):
    FixedClock.current = time_text
    with mock.patch("backend.agent.audit_chain.datetime", FixedClock):
        append_chained_entry(case, {"actor": actor, "action": action, "details": details})


def make_case(reach_alerts=True, reach_close=True):
    case = {"case_id": "CASE-met1", "created_at": CREATED, "audit_chain": [], "notice": None}
    add_event(case, "2026-11-01T10:00:05", "tool_call", "x", "agent")
    add_event(case, "2026-11-01T10:03:42", "transition",
              "awaiting_confirmation -> planning: confirmed rows: ['r1']")
    if reach_alerts:
        add_event(case, "2026-11-01T11:05:10", "transition", "executing -> awaiting_receipt: ok",
                  "agent")
    if reach_close:
        add_event(case, "2026-11-01T12:00:00", "transition",
                  "awaiting_receipt -> closed: all destinations confirmed receipt")
    return case


class CaseMetricsTests(unittest.TestCase):
    def test_times_are_computed_from_created_at(self):
        case = make_case()
        self.assertEqual(time_to_suspension(case), 222)
        self.assertEqual(time_to_alerts(case), 3910)
        self.assertEqual(time_to_close(case), 7200)

    def test_unreached_steps_are_none(self):
        case = make_case(reach_alerts=False, reach_close=False)
        self.assertEqual(time_to_suspension(case), 222)
        self.assertIsNone(time_to_alerts(case))
        self.assertIsNone(time_to_close(case))
        self.assertIsNone(time_to_suspension({"created_at": CREATED, "audit_chain": []}))

    def test_find_first_event_time(self):
        case = make_case()
        self.assertEqual(find_first_event_time(case, ["tool_call"]), "2026-11-01T10:00:05")
        self.assertIsNone(find_first_event_time(case, ["missing"]))

    def test_build_case_metrics_and_tampered_chain(self):
        case = make_case()
        metrics = build_case_metrics(case)
        self.assertEqual(metrics["time_to_close_s"], 7200)
        self.assertTrue(metrics["chain_valid"])
        case["audit_chain"][1]["details"] = "edited"
        self.assertFalse(build_case_metrics(case)["chain_valid"])

    def test_arabic_duration_formatting(self):
        self.assertEqual(format_duration_ar(222), "3 دقائق 42 ثانية")
        self.assertEqual(format_duration_ar(3910), "ساعة 5 دقائق 10 ثوان")
        self.assertEqual(format_duration_ar(7200), "ساعتان")
        self.assertEqual(format_duration_ar(0), "0 ثانية")
        self.assertEqual(format_duration_ar(None), "لم يحدث بعد")

    def test_explanation_has_metrics_only_when_suspended(self):
        explanations = build_explanations(make_case(), [], None)
        self.assertIn("3 دقائق 42 ثانية", explanations["metrics"])
        self.assertTrue(explanations["metrics"].startswith("الوقت للأمان"))
        self.assertNotIn("metrics", build_explanations({"created_at": CREATED, "audit_chain": []},
                                                       [], None))

    def test_export_includes_time_to_safety_section(self):
        case = make_case()
        case.update({"state": "closed", "events": [], "plan": [], "lines": []})
        names = [section["name"] for section in build_export_sections(case)]
        self.assertIn("time_to_safety", names)
        root = ET.fromstring(export_case_xml(case).encode("utf-8"))
        section = root.find("section[@name='time_to_safety']")
        fields = {field.get("name"): field.text for field in section.findall("field")}
        self.assertEqual(fields["time_to_suspension_s"], "222")
        self.assertEqual(fields["time_to_suspension_ar"], "3 دقائق 42 ثانية")
        self.assertEqual(fields["chain_valid"], "True")


if __name__ == "__main__":
    unittest.main()
