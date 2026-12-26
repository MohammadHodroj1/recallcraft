"""اختبارات طبقة HTTP الرفيعة: قضية جديدة حتى الإغلاق عبر الوكيل الحقيقي وعميل Claude وهمي."""
import os
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest import mock

from fastapi.testclient import TestClient

from backend.agent import branch_links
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

    def create_case(self, **extra):
        live_app.CLIENT = ScriptedClient(MATCHING_SCRIPT)
        response = self.http.post("/api/cases", json={"raw_text": RAW, "as_of": AS_OF, **extra})
        self.assertEqual(response.status_code, 202)
        return response.json()["case_id"]

    def branch_tokens(self, case_id):
        """الرمز من رابط كل وجهة كما يعطيه الخادم لصفحة الصيدلي."""
        from urllib.parse import parse_qs, urlparse
        links = self.http.get(f"/api/cases/{case_id}/branch-links").json()
        return {link["site"]: parse_qs(urlparse(link["url"]).query)["token"][0] for link in links}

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
        tokens = self.branch_tokens(case_id)
        self.assertEqual(sorted(tokens), ["Branch A", "Branch B"])
        body = lambda site, token=None: {"site": site, "token": token or tokens.get(site)}
        self.assertEqual(self.http.post(receipt, json=body("Branch B")).json()["received_sites"],
                         ["Branch B"])
        again = self.http.post(receipt, json=body("Branch B")).json()  # التكرار لا يغير شيئاً
        self.assertEqual(again["received_sites"], ["Branch B"])
        self.assertEqual(again["state"], "awaiting_receipt")
        # موقع ليس وجهة: لا رابط له، فرابط فرع آخر يُرفض قبل أي شيء
        self.assertEqual(self.http.post(receipt, json=body("Branch C", tokens["Branch A"])).status_code, 403)
        done = self.http.post(receipt, json=body("Branch A")).json()
        self.assertEqual((done["state"], done["close_reason"]), ("closed", "done"))

    def test_second_case_does_not_change_first(self):
        first_id, _ = self.to_plan_approval()
        first_before = self.get(first_id)
        second_id = self.create_case(duplicate_ok=True)
        self.assertNotEqual(first_id, second_id)
        self.assertEqual(self.get(first_id), first_before)

    def test_open_notice_is_not_analysed_twice_unless_chosen(self):
        first_id = self.create_case()
        again = {"raw_text": "  " + RAW.upper().replace("\n", "\r\n") + "\n", "as_of": AS_OF}
        with mock.patch.object(live_app, "_start") as start:
            reply = self.http.post("/api/cases", json=again)
            self.assertEqual(reply.status_code, 409)
            self.assertEqual(reply.json()["open_case"], {"case_id": first_id, "state": "awaiting_confirmation"})
            start.assert_not_called()  # بلا تكلفة
            self.assertEqual(len(self.http.get("/api/cases").json()), 1)
            chosen = self.http.post("/api/cases", json={**again, "duplicate_ok": True})
            self.assertEqual(chosen.status_code, 202)
        entry = self.get(chosen.json()["case_id"])["audit_chain"][0]
        self.assertEqual((entry["actor"], entry["action"]), ("user", "duplicate_accepted"))
        self.assertIn(first_id, entry["details"])

    def test_closed_or_different_notice_opens_normally(self):
        first_id = self.create_case()
        other = self.http.post("/api/cases", json={"raw_text": RAW.replace("204", "205"), "as_of": AS_OF})
        self.assertEqual(other.status_code, 202)
        case = live_app.case_store.load_case(first_id)
        case["state"] = "closed"
        live_app.case_store.save_case(case)
        self.create_case()

    def test_two_clicks_at_once_open_one_case(self):
        with mock.patch.object(live_app, "_start"), ThreadPoolExecutor(max_workers=4) as pool:
            codes = list(pool.map(lambda _: self.http.post("/api/cases", json={"raw_text": RAW}).status_code, range(4)))
        self.assertEqual(sorted(codes), [202, 409, 409, 409])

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
        self.assertIsNone(self.get(self.create_case(duplicate_ok=True))["previous_plan"])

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
                               json={"index": 0, "plan_revision": case["plan_revision"], "constraints": capped["constraints"]})
        self.assertEqual(stale.status_code, 409)
        live_app.CLIENT = ScriptedClient(PLANNING_SCRIPT)
        response = self.http.post(f"/api/cases/{case_id}/constraints/remove",
                                  json={"index": 0, "plan_revision": capped["plan_revision"], "constraints": capped["constraints"]})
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

    def test_concurrent_resumes_schedule_only_one_worker(self):
        for state in ("matching", "planning", "executing"):
            with self.subTest(state=state):
                case = live_app.new_case(RAW, as_of=AS_OF)
                case["state"] = state
                live_app.case_store.save_case(case)
                case_id = case["case_id"]
                self.addCleanup(live_app._busy.discard, case_id)
                lock = live_app._lock(case_id)
                ready = threading.Barrier(2)

                def same_lock(_):
                    ready.wait(timeout=5)  # كلا الطلبين اجتاز فحص busy الأول قبل وصوله للقفل
                    return lock

                def resume():
                    try:
                        live_app.resume(case_id)
                        return 202
                    except live_app.HTTPException as error:
                        return error.status_code

                with mock.patch.object(live_app, "_lock", side_effect=same_lock), \
                        mock.patch.object(live_app, "_start", side_effect=live_app._busy.add) as start:
                    with ThreadPoolExecutor(max_workers=2) as pool:
                        requests = [pool.submit(resume) for _ in range(2)]
                        statuses = [request.result(timeout=10) for request in requests]
                self.assertEqual(sorted(statuses), [202, 409])
                start.assert_called_once_with(case_id)
                saved = live_app.case_store.load_case(case_id)
                self.assertEqual(sum(e["action"] == "resume" for e in saved["audit_chain"]), 1)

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


    # --- روابط الفروع الموقّعة ---
    def to_receipt(self):
        case_id, case = self.to_plan_approval()
        live_app.CLIENT = ScriptedClient(EXECUTING_SCRIPT)
        self.http.post(f"/api/cases/{case_id}/approve", json={"plan_revision": case["plan_revision"]})
        return case_id

    def test_receipt_without_or_with_wrong_token_is_refused_and_not_logged(self):
        case_id = self.to_receipt()
        before = len(self.get(case_id)["audit_chain"])
        receipt = f"/api/cases/{case_id}/receipt"
        tokens = self.branch_tokens(case_id)
        no_token = self.http.post(receipt, json={"site": "Branch B"})
        self.assertEqual(no_token.status_code, 403)
        self.assertIn("بلا توقيع", no_token.json()["detail"])
        other_branch = self.http.post(receipt, json={"site": "Branch B", "token": tokens["Branch A"]})
        self.assertEqual(other_branch.status_code, 403)
        case = self.get(case_id)
        self.assertEqual(case["received_sites"], [])
        self.assertEqual(len(case["audit_chain"]), before)

    def test_link_from_old_plan_revision_is_refused(self):
        case_id = self.to_receipt()
        revision = self.get(case_id)["plan_revision"]
        stale = branch_links.make_token(case_id, "Branch B", revision - 1)
        response = self.http.post(f"/api/cases/{case_id}/receipt", json={"site": "Branch B", "token": stale})
        self.assertEqual(response.status_code, 403)
        self.assertIn("قديمة", response.json()["detail"])

    def test_tokens_never_stored_in_case_or_shown_in_view(self):
        case_id = self.to_receipt()
        tokens = self.branch_tokens(case_id)
        text = self.http.get(f"/api/cases/{case_id}").text
        for token in tokens.values():
            self.assertNotIn(token.split(".")[1], text)

    def test_links_empty_before_approval(self):
        case_id, _ = self.to_plan_approval()
        self.assertEqual(self.http.get(f"/api/cases/{case_id}/branch-links").json(), [])

    def test_google_link_result_is_added_to_the_view_only_while_it_is_valid(self):
        found = [{"url": "https://phish.example.test/a", "threat_type": "SOCIAL_ENGINEERING"}]
        case = {"case_id": "CASE-aaaaaa", "state": "awaiting_confirmation", "plan": [],
                "link_check": {"urls_checked": 1, "source": "live", "unsafe": ["from an old saved case"]}}
        counted = {"urls_checked": 1, "source": "live"}
        with mock.patch.object(live_app, "read_link_result", return_value=found):
            self.assertEqual(live_app._view(case)["link_check"], {**counted, "unsafe": found})
            self.assertEqual(live_app._view({**case, "state": "closed"})["link_check"], counted)
            self.assertIsNone(live_app._view({**case, "link_check": None})["link_check"])
        with mock.patch.object(live_app, "read_link_result", return_value=None):
            self.assertEqual(live_app._view(case)["link_check"], counted)

    def test_phone_nonce_is_hidden_from_view(self):
        case_id, _ = self.to_plan_approval()
        path = os.path.join(os.environ["RECALLCRAFT_CASES_DIR"], f"{case_id}.json")
        from backend.agent import case_store
        case = case_store.load_case(case_id)
        case["phone_approval"] = {"nonce": "secret123", "state": case["state"]}
        case_store.save_case(case)
        view = self.get(case_id)
        self.assertNotIn("nonce", view["phone_approval"])
        self.assertEqual(case_store.load_case(case_id)["phone_approval"]["nonce"], "secret123")


    # --- النقص عند الاستلام ---
    def test_shortfall_is_recorded_but_not_counted_as_receipt(self):
        case_id = self.to_receipt()
        tokens = self.branch_tokens(case_id)
        path = f"/api/cases/{case_id}/receipt-issue"
        expected = sum(l["qty"] for l in self.get(case_id)["plan"] if l["to"] == "Branch B")
        body = {"site": "Branch B", "token": tokens["Branch B"], "received_qty": expected - 10, "note": " كرتونة   ناقصة "}
        case = self.http.post(path, json=body).json()
        self.assertEqual(case["state"], "awaiting_receipt")
        self.assertEqual(case["received_sites"], [])
        issue = case["receipt_issues"][-1]
        self.assertEqual((issue["received_qty"], issue["expected_qty"], issue["note"]), (expected - 10, expected, "كرتونة ناقصة"))
        self.assertEqual(case["audit_chain"][-1]["action"], "receipt_issue")
        # الباقي وصل: التأكيد الكامل ما زال ممكناً، والنقص يبقى في السجل
        full = self.http.post(f"/api/cases/{case_id}/receipt", json={"site": "Branch B", "token": tokens["Branch B"]}).json()
        self.assertEqual(full["received_sites"], ["Branch B"])
        self.assertEqual(len(full["receipt_issues"]), 1)
        # بعد التأكيد الكامل لا نقبل نقصاً جديداً لنفس الفرع
        self.assertEqual(self.http.post(path, json=body).status_code, 409)

    def test_shortfall_bounds_and_token(self):
        case_id = self.to_receipt()
        tokens = self.branch_tokens(case_id)
        path = f"/api/cases/{case_id}/receipt-issue"
        expected = sum(l["qty"] for l in self.get(case_id)["plan"] if l["to"] == "Branch A")
        ok = lambda qty: self.http.post(path, json={"site": "Branch A", "token": tokens["Branch A"], "received_qty": qty}).status_code
        self.assertEqual(ok(expected), 409)  # وصل كله: هذا استلام كامل لا نقص
        self.assertEqual(ok(-1), 409)
        self.assertEqual(ok(0), 200)  # لم يصل شيء: حد صالح
        wrong = self.http.post(path, json={"site": "Branch A", "token": tokens["Branch B"], "received_qty": 1})
        self.assertEqual(wrong.status_code, 403)
        long_note = self.http.post(path, json={"site": "Branch A", "token": tokens["Branch A"], "received_qty": 1, "note": "x" * 301})
        self.assertEqual(long_note.status_code, 422)


    def test_issue_kinds_and_report_cap(self):
        case_id = self.to_receipt()
        tokens = self.branch_tokens(case_id)
        path = f"/api/cases/{case_id}/receipt-issue"
        expected = sum(l["qty"] for l in self.get(case_id)["plan"] if l["to"] == "Branch A")
        post = lambda **extra: self.http.post(path, json={"site": "Branch A", "token": tokens["Branch A"], **extra})
        # دفعة خطأ قد تصل بالعدد الكامل: هذا ليس استلاماً
        wrong = post(kind="wrong_lot", received_qty=expected)
        self.assertEqual(wrong.status_code, 200)
        self.assertEqual(wrong.json()["receipt_issues"][-1]["kind"], "wrong_lot")
        self.assertEqual(wrong.json()["received_sites"], [])
        self.assertEqual(post(kind="damaged", received_qty=expected + 1).status_code, 409)
        self.assertEqual(post(kind="stolen", received_qty=1).status_code, 409)
        for _ in range(4):
            self.assertEqual(post(kind="short", received_qty=1).status_code, 200)
        self.assertEqual(post(kind="short", received_qty=1).status_code, 409)  # السادس يُرفض
        self.assertEqual(len(self.get(case_id)["receipt_issues"]), 5)

    def test_issue_quantity_must_be_a_real_integer(self):
        case_id = self.to_receipt()
        tokens = self.branch_tokens(case_id)
        path = f"/api/cases/{case_id}/receipt-issue"
        for qty in (True, False, "5", 5.0):
            response = self.http.post(path, json={"site": "Branch A", "token": tokens["Branch A"], "received_qty": qty})
            self.assertEqual(response.status_code, 422, qty)
        note = self.http.post(path, json={"site": "Branch A", "token": tokens["Branch A"], "received_qty": 1,
                                          "note": "رابطي " + tokens["Branch A"]}).json()["receipt_issues"][-1]["note"]
        self.assertNotIn(tokens["Branch A"].split(".")[1], note)


if __name__ == "__main__":
    unittest.main()
