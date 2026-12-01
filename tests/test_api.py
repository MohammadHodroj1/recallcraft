"""اختبار دخان لـ FastAPI (بدون خادم حقيقي)."""
import unittest

from fastapi.testclient import TestClient

from backend.api.main import app

client = TestClient(app)


class ApiSmokeTests(unittest.TestCase):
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

    def test_approval_endpoints_501(self):
        for path in ("/cases", "/cases/CASE-001/confirm-lines", "/cases/CASE-001/approve-plan",
                     "/cases/CASE-001/reject-line", "/tasks/T1/confirm"):
            r = client.post(path)
            self.assertEqual(r.status_code, 501, path)
            self.assertEqual(r.json(), {"detail": "not implemented yet"})

    def test_static_index(self):
        r = client.get("/")
        self.assertEqual(r.status_code, 200)
        self.assertIn("RecallCraft", r.text)


if __name__ == "__main__":
    unittest.main()
