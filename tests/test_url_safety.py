"""اختبارات فحص الروابط بـ Google Safe Browsing بلا إنترنت: httpx مقلد دائماً."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import httpx

from backend.agent import external_http, url_safety
from backend.agent.agent_loop import store_tool_result
from backend.agent.external_http import ExternalToolError
from backend.agent.prompts import STATE_GOALS, summarize_case
from backend.agent.state_rules import check_tool_allowed
from backend.agent.tool_registry import (
    FORCED_ARGUMENT_NAMES,
    TOOL_FUNCTIONS,
    TOOL_SCHEMAS,
    build_forced_arguments,
    filter_agent_arguments,
)
from backend.agent.url_safety import check_notice_links, extract_urls, read_link_result

KEY = "SECRET-KEY-123"
TEXT = "Details at https://good.example.com/a, and www.bad.example.org/x. Again https://good.example.com/a"


def fake_response(payload=None, status=200):
    response = mock.Mock(status_code=status)
    response.json.return_value = payload
    return response


class UrlTestCase(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        patcher = mock.patch.dict(os.environ)
        patcher.start()
        self.addCleanup(patcher.stop)
        for name in ("RECALLCRAFT_OFFLINE", "RECALLCRAFT_RECORD", "GOOGLE_SAFE_BROWSING_KEY"):
            os.environ.pop(name, None)
        self.addCleanup(url_safety._results.clear)
        patcher = mock.patch.object(external_http, "RECORDED_DIR", Path(self.temp_dir.name))
        patcher.start()
        self.addCleanup(patcher.stop)


class ExtractTests(unittest.TestCase):
    def test_extracts_dedupes_and_strips_punctuation(self):
        self.assertEqual(extract_urls(TEXT), ["https://good.example.com/a", "www.bad.example.org/x"])

    def test_caps_at_twenty(self):
        text = " ".join(f"https://site{number}.com" for number in range(30))
        self.assertEqual(len(extract_urls(text)), 20)

    def test_no_urls(self):
        self.assertEqual(extract_urls("no links here"), [])


class CheckLinksTests(UrlTestCase):
    def test_no_urls_no_network(self):
        os.environ["GOOGLE_SAFE_BROWSING_KEY"] = KEY
        with mock.patch("httpx.post", side_effect=AssertionError("no network")):
            self.assertEqual(check_notice_links("C1", "plain text"),
                             {"urls_checked": 0, "source": "none"})

    def test_no_key_skips_without_network(self):
        with mock.patch("httpx.post", side_effect=AssertionError("no network")):
            self.assertEqual(check_notice_links("C1", TEXT),
                             {"urls_checked": 2, "skipped": "no api key", "source": "none"})
        self.assertIsNone(read_link_result("C1"))

    def test_unsafe_response(self):
        os.environ["GOOGLE_SAFE_BROWSING_KEY"] = KEY
        payload = {"matches": [{"threatType": "SOCIAL_ENGINEERING", "threat": {"url": "www.bad.example.org/x"}}]}
        with mock.patch("httpx.post", return_value=fake_response(payload)) as post:
            result = check_notice_links("C1", TEXT)
        self.assertEqual(result, {"urls_checked": 2, "source": "live"})  # Claude والقضية يعرفان العدد فقط
        self.assertEqual(read_link_result("C1"), [{"url": "www.bad.example.org/x", "threat_type": "SOCIAL_ENGINEERING"}])
        self.assertIsNone(read_link_result("C2"))
        body = post.call_args.kwargs["json"]
        self.assertEqual(body["client"], {"clientId": "recallcraft", "clientVersion": "1.0"})
        self.assertEqual(body["threatInfo"]["platformTypes"], ["ANY_PLATFORM"])
        self.assertEqual(len(body["threatInfo"]["threatEntries"]), 2)

    def test_safe_response_is_empty_object(self):
        os.environ["GOOGLE_SAFE_BROWSING_KEY"] = KEY
        with mock.patch("httpx.post", return_value=fake_response({})):
            result = check_notice_links("C1", TEXT)
        self.assertEqual(result, {"urls_checked": 2, "source": "live"})
        self.assertEqual(read_link_result("C1"), [])

    def test_result_disappears_when_google_says_it_expires(self):
        os.environ["GOOGLE_SAFE_BROWSING_KEY"] = KEY
        bad = {"threatType": "MALWARE", "threat": {"url": "www.bad.example.org/x"}}
        cases = [("300.000s", 299, 301), ("60s", 59, 61), ("7200s", 1799, 1801), (None, 299, 301), ("soon", 299, 301)]
        for duration, still_valid, expired in cases:
            payload = {"matches": [{**bad, "cacheDuration": duration}, {**bad, "cacheDuration": "9000s"}]}
            with self.subTest(duration=duration), mock.patch("backend.agent.url_safety.time") as clock, \
                    mock.patch("httpx.post", return_value=fake_response(payload)):
                clock.monotonic.return_value = 1000
                check_notice_links("C1", TEXT)
                clock.monotonic.return_value = 1000 + still_valid
                self.assertEqual(len(read_link_result("C1")), 2)
                clock.monotonic.return_value = 1000 + expired
                self.assertIsNone(read_link_result("C1"))
                self.assertNotIn("C1", url_safety._results)  # حُذفت، لا أُخفيت فقط

    def test_recorded_result_is_never_shown_as_a_warning(self):
        os.environ.update(GOOGLE_SAFE_BROWSING_KEY=KEY, RECALLCRAFT_RECORD="1")
        payload = {"matches": [{"threatType": "MALWARE", "threat": {"url": "www.bad.example.org/x"}}]}
        with mock.patch("httpx.post", return_value=fake_response(payload)):
            check_notice_links("C1", TEXT)
        os.environ["RECALLCRAFT_OFFLINE"] = "1"
        self.assertEqual(check_notice_links("C1", TEXT), {"urls_checked": 2, "source": "recorded"})
        self.assertIsNone(read_link_result("C1"))

    def test_key_not_in_recording_or_errors(self):
        os.environ["GOOGLE_SAFE_BROWSING_KEY"] = KEY
        os.environ["RECALLCRAFT_RECORD"] = "1"
        with mock.patch("httpx.post", return_value=fake_response({})):
            check_notice_links("C1", TEXT)
        files = list(Path(self.temp_dir.name).rglob("*.json"))
        self.assertEqual(len(files), 1)
        self.assertNotIn(KEY, str(files[0]))
        self.assertNotIn(KEY, files[0].read_text(encoding="utf-8"))
        error = httpx.ConnectError(f"failed for https://x?key={KEY}")
        with mock.patch("httpx.post", side_effect=error):
            with self.assertRaises(ExternalToolError) as raised:
                check_notice_links("C1", TEXT)
        self.assertNotIn(KEY, str(raised.exception))
        self.assertIsNone(raised.exception.__cause__)
        with mock.patch("httpx.post", return_value=fake_response(status=403)):
            with self.assertRaisesRegex(ExternalToolError, "HTTP 403") as raised:
                check_notice_links("C1", TEXT)
        self.assertNotIn(KEY, str(raised.exception))

    def test_recording_key_does_not_depend_on_api_key(self):
        os.environ["RECALLCRAFT_RECORD"] = "1"
        for key in ("one", "two"):
            os.environ["GOOGLE_SAFE_BROWSING_KEY"] = key
            with mock.patch("httpx.post", return_value=fake_response({})):
                check_notice_links("C1", TEXT)
        self.assertEqual(len(list(Path(self.temp_dir.name).rglob("*.json"))), 1)

    def test_offline_reads_recording(self):
        os.environ["GOOGLE_SAFE_BROWSING_KEY"] = KEY
        os.environ["RECALLCRAFT_RECORD"] = "1"
        with mock.patch("httpx.post", return_value=fake_response({})):
            check_notice_links("C1", TEXT)
        os.environ.pop("RECALLCRAFT_RECORD")
        os.environ["RECALLCRAFT_OFFLINE"] = "1"
        with mock.patch("httpx.post", side_effect=AssertionError("no network")):
            self.assertEqual(check_notice_links("C1", TEXT)["source"], "recorded")


class WiringTests(unittest.TestCase):
    def test_registered_and_allowed_in_matching_only(self):
        self.assertIn("check_notice_links", TOOL_FUNCTIONS)
        self.assertTrue(check_tool_allowed("matching", "check_notice_links")[0])
        self.assertFalse(check_tool_allowed("planning", "check_notice_links")[0])

    def test_schema_exposes_only_case_id(self):
        schema = next(tool for tool in TOOL_SCHEMAS if tool["name"] == "check_notice_links")
        self.assertEqual(list(schema["input_schema"]["properties"]), ["case_id"])
        case = {"case_id": "C1"}
        self.assertEqual(filter_agent_arguments(case, "check_notice_links", {"case_id": "C1", "raw_text": "evil"}),
                         {"case_id": "C1"})

    def test_raw_text_is_forced_by_code(self):
        self.assertEqual(FORCED_ARGUMENT_NAMES["check_notice_links"], ["case_id", "raw_text"])
        case = {"case_id": "C1", "raw_text": TEXT, "notice": None, "constraints": [], "plan": []}
        self.assertEqual(build_forced_arguments(case, "check_notice_links", None),
                         {"case_id": "C1", "raw_text": TEXT})

    def test_store_summary_and_parse_reset(self):
        case = {}
        store_tool_result(case, "check_notice_links", {}, {"urls_checked": 1, "source": "live"})
        self.assertEqual(case["link_check"], {"urls_checked": 1, "source": "live"})
        store_tool_result(case, "parse_notice", {}, {"product": "x"})
        self.assertIsNone(case["link_check"])
        full_case = {"notice": None, "lines": [], "confirmed_rows": [], "impact": [], "plan": [],
                     "validation": [], "constraints": [], "alerts": [], "link_check": {"urls_checked": 3}}
        self.assertEqual(summarize_case(full_case)["link_check"], {"urls_checked": 3})

    def test_goal_leaves_the_link_verdict_to_google(self):
        goal = STATE_GOALS["matching"]
        self.assertIn("check_notice_links", goal)
        self.assertIn("never call a link safe or unsafe", goal)
        self.assertIn("summary_ar", goal)


if __name__ == "__main__":
    unittest.main()
