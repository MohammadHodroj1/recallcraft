"""اختبارات إشعار الهاتف وموافقته عبر ntfy بلا إنترنت: httpx ودوال الإرسال مقلدة دائماً."""
import json
import os
import unittest
from unittest import mock

import httpx

from backend.agent import phone_approvals
from backend.agent.agent import check_phone_approval, new_case
from backend.agent.agent_loop import finish_state_step
from backend.agent.case_lifecycle import apply_transition
from backend.agent.external_http import ExternalToolError
from backend.agent.phone_approvals import (build_plan_message, find_phone_decision,
                                           request_phone_approval)
from backend.agent.phone_notifier import (build_actions_header, publish_notification,
                                          read_replies)
from backend.data.tools import get_events
from tests.test_agent import (PLAN_LINES, PLAN_NOTICE, RAW, SUMMARY, AgentTestCase, current_hash)

TOPIC = "rc-test-secret-topic"


def sent_replies(case, decision="approve", nonce=None, case_id=None):
    """نص رد الهاتف كما يرسله الزر."""
    nonce = nonce or case["phone_approval"]["nonce"]
    return [f"{decision}:{case_id or case['case_id']}:{nonce}"]


class PhoneTestCase(AgentTestCase):
    def setUp(self):
        super().setUp()
        patcher = mock.patch.dict(os.environ)
        patcher.start()
        self.addCleanup(patcher.stop)
        os.environ.pop("RECALLCRAFT_OFFLINE", None)
        os.environ.pop("RECALLCRAFT_NTFY_URL", None)
        os.environ["RECALLCRAFT_NTFY_TOPIC"] = TOPIC

    def approval_case(self):
        return self.case_in_state("awaiting_plan_approval", notice=PLAN_NOTICE, plan=PLAN_LINES,
                                  validated_hash=current_hash())

    def sent_case(self):
        case = self.approval_case()
        with mock.patch.object(phone_approvals, "publish_notification", return_value="id1"):
            self.assertTrue(request_phone_approval(case))
        return case

    def actions(self, case):
        return [event["action"] for event in get_events(case["case_id"])]


class NotifierTests(PhoneTestCase):
    def test_actions_header_format(self):
        header = build_actions_header("https://ntfy.sh/t-reply",
                                      [("Approve", "approve:C:n"), ("Reject", "reject:C:n")])
        self.assertEqual(header, "http, Approve, https://ntfy.sh/t-reply, body=approve:C:n, clear=true; "
                                 "http, Reject, https://ntfy.sh/t-reply, body=reject:C:n, clear=true")

    def test_button_with_forbidden_char_rejected(self):
        for bad in ("a,b", "a;b", "a=b"):
            with self.assertRaises(ValueError):
                build_actions_header("u", [("Approve", bad)])

    def test_publish_posts_utf8_body_title_and_actions(self):
        response = mock.Mock(status_code=200)
        response.json.return_value = {"id": "abc"}
        with mock.patch("httpx.post", return_value=response) as post:
            message_id = publish_notification("Title", "نص عربي", [("Approve", "approve:C:n")])
        self.assertEqual(message_id, "abc")
        args, kwargs = post.call_args
        self.assertEqual(args[0], f"https://ntfy.sh/{TOPIC}")
        self.assertEqual(kwargs["content"], "نص عربي".encode("utf-8"))
        self.assertEqual(kwargs["headers"]["Title"], "Title")
        self.assertIn(f"https://ntfy.sh/{TOPIC}-reply", kwargs["headers"]["Actions"])

    def test_non_ascii_title_rejected(self):
        with self.assertRaises(ValueError):
            publish_notification("عنوان", "x")

    def test_http_error_becomes_external_tool_error(self):
        with mock.patch("httpx.post", return_value=mock.Mock(status_code=500)):
            with self.assertRaises(ExternalToolError):
                publish_notification("T", "x")
        with mock.patch("httpx.post", side_effect=httpx.ConnectError("down")):
            with self.assertRaises(ExternalToolError):
                publish_notification("T", "x")

    def test_read_replies_keeps_only_message_events(self):
        body = "\n".join([json.dumps({"event": "open"}),
                          json.dumps({"event": "message", "message": "approve:C:n"}),
                          "not json",
                          json.dumps({"event": "message", "message": "reject:C:n"})])
        with mock.patch("httpx.get", return_value=mock.Mock(status_code=200, text=body)) as get:
            self.assertEqual(read_replies(), ["approve:C:n", "reject:C:n"])
        self.assertEqual(get.call_args[0][0], f"https://ntfy.sh/{TOPIC}-reply/json")

    def test_offline_mode_makes_no_network_call(self):
        os.environ["RECALLCRAFT_OFFLINE"] = "1"
        with mock.patch("httpx.post") as post, mock.patch("httpx.get") as get:
            self.assertEqual(publish_notification("T", "x"), "offline")
            self.assertEqual(read_replies(), [])
        post.assert_not_called()
        get.assert_not_called()


class RequestTests(PhoneTestCase):
    def test_skipped_without_topic(self):
        os.environ.pop("RECALLCRAFT_NTFY_TOPIC")
        case = self.approval_case()
        with mock.patch.object(phone_approvals, "publish_notification") as publish:
            self.assertFalse(request_phone_approval(case))
        publish.assert_not_called()
        self.assertIn("phone_skipped", self.actions(case))
        self.assertIsNone(case["phone_approval"])

    def test_request_stores_pending_and_sends_buttons(self):
        case = self.approval_case()
        with mock.patch.object(phone_approvals, "publish_notification", return_value="id1") as publish:
            self.assertTrue(request_phone_approval(case))
        pending = case["phone_approval"]
        self.assertFalse(pending["used"])
        self.assertEqual(pending["state"], "awaiting_plan_approval")
        self.assertEqual(pending["plan_hash"], case["validated_hash"])
        buttons = publish.call_args[0][2]
        self.assertEqual(buttons, [("Approve", f"approve:{case['case_id']}:{pending['nonce']}"),
                                   ("Reject", f"reject:{case['case_id']}:{pending['nonce']}")])

    def test_publish_failure_logged_without_raising(self):
        case = self.approval_case()
        with mock.patch.object(phone_approvals, "publish_notification",
                               side_effect=ExternalToolError("ntfy down")):
            self.assertFalse(request_phone_approval(case))
        self.assertIn("phone_error", self.actions(case))

    def test_logs_never_contain_nonce_or_topic(self):
        case = self.sent_case()
        everything = json.dumps(get_events(case["case_id"]), ensure_ascii=False)
        self.assertNotIn(case["phone_approval"]["nonce"], everything)
        self.assertNotIn(TOPIC, everything)
        self.assertIn("phone_approval_sent", everything)

    def test_plan_message_has_plan_lines_and_fits_limit(self):
        case = self.approval_case()
        case["explanations"] = {"plan": {"lines": {"L1": "جملة شرح"}, "uncovered": ["موقع ناقص"]}}
        case["uncovered"] = [{"site": "Branch C", "missing_qty": 7}]
        message = build_plan_message(case)
        self.assertIn("Warehouse -> Branch A دفعة B311 كمية 40", message)
        self.assertIn("Warehouse -> Branch B دفعة B311 كمية 50", message)
        self.assertIn("Branch C", message)
        self.assertIn("جملة شرح", message)
        self.assertIn(case["case_id"], message)

    def test_plan_message_cut_to_3500_bytes_safely(self):
        case = self.approval_case()
        case["explanations"] = {"plan": {"lines": {"L1": "شرح طويل " * 2000}, "uncovered": []}}
        message = build_plan_message(case)
        self.assertLessEqual(len(message.encode("utf-8")), 3500)
        message.encode("utf-8").decode("utf-8")  # لا حرف مكسور


class DecisionTests(PhoneTestCase):
    def test_exact_match_approves(self):
        case = self.sent_case()
        self.assertEqual(find_phone_decision(case, sent_replies(case)), "approve")
        self.assertEqual(find_phone_decision(case, sent_replies(case, "reject")), "reject")

    def test_wrong_nonce_other_case_and_garbage_ignored(self):
        case = self.sent_case()
        for replies in (sent_replies(case, nonce="0" * 16), sent_replies(case, case_id="CASE-other"),
                        ["approve"], ["APPROVE:x"], [f"approve:{case['case_id']}:{case['phone_approval']['nonce']} "]):
            self.assertIsNone(find_phone_decision(case, replies))

    def test_no_pending_request_ignored(self):
        case = self.approval_case()
        self.assertIsNone(find_phone_decision(case, ["approve:x:y"]))

    def test_reused_nonce_ignored(self):
        case = self.sent_case()
        case["phone_approval"]["used"] = True
        self.assertIsNone(find_phone_decision(case, sent_replies(case)))

    def test_state_changed_ignored(self):
        case = self.sent_case()
        replies = sent_replies(case)
        case["state"] = "planning"
        self.assertIsNone(find_phone_decision(case, replies))

    def test_validated_hash_changed_ignored(self):
        case = self.sent_case()
        replies = sent_replies(case)
        case["validated_hash"] = "different"
        self.assertIsNone(find_phone_decision(case, replies))


class CheckTests(PhoneTestCase):
    def test_approve_reply_approves_plan_once(self):
        case = self.sent_case()
        with mock.patch.object(phone_approvals, "read_replies", return_value=sent_replies(case)):
            self.assertEqual(check_phone_approval(case), "approve")
            self.assertEqual(case["state"], "executing")
            self.assertTrue(case["phone_approval"]["used"])
            self.assertIn("phone_approved", self.actions(case))
            self.assertIsNone(check_phone_approval(case))  # نفس الرد لا يعمل ثانية

    def test_reject_reply_keeps_state(self):
        case = self.sent_case()
        with mock.patch.object(phone_approvals, "read_replies",
                               return_value=sent_replies(case, "reject")):
            self.assertEqual(check_phone_approval(case), "reject")
        self.assertEqual(case["state"], "awaiting_plan_approval")
        self.assertTrue(case["phone_approval"]["used"])
        details = [e["details"] for e in get_events(case["case_id"]) if e["action"] == "phone_rejected"]
        self.assertIn("review in dashboard", details[0])

    def test_wrong_reply_changes_nothing(self):
        case = self.sent_case()
        with mock.patch.object(phone_approvals, "read_replies",
                               return_value=sent_replies(case, nonce="0" * 16)):
            self.assertIsNone(check_phone_approval(case))
        self.assertEqual(case["state"], "awaiting_plan_approval")

    def test_read_error_logged_and_ignored(self):
        case = self.sent_case()
        with mock.patch.object(phone_approvals, "read_replies",
                               side_effect=ExternalToolError("boom")):
            self.assertIsNone(check_phone_approval(case))
        self.assertIn("phone_error", self.actions(case))

    def test_approve_with_changed_inventory_goes_back_to_planning(self):
        case = self.sent_case()
        pending_replies = sent_replies(case)
        with mock.patch.object(phone_approvals, "read_replies", return_value=pending_replies), \
                mock.patch("backend.agent.human_actions.read_inventory_hash", return_value="changed"):
            self.assertEqual(check_phone_approval(case), "approve")
        self.assertEqual(case["state"], "planning")
        self.assertIsNone(case["phone_approval"])


class HookTests(PhoneTestCase):
    def test_entering_planning_clears_phone_approval(self):
        case = self.sent_case()
        apply_transition(case, "planning", "user", "test")
        self.assertIsNone(case["phone_approval"])

    def test_new_case_has_no_phone_approval(self):
        self.assertIsNone(new_case(RAW)["phone_approval"])

    def test_finish_step_triggers_request(self):
        case = self.case_in_state("planning", notice=PLAN_NOTICE, plan=PLAN_LINES,
                                  validated_hash=current_hash())
        request = mock.Mock(input={"next_state": "awaiting_plan_approval", "reason": "ok",
                                   "summary_ar": SUMMARY})
        with mock.patch("backend.agent.agent_loop.check_transition_allowed", return_value=(True, "")), \
                mock.patch("backend.agent.agent_loop.request_phone_approval") as send:
            self.assertEqual(finish_state_step(case, request, set()), ("ok", False))
        send.assert_called_once_with(case)
        self.assertEqual(case["state"], "awaiting_plan_approval")

    def test_finish_step_survives_phone_failure(self):
        case = self.case_in_state("planning", notice=PLAN_NOTICE, plan=PLAN_LINES,
                                  validated_hash=current_hash())
        request = mock.Mock(input={"next_state": "awaiting_plan_approval", "reason": "ok",
                                   "summary_ar": SUMMARY})
        with mock.patch("backend.agent.agent_loop.check_transition_allowed", return_value=(True, "")), \
                mock.patch("backend.agent.agent_loop.request_phone_approval",
                           side_effect=RuntimeError("boom")):
            self.assertEqual(finish_state_step(case, request, set()), ("ok", False))
        self.assertEqual(case["state"], "awaiting_plan_approval")
        self.assertIn("phone_error", self.actions(case))


if __name__ == "__main__":
    unittest.main()
