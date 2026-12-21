"""اختبارات طبقة HTTP الرفيعة: قضية جديدة حتى الإغلاق عبر الوكيل الحقيقي وعميل Claude وهمي."""
import os
import tempfile
import unittest
from unittest import mock

from fastapi.testclient import TestClient

from backend.api import live_app
from tests.fake_claude import ScriptedClient
from tests.test_agent import AS_OF, EXECUTING_SCRIPT, MATCHING_SCRIPT, PLANNING_SCRIPT, RAW


class LiveAppTests(unittest.TestCase):
    def setUp(self):
        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        os.environ["RECALLCRAFT_CASES_DIR"] = temp_dir.name
        self.addCleanup(os.environ.pop, "RECALLCRAFT_CASES_DIR", None)
        # الوكيل يعمل مباشرة (بدون خيط) ليكون الاختبار حتمياً
        patcher = mock.patch.object(live_app, "_start", side_effect=self.run_now)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(setattr, live_app, "CLIENT", None)
        self.http = TestClient(live_app.app)

    def run_now(self, case_id):
        live_app._busy.add(case_id)
        live_app._resume(case_id)

    def create_case(self):
        live_app.CLIENT = ScriptedClient(MATCHING_SCRIPT)
        response = self.http.post("/api/cases", json={"raw_text": RAW, "as_of": AS_OF})
        self.assertEqual(response.status_code, 202)
        return response.json()["case_id"]

    def get(self, case_id):
        return self.http.get(f"/api/cases/{case_id}").json()

    def to_plan_approval(self):
        case_id = self.create_case()
        case = self.get(case_id)
        self.assertEqual(case["state"], "awaiting_confirmation")
        matched = [l["row_ref"] for l in case["lines"] if l["decision"] == "matched"]
        live_app.CLIENT = ScriptedClient(PLANNING_SCRIPT)
        self.assertEqual(self.http.post(f"/api/cases/{case_id}/confirm",
                                        json={"row_refs": matched}).status_code, 202)
        case = self.get(case_id)
        self.assertEqual(case["state"], "awaiting_plan_approval")
        return case_id, case

    def test_full_flow_with_branch_receipts(self):
        case_id, case = self.to_plan_approval()
        live_app.CLIENT = ScriptedClient(EXECUTING_SCRIPT)
        response = self.http.post(f"/api/cases/{case_id}/approve",
                                  json={"plan_revision": case["plan_revision"]})
        self.assertEqual(response.status_code, 202)
        self.assertEqual(self.get(case_id)["state"], "awaiting_receipt")

        receipt = f"/api/cases/{case_id}/receipt"
        self.assertEqual(self.http.post(receipt, json={"site": "Branch B"}).json()["received_sites"],
                         ["Branch B"])
        again = self.http.post(receipt, json={"site": "Branch B"}).json()  # التكرار لا يغير شيئاً
        self.assertEqual(again["received_sites"], ["Branch B"])
        self.assertEqual(again["state"], "awaiting_receipt")
        self.assertEqual(self.http.post(receipt, json={"site": "Branch C"}).status_code, 409)
        done = self.http.post(receipt, json={"site": "Branch A"}).json()
        self.assertEqual((done["state"], done["close_reason"]), ("closed", "done"))

    def test_second_case_does_not_change_first(self):
        first_id, _ = self.to_plan_approval()
        first_before = self.get(first_id)
        second_id = self.create_case()
        self.assertNotEqual(first_id, second_id)
        self.assertEqual(self.get(first_id), first_before)

    def test_stale_or_double_approval_is_rejected(self):
        case_id, case = self.to_plan_approval()
        stale = self.http.post(f"/api/cases/{case_id}/approve",
                               json={"plan_revision": case["plan_revision"] - 1})
        self.assertEqual(stale.status_code, 409)
        live_app.CLIENT = ScriptedClient(EXECUTING_SCRIPT)
        body = {"plan_revision": case["plan_revision"]}
        self.assertEqual(self.http.post(f"/api/cases/{case_id}/approve", json=body).status_code, 202)
        self.assertEqual(self.http.post(f"/api/cases/{case_id}/approve", json=body).status_code, 409)

    def test_reject_line_returns_to_planning(self):
        case_id, case = self.to_plan_approval()
        live_app.CLIENT = ScriptedClient(PLANNING_SCRIPT)
        response = self.http.post(f"/api/cases/{case_id}/reject", json={
            "line_id": case["plan"][0]["line_id"],
            "constraint": {"type": "max_qty", "value": 40, "note": "test"},
            "plan_revision": case["plan_revision"]})
        self.assertEqual(response.status_code, 202)
        case_after = self.get(case_id)
        self.assertEqual(case_after["state"], "awaiting_plan_approval")
        self.assertEqual(case_after["plan_revision"], case["plan_revision"] + 1)
        self.assertTrue(all(line["qty"] <= 40 for line in case_after["plan"]))
        # الواجهة تقارن النسختين: النسخة السابقة محفوظة كما عُرضت مع رقمها
        self.assertEqual(case_after["previous_plan"], case["plan"])
        self.assertEqual(case_after["previous_plan_revision"], case["plan_revision"])

    def test_case_view_carries_coverage_policy(self):
        # حدّ الأمان والهدف يأتيان من ثوابت الكود نفسها، لا من الواجهة
        case_id, case = self.to_plan_approval()
        self.assertEqual(case["coverage_policy"], {"safety_days": 5, "target_days": 7})
        self.assertIsNone(self.get(self.create_case())["previous_plan"])

    def test_removing_a_small_cap_raises_quantities_again(self):
        # الحالة التي علق فيها المستخدم: سقف 20 يحبس كل الأسطر، وإزالته تعيد الكميات الكاملة.
        case_id, case = self.to_plan_approval()
        full = sorted(line["qty"] for line in case["plan"])
        live_app.CLIENT = ScriptedClient(PLANNING_SCRIPT)
        self.http.post(f"/api/cases/{case_id}/reject", json={
            "line_id": case["plan"][0]["line_id"],
            "constraint": {"type": "max_qty", "value": 20, "note": ""},
            "plan_revision": case["plan_revision"]})
        capped = self.get(case_id)
        self.assertTrue(all(line["qty"] <= 20 for line in capped["plan"]))
        stale = self.http.post(f"/api/cases/{case_id}/constraints/remove",
                               json={"index": 0, "plan_revision": case["plan_revision"]})
        self.assertEqual(stale.status_code, 409)
        live_app.CLIENT = ScriptedClient(PLANNING_SCRIPT)
        response = self.http.post(f"/api/cases/{case_id}/constraints/remove",
                                  json={"index": 0, "plan_revision": capped["plan_revision"]})
        self.assertEqual(response.status_code, 202)
        after = self.get(case_id)
        self.assertEqual(after["constraints"], [])
        self.assertEqual(sorted(line["qty"] for line in after["plan"]), full)

    def test_stale_reject_is_409_and_adds_nothing(self):
        case_id, case = self.to_plan_approval()
        response = self.http.post(f"/api/cases/{case_id}/reject", json={
            "line_id": case["plan"][0]["line_id"],
            "constraint": {"type": "max_qty", "value": 10, "note": "late"},
            "plan_revision": case["plan_revision"] - 1})
        self.assertEqual(response.status_code, 409)
        after = self.get(case_id)
        self.assertEqual((after["constraints"], after["plan_revision"]), ([], case["plan_revision"]))

    def test_excluded_row_and_wrong_state_are_409(self):
        case_id = self.create_case()
        case = self.get(case_id)
        excluded = [l["row_ref"] for l in case["lines"] if l["decision"] == "excluded"]
        self.assertTrue(excluded)
        self.assertEqual(self.http.post(f"/api/cases/{case_id}/confirm",
                                        json={"row_refs": excluded[:1]}).status_code, 409)
        self.assertEqual(self.http.post(f"/api/cases/{case_id}/approve",
                                        json={"plan_revision": 0}).status_code, 409)

    def test_resume_after_error_runs_agent_again(self):
        live_app.CLIENT = ScriptedClient([])  # بلا ردود: الوكيل يتوقف بخطأ
        case_id = self.http.post("/api/cases", json={"raw_text": RAW, "as_of": AS_OF}).json()["case_id"]
        self.assertTrue(self.get(case_id)["error"])
        live_app.CLIENT = ScriptedClient(MATCHING_SCRIPT)
        self.assertEqual(self.http.post(f"/api/cases/{case_id}/resume").status_code, 202)
        case = self.get(case_id)
        self.assertIsNone(case["error"])
        self.assertEqual(case["state"], "awaiting_confirmation")
        self.assertEqual(self.http.post(f"/api/cases/{case_id}/resume").status_code, 409)  # لا شيء يُستأنف

    def test_audit_check_detects_tampered_copy(self):
        case_id, _ = self.to_plan_approval()
        result = self.http.get(f"/api/cases/{case_id}/audit-check").json()
        self.assertTrue(result["original"]["valid"])
        self.assertFalse(result["tampered_copy"]["valid"])
        self.assertEqual(result["tampered_copy"]["broken_at"], result["tampered_index"])
        self.assertTrue(result["original_again"]["valid"])

    def test_export_xml_and_bad_format(self):
        case_id, _ = self.to_plan_approval()
        with mock.patch("backend.agent.case_export.export_dir", return_value=__import__("pathlib").Path(os.environ["RECALLCRAFT_CASES_DIR"])):
            response = self.http.get(f"/api/cases/{case_id}/export/xml")
        self.assertEqual(response.status_code, 200)
        self.assertIn(case_id, response.text)
        self.assertEqual(self.http.get(f"/api/cases/{case_id}/export/exe").status_code, 404)

    def test_unknown_case_is_404(self):
        self.assertEqual(self.http.get("/api/cases/CASE-nope").status_code, 404)
        self.assertEqual(self.http.get("/api/cases/..%2Fx").status_code, 404)


if __name__ == "__main__":
    unittest.main()
