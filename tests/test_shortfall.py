"""نقص الاستلام والتعويض وإعادة إرسال التنبيه، عبر الخادم الحقيقي وبلا أي استدعاء لـ Claude بعد الخطة الأولى."""
import unittest
from unittest import mock
from urllib.parse import quote

from backend.agent import alert_sender, case_store, shortfall
from backend.agent.case_export import build_export_sections, export_case_xml
from backend.api import alerts, live_app
from tests import test_live_app
from tests.fake_claude import ScriptedClient, tool_use_response
from tests.test_agent import ALERT_B_INPUT, ALERT_INPUT, EXECUTING_SCRIPT


class ShortfallTests(unittest.TestCase):
    setUp = test_live_app.LiveAppTests.setUp
    run_now = test_live_app.LiveAppTests.run_now
    create_case = test_live_app.LiveAppTests.create_case
    branch_tokens = test_live_app.LiveAppTests.branch_tokens
    get = test_live_app.LiveAppTests.get
    to_plan_approval = test_live_app.LiveAppTests.to_plan_approval

    def post(self, path, **body):
        return self.http.post(f"/api/cases/{self.case_id}/{path}", json=body)

    def decide(self, path, **body):
        return self.post(path, plan_revision=self.get(self.case_id)["plan_revision"], **body)

    def to_receipt(self, script=EXECUTING_SCRIPT):
        self.case_id, case = self.to_plan_approval()
        live_app.CLIENT = ScriptedClient(script)
        self.assertEqual(self.decide("approve").status_code, 202)
        live_app.CLIENT = ScriptedClient([])  # أي استدعاء بعد هنا يفشل
        return self.get(self.case_id)

    def branch(self, path, site, **body):
        return self.post(path, site=site, token=self.branch_tokens(self.case_id)[site], **body)

    def to_shortfall(self, accepted=20):
        """الفرع A (40 مطلوبة) وصله accepted، والفرع B أكد كاملاً."""
        self.to_receipt()
        self.branch("receipt-issue", "Branch A", received_qty=accepted, kind="short")
        self.assertEqual(self.decide("receipt-settle", site="Branch A", accepted_qty=accepted).status_code, 202)
        self.assertEqual(self.branch("receipt", "Branch B").status_code, 200)
        return self.get(self.case_id)

    def test_shortfall_never_closes_the_case_as_done(self):
        case = self.to_shortfall(20)
        self.assertEqual((case["state"], case["close_reason"]), ("awaiting_receipt", None))
        self.assertEqual(case["shortfalls"], [{"site": "Branch A", "missing_qty": 20}])
        with mock.patch.object(live_app, "_start") as start:
            self.assertEqual(self.decide("close-short").status_code, 202)
        start.assert_not_called()  # لا عمل للوكيل بعد الإغلاق
        case = self.get(self.case_id)
        self.assertEqual((case["state"], case["close_reason"]), ("closed", "done_with_shortage"))
        self.assertIn("Branch A: 20", export_case_xml(case))

    def test_compensation_plan_needs_approval_then_closes_done(self):
        before = self.to_shortfall(20)
        self.assertEqual(self.decide("compensate").status_code, 202)
        case = self.get(self.case_id)
        self.assertEqual((case["state"], case["error"]), ("awaiting_plan_approval", None))
        self.assertEqual(case["plan_revision"], before["plan_revision"] + 1)
        # المستودع 120 أرسل 90، فبقي له 10 فوق احتياطيه 20؛ الباقي من الفرع C
        self.assertEqual([(line["from"], line["to"], line["qty"]) for line in case["plan"]],
                         [("Warehouse", "Branch A", 10), ("Branch C", "Branch A", 10)])
        self.assertTrue(all(item["valid"] for item in case["validation"]))
        self.assertEqual(case["alerts"], [])  # لا تنبيه قبل الموافقة
        cover = {item["site"]: item["available"] for item in case["impact"]}
        self.assertEqual((cover["Branch A"], cover["Branch B"]), (15 + 20, 20 + 50))
        self.assertEqual(self.post("approve", plan_revision=before["plan_revision"]).status_code, 409)
        self.assertEqual(self.decide("approve").status_code, 202)
        case = self.get(self.case_id)
        self.assertEqual((case["state"], case["error"]), ("awaiting_receipt", None))
        self.assertEqual([alert["site"] for alert in case["alerts"]], ["Branch A"])
        self.assertIn("المجموع: 20 علبة", case["alerts"][0]["body"])
        done = self.branch("receipt", "Branch A").json()
        self.assertEqual((done["state"], done["close_reason"], done["shortfalls"]), ("closed", "done", []))
        export_case_xml(self.get(self.case_id))

    def test_part_of_a_pack_stays_visible_as_shortage(self):
        self.to_shortfall(25)  # الناقص 15، والنقل بحزم 10
        self.decide("compensate")
        case = self.get(self.case_id)
        self.assertEqual(case["plan"][0]["qty"], 10)
        self.assertEqual(case["uncovered"], [{"site": "Branch A", "missing_qty": 5}])
        self.decide("approve")
        case = self.branch("receipt", "Branch A").json()
        self.assertEqual((case["state"], case["shortfalls"]), ("awaiting_receipt", [{"site": "Branch A", "missing_qty": 5}]))
        self.assertEqual(self.decide("compensate").status_code, 409)  # أقل من حزمة
        self.decide("close-short")
        self.assertEqual(self.get(self.case_id)["close_reason"], "done_with_shortage")

    def test_cancel_and_constraints_during_compensation(self):
        before = self.to_shortfall(20)
        self.decide("compensate")
        impossible = self.decide("reject", line_id="L1", constraint={"type": "max_qty", "value": 5})
        self.assertEqual(impossible.status_code, 409)
        self.assertEqual(self.get(self.case_id)["constraints"], [])
        self.decide("reject", line_id="L1", constraint={"type": "exclude_source", "value": "Warehouse"})
        case = self.get(self.case_id)
        self.assertEqual(case["state"], "awaiting_plan_approval")
        self.assertNotIn("Warehouse", [line["from"] for line in case["plan"]])
        self.assertEqual(self.decide("compensate/cancel").status_code, 202)
        case = self.get(self.case_id)
        self.assertEqual((case["state"], case["plan"], case["shortfalls"]),
                         ("awaiting_receipt", before["plan"], before["shortfalls"]))
        self.assertGreater(case["plan_revision"], before["plan_revision"])

    def test_inventory_change_stops_compensation(self):
        self.to_shortfall(20)
        with mock.patch.object(shortfall, "read_inventory_hash", return_value="changed"):
            self.assertEqual(self.decide("compensate").status_code, 409)
        self.decide("compensate")
        with mock.patch.object(shortfall, "read_inventory_hash", return_value="changed"):
            self.decide("approve")
        case = self.get(self.case_id)
        self.assertEqual((case["state"], len(case["shortfalls"]), case["compensation"]), ("awaiting_receipt", 1, None))

    def test_old_constraint_can_be_removed_while_deciding_on_the_shortfall(self):
        self.to_shortfall(20)
        case = case_store.load_case(self.case_id)
        case["constraints"] = [{"type": "exclude_source", "value": site} for site in ("Warehouse", "Branch C", "Branch D")]
        case_store.save_case(case)
        self.assertEqual(self.decide("compensate").status_code, 409)
        seen = case["constraints"]
        self.assertEqual(self.decide("constraints/remove", index=0, constraints=seen).status_code, 202)
        # نقرة مزدوجة بنفس ما رآه: لا تحذف القيد الذي أخذ مكان الأول
        self.assertEqual(self.decide("constraints/remove", index=0, constraints=seen).status_code, 409)
        self.assertEqual(len(self.get(self.case_id)["constraints"]), 2)
        self.assertEqual(self.decide("compensate").status_code, 202)
        case = self.get(self.case_id)
        self.assertEqual([line["from"] for line in case["plan"]], ["Warehouse"])
        self.decide("reject", line_id="L1", constraint={"type": "exclude_lot", "value": "ZZ-1"})
        self.assertEqual(len(self.get(self.case_id)["constraints"]), 3)
        self.decide("compensate/cancel")
        self.assertEqual(len(self.get(self.case_id)["constraints"]), 2)  # قيد التعويض ذهب مع إلغائه

    def test_constraint_cannot_be_removed_on_receipt_without_a_shortfall(self):
        self.to_receipt()
        case = case_store.load_case(self.case_id)
        case["constraints"] = [{"type": "max_qty", "value": 50}]
        case_store.save_case(case)
        self.assertEqual(self.decide("constraints/remove", index=0, constraints=case["constraints"]).status_code, 409)

    def test_same_lot_on_two_rows_is_never_overdrawn(self):
        case = case_store.load_case(self.to_receipt()["case_id"])
        rows = shortfall.get_inventory_rows()
        original = next(row for row in rows if row["site"] == "Warehouse" and row["lot"] == "B311")
        split = [row for row in rows if row is not original] + [{**original, "qty": 30}, {**original, "qty": 90}]
        with mock.patch.object(shortfall, "get_inventory_rows", return_value=split):
            after = shortfall.rows_after_rounds(case, [case])
            left = sum(row["qty"] for row in after if row["site"] == "Warehouse" and row["lot"] == "B311")
            self.assertEqual(left, 120 - sum(line["qty"] for line in case["plan"]))
        with mock.patch.object(shortfall, "get_inventory_rows", return_value=[{**row, "qty": 1} for row in rows]):
            with self.assertRaises(ValueError):
                shortfall.rows_after_rounds(case, [case])

    def test_crash_after_sending_does_not_send_twice(self):
        self.to_shortfall(20)
        self.decide("compensate")
        with mock.patch.object(shortfall, "deliver", side_effect=RuntimeError("server died")):
            self.decide("approve")
        case = self.get(self.case_id)
        self.assertEqual((case["state"], case["alerts"][0]["error"]), ("executing", "unconfirmed"))
        with mock.patch.object(shortfall, "deliver") as deliver:
            self.assertEqual(self.post("resume", x=1).status_code, 202)
        deliver.assert_not_called()
        self.assertEqual(self.get(self.case_id)["state"], "awaiting_receipt")
        with mock.patch.object(alerts, "_send_smtp", return_value=None):
            self.assertEqual(self.post("alerts/resend", site="Branch A").status_code, 202)  # القرار للصيدلي

    def test_old_phone_request_and_cancelled_link_die(self):
        self.to_shortfall(20)
        case = case_store.load_case(self.case_id)
        case["phone_approval"] = {"nonce": "old", "used": False}
        case_store.save_case(case)
        self.decide("compensate")
        self.assertIsNone(case_store.load_case(self.case_id)["phone_approval"])
        revision = self.get(self.case_id)["plan_revision"]
        self.decide("compensate/cancel")
        self.assertGreater(self.get(self.case_id)["plan_revision"], revision)

    def test_report_keeps_the_first_round(self):
        self.to_shortfall(20)
        self.decide("compensate")
        self.decide("approve")
        self.branch("receipt", "Branch A")
        sections = {item["name"]: item for item in build_export_sections(self.get(self.case_id))}
        receipts = str(sections["receipts"]["table"])
        self.assertEqual((receipts.count("Branch A"), receipts.count("Branch B")), (2, 1))
        self.assertNotIn("None", receipts)
        self.assertEqual(len(sections["alerts"]["table"]["rows"]), 3)
        self.assertIn("earlier_approvals_at", str(sections["approval_2"]))

    def test_settling_a_report_the_pharmacist_has_not_seen_is_refused(self):
        self.to_receipt()
        self.branch("receipt-issue", "Branch A", received_qty=30, kind="short")
        self.branch("receipt-issue", "Branch A", received_qty=0, kind="wrong_lot")
        stale = self.decide("receipt-settle", site="Branch A", accepted_qty=30, issues_seen=1)
        self.assertEqual((stale.status_code, "Branch A" in self.get(self.case_id)["received_sites"]), (409, False))
        self.assertEqual(self.decide("receipt-settle", site="Branch A", accepted_qty=0, issues_seen=2).status_code, 202)

    def test_settle_boundaries(self):
        self.to_receipt()
        self.assertEqual(self.decide("receipt-settle", site="Branch A", accepted_qty=10).status_code, 409)  # بلا مشكلة
        self.assertEqual(self.decide("compensate").status_code, 409)  # الفروع لم تُحسم
        self.branch("receipt-issue", "Branch A", received_qty=40, kind="damaged")
        self.assertEqual(self.decide("receipt-settle", site="Branch A", accepted_qty=40).status_code, 409)
        self.assertEqual(self.decide("receipt-settle", site="Branch A", accepted_qty=-1).status_code, 409)
        self.assertEqual(self.decide("receipt-settle", site="Branch A", accepted_qty=True).status_code, 422)
        self.assertEqual(self.decide("receipt-settle", site="Branch A", accepted_qty=0).status_code, 202)

    def test_alert_with_another_quantity_is_rejected_and_facts_are_appended(self):
        def alert(body):
            return tool_use_response("send_alert", {**ALERT_INPUT, "body": body, "channel": "dashboard"})
        script = [alert("ستصلكم 400 علبة من B311"), alert("ستصلكم 50 علبة من B311"),  # 50 كمية الفرع B
                  alert("ستصلكم ٤٠ علبة من B311"), tool_use_response("send_alert", ALERT_B_INPUT), EXECUTING_SCRIPT[-1]]
        case = self.to_receipt(script)
        self.assertEqual(case["state"], "awaiting_receipt")
        rejected = [e for e in case["audit_chain"] if e["action"] == "tool_error"]
        self.assertEqual(len(rejected), 2)
        self.assertEqual({a["channel"] for a in case["alerts"]}, {"email"})  # القناة من الكود
        self.assertIn("40 علبة، الدفعة البديلة B311", case["alerts"][0]["body"])

    def test_failed_email_can_be_resent_once_it_works(self):
        case = self.to_receipt()
        self.assertEqual((case["alerts"][0]["status"], case["alerts"][0]["error"]), ("queued", "not_configured"))
        with mock.patch.object(alerts, "_send_smtp", return_value=None) as smtp:
            self.assertEqual(self.post("alerts/resend", site="Branch A").status_code, 202)
        smtp.assert_called_once()
        alert = self.get(self.case_id)["alerts"][0]
        self.assertEqual((alert["status"], alert["attempts"]), ("sent", 2))
        self.assertNotIn("error", alert)
        self.assertEqual(self.post("alerts/resend", site="Branch A").status_code, 409)  # المرسل لا يُعاد
        for _ in range(alert_sender.MAX_SEND_ATTEMPTS):
            last = self.post("alerts/resend", site="Branch B").status_code
        self.assertEqual(last, 409)

    def test_recorded_mode_never_sends_real_email(self):
        with mock.patch.dict("os.environ", {"RECALLCRAFT_OFFLINE": "1"}), \
                mock.patch.object(alerts, "SMTP_USER", "u"), mock.patch.object(alerts, "SMTP_PASS", "p"), \
                mock.patch.object(alerts.smtplib, "SMTP_SSL") as smtp:
            self.assertEqual(alerts.send_alert("a@b.test", "s", "b", "C", "email")["error"], "recorded_mode")
        smtp.assert_not_called()

    def test_pharmacist_key_closes_everything_except_the_signed_branch_link(self):
        self.to_receipt()
        tokens = self.branch_tokens(self.case_id)
        path = f"/api/cases/{self.case_id}"
        branch = {"X-Branch-Token": tokens["Branch A"], "X-Branch-Site": "Branch%20A"}
        with mock.patch.dict("os.environ", {"RECALLCRAFT_PHARMACIST_KEY": "مفتاح-طويل"}):
            for url in ("/api/cases", path, path + "/branch-links", path + "/export/xml"):
                self.assertEqual(self.http.get(url).status_code, 401, url)
                self.assertEqual(self.http.get(url, headers={"X-Pharmacist-Key": "wrong"}).status_code, 401, url)
            self.assertEqual(self.decide_raw("approve", 1).status_code, 401)
            good = {"X-Pharmacist-Key": quote("مفتاح-طويل")}
            self.assertEqual(self.http.get("/api/cases", headers=good).status_code, 200)
            self.assertEqual(self.http.get(path, headers=branch).status_code, 200)  # الفرع يقرأ قضيته فقط
            for url in ("/api/cases", path + "/branch-links", path + "/export/xml"):
                self.assertEqual(self.http.get(url, headers=branch).status_code, 401, url)
            self.assertEqual(self.http.get(path, headers={**branch, "X-Branch-Site": "Branch%20B"}).status_code, 401)
            self.assertEqual(self.post("receipt", site="Branch A", token=tokens["Branch A"]).status_code, 200)
            self.assertEqual(self.post("receipt", site="Branch B", token="bad").status_code, 403)
            self.assertEqual(self.http.get("/live.html").status_code, 200)

    def decide_raw(self, path, revision):
        return self.post(path, plan_revision=revision)

    def test_pharmacist_is_emailed_when_a_branch_reports_an_issue(self):
        self.to_receipt()
        run = mock.patch.object(live_app._executor, "submit", side_effect=lambda job, *args: job(*args))
        with run as submit:
            self.branch("receipt-issue", "Branch A", received_qty=20, kind="short")
        submit.assert_not_called()  # بلا بريد مضبوط لا يحدث شيء
        with run, mock.patch.dict("os.environ", {"RECALLCRAFT_PHARMACIST_EMAIL": "ph@example.test"}), \
                mock.patch.object(alerts, "_send_smtp", return_value=None) as smtp:
            self.assertEqual(self.branch("receipt-issue", "Branch A", received_qty=20, kind="damaged", note="كرتونة مبلولة").status_code, 200)
        to, subject, body = smtp.call_args.args
        self.assertEqual(to, "ph@example.test")
        self.assertIn("وصل 20 علبة من 40", body)
        self.assertIn("كرتونة مبلولة", body)
        case = self.get(self.case_id)
        self.assertEqual(case["audit_chain"][-1]["action"], "pharmacist_emailed")
        with run, mock.patch.dict("os.environ", {"RECALLCRAFT_PHARMACIST_EMAIL": "ph@example.test"}), \
                mock.patch.object(alerts, "_send_smtp", side_effect=RuntimeError("boom")):
            self.assertEqual(self.branch("receipt-issue", "Branch B", received_qty=1, kind="short").status_code, 200)
        self.assertEqual(len(self.get(self.case_id)["receipt_issues"]), 3)  # المشكلة محفوظة رغم فشل الإيميل

    def test_bad_date_is_refused_before_a_case_opens(self):
        before = len(case_store.list_cases())
        response = self.http.post("/api/cases", json={"raw_text": "x", "as_of": "banana"})
        self.assertEqual((response.status_code, len(case_store.list_cases())), (422, before))
        self.assertEqual(self.http.get("/openapi.json").status_code, 404)
        self.assertTrue(str(self.http.get("/dashboard.html").url).endswith("/live.html"))


if __name__ == "__main__":
    unittest.main()
