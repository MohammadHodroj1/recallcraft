"""اختبار دخان لـ FastAPI (بدون خادم حقيقي) مع نقاط الموافقة العاملة."""
import unittest

from fastapi.testclient import TestClient

import backend.api.main as main_module
from backend.api.main import app

client = TestClient(app)


def _reset_cases():
    """إعادة تعيين مخزن القضايا في الذاكرة لكل اختبار."""
    main_module.CASES.clear()


class ApiSmokeTests(unittest.TestCase):
    def setUp(self):
        _reset_cases()

    def test_get_case(self):
        r = client.get("/cases/CASE-001")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["case_id"], "CASE-001")

    def test_unknown_case_404(self):
        self.assertEqual(client.get("/cases/CASE-999").status_code, 404)

    def test_list_cases(self):
        r = client.get("/cases")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(set(r.json()[0]), {"case_id", "product", "lot", "recall_class", "state"})

    def test_static_index(self):
        r = client.get("/")
        self.assertEqual(r.status_code, 200)
        self.assertIn("RecallCraft", r.text)


class ApprovalEndpointTests(unittest.TestCase):
    """نقاط الموافقة لم تعد تعيد 501؛ تنقل حالات القضية."""

    def setUp(self):
        _reset_cases()

    def test_confirm_lines_moves_to_approval(self):
        r = client.post("/cases/CASE-001/confirm-lines")
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["state"], "awaiting_plan_approval")
        self.assertTrue(r.json().get("plan", {}).get("lines"))

    def test_approve_plan_all_moves_to_awaiting_receipt(self):
        client.post("/cases/CASE-001/confirm-lines")
        r = client.post("/cases/CASE-001/approve-plan")
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["state"], "awaiting_receipt")
        # التنبيهات أُنشئت والمهام أُنشئت
        self.assertTrue(r.json().get("alerts"))
        self.assertTrue(r.json().get("tasks"))

    def test_approve_plan_single_line(self):
        client.post("/cases/CASE-001/confirm-lines")
        r = client.post("/cases/CASE-001/approve-plan?line_id=L1")
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["state"], "awaiting_plan_approval")
        line = next(l for l in r.json()["plan"]["lines"] if l["line_id"] == "L1")
        self.assertEqual(line["approval"], "approved")

    def test_reject_line_returns_to_planning(self):
        client.post("/cases/CASE-001/confirm-lines")
        r = client.post("/cases/CASE-001/reject-line?line_id=L1&reason=الكمية غير دقيقة")
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["state"], "planning")
        self.assertIn("الكمية غير دقيقة", r.json().get("constraints", []))

    def test_confirm_task_closes_case(self):
        client.post("/cases/CASE-001/confirm-lines")
        client.post("/cases/CASE-001/approve-plan")
        case = client.get("/cases/CASE-001").json()
        self.assertEqual(case["state"], "awaiting_receipt")
        # تأكيد كل مهام الفروع
        for task in case["tasks"]:
            r = client.post(f"/tasks/{task['task_id']}/confirm")
            self.assertEqual(r.status_code, 200, r.text)
        case = client.get("/cases/CASE-001").json()
        self.assertEqual(case["state"], "closed")
        self.assertEqual(case["close_reason"], "done")


if __name__ == "__main__":
    unittest.main()
