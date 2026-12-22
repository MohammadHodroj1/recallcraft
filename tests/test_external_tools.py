"""اختبارات الأداتين الخارجيتين (RxNorm وopenFDA) بلا إنترنت: httpx مقلد دائماً."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import httpx

from backend.agent import external_http
from backend.agent.agent_loop import execute_tool_request, store_tool_result
from backend.agent.external_http import ExternalToolError, fetch_json
from backend.agent.openfda_recalls import search_fda_recalls
from backend.agent.rxnorm_lookup import build_search_term, lookup_drug_identity
from backend.agent.state_rules import check_tool_allowed
from backend.agent.tool_registry import FORCED_ARGUMENT_NAMES, build_forced_arguments

NOTICE = {"product": "Amoxicilin", "strength": "500 mg", "form": "Capsules", "lots": ["B-204"]}


def fake_response(payload=None, status=200, bad_json=False):
    response = mock.Mock(status_code=status)
    if bad_json:
        response.json.side_effect = ValueError("bad")
    else:
        response.json.return_value = payload
    return response


class ExternalTestCase(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        for name in ("RECALLCRAFT_OFFLINE", "RECALLCRAFT_RECORD"):
            patcher = mock.patch.dict(os.environ)
            patcher.start()
            self.addCleanup(patcher.stop)
            os.environ.pop(name, None)
        patcher = mock.patch.object(external_http, "RECORDED_DIR", Path(self.temp_dir.name))
        patcher.start()
        self.addCleanup(patcher.stop)


class FetchJsonTests(ExternalTestCase):
    def test_live_returns_data_and_source(self):
        with mock.patch("httpx.get", return_value=fake_response({"a": 1})):
            self.assertEqual(fetch_json("t", "http://x", {"q": 1}), ({"a": 1}, "live"))

    def test_timeout_raises_clear_error(self):
        with mock.patch("httpx.get", side_effect=httpx.TimeoutException("slow")):
            with self.assertRaisesRegex(ExternalToolError, "timed out"):
                fetch_json("t", "http://x")

    def test_http_error_and_bad_json(self):
        with mock.patch("httpx.get", return_value=fake_response(status=500)):
            with self.assertRaisesRegex(ExternalToolError, "HTTP 500"):
                fetch_json("t", "http://x")
        with mock.patch("httpx.get", return_value=fake_response(bad_json=True)):
            with self.assertRaisesRegex(ExternalToolError, "invalid JSON"):
                fetch_json("t", "http://x")

    def test_404_is_none_only_when_allowed(self):
        with mock.patch("httpx.get", return_value=fake_response(status=404)):
            self.assertEqual(fetch_json("t", "http://x", not_found_ok=True), (None, "live"))
            with self.assertRaises(ExternalToolError):
                fetch_json("t", "http://x")

    def test_record_then_offline_reads_same_data(self):
        os.environ["RECALLCRAFT_RECORD"] = "1"
        with mock.patch("httpx.get", return_value=fake_response({"a": 1})):
            fetch_json("t", "http://x", {"q": 1})
        self.assertEqual(len(list(Path(self.temp_dir.name).glob("t/*.json"))), 1)
        os.environ.pop("RECALLCRAFT_RECORD")
        os.environ["RECALLCRAFT_OFFLINE"] = "1"
        with mock.patch("httpx.get", side_effect=AssertionError("no network")):
            self.assertEqual(fetch_json("t", "http://x", {"q": 1}), ({"a": 1}, "recorded"))

    def test_offline_without_recording_raises(self):
        os.environ["RECALLCRAFT_OFFLINE"] = "1"
        with self.assertRaisesRegex(ExternalToolError, "no recorded response"):
            fetch_json("t", "http://x")


class RxNormTests(ExternalTestCase):
    def test_search_term(self):
        self.assertEqual(build_search_term(NOTICE), "Amoxicilin 500 mg Capsules")

    def test_identity_found_takes_best_candidate(self):
        approximate = {"approximateGroup": {"candidate": [{"rxcui": "1", "score": "40"},
                                                          {"rxcui": "723", "score": "90"}]}}
        properties = {"properties": {"name": "amoxicillin 500 MG Oral Capsule"}}
        with mock.patch("httpx.get", side_effect=[fake_response(approximate), fake_response(properties)]):
            result = lookup_drug_identity("C1", NOTICE)
        self.assertEqual(result, {"found": True, "rxcui": "723", "official_name": "amoxicillin 500 MG Oral Capsule",
                                  "search_term": "Amoxicilin 500 mg Capsules", "score": 90.0, "source": "live"})

    def test_identity_not_found(self):
        with mock.patch("httpx.get", return_value=fake_response({"approximateGroup": {}})):
            result = lookup_drug_identity("C1", NOTICE)
        self.assertEqual(result, {"found": False, "search_term": "Amoxicilin 500 mg Capsules", "source": "live"})

    def test_none_notice_raises(self):
        with self.assertRaises(ValueError):
            lookup_drug_identity("C1", None)


def fda_payload(code_info):
    return {"meta": {"results": {"total": 7}}, "results": [{
        "recall_number": "D-1-2026", "classification": "Class II", "status": "Ongoing",
        "reason_for_recall": "x" * 500, "recalling_firm": "Firm", "report_date": "20260101",
        "product_description": "Amoxicillin 500 mg capsules", "code_info": code_info}]}


class FdaTests(ExternalTestCase):
    def test_lot_found_ignoring_case_spaces_dashes(self):
        with mock.patch("httpx.get", return_value=fake_response(fda_payload("Lot b 204, exp 2027"))) as get:
            result = search_fda_recalls("C1", NOTICE)
        self.assertTrue(result["lot_found"])
        self.assertEqual(result["matching_lots"], ["B-204"])
        self.assertEqual(result["total_found"], 7)
        self.assertEqual(len(result["recalls"][0]["reason_for_recall"]), 300)
        self.assertEqual(get.call_args.kwargs["params"]["search"], 'product_description:"Amoxicilin"')
        self.assertEqual(get.call_args.kwargs["params"]["sort"], "report_date:desc")

    def test_lot_not_found(self):
        with mock.patch("httpx.get", return_value=fake_response(fda_payload("Lot Z999"))):
            result = search_fda_recalls("C1", NOTICE)
        self.assertFalse(result["lot_found"])
        self.assertEqual(result["matching_lots"], [])
        self.assertEqual(result["total_found"], 7)

    def test_404_means_no_results(self):
        with mock.patch("httpx.get", return_value=fake_response(status=404)):
            result = search_fda_recalls("C1", NOTICE)
        self.assertEqual(result, {"total_found": 0, "lot_found": False, "matching_lots": [],
                                  "recalls": [], "source": "live"})

    def test_timeout_raises(self):
        with mock.patch("httpx.get", side_effect=httpx.TimeoutException("slow")):
            with self.assertRaises(ExternalToolError):
                search_fda_recalls("C1", NOTICE)


class WiringTests(unittest.TestCase):
    NAMES = ("lookup_drug_identity", "search_fda_recalls")

    def test_allowed_in_matching_only(self):
        for name in self.NAMES:
            self.assertTrue(check_tool_allowed("matching", name)[0])
            self.assertFalse(check_tool_allowed("planning", name)[0])

    def test_forced_arguments_include_notice(self):
        case = {"case_id": "C1", "raw_text": "", "notice": NOTICE, "constraints": [], "plan": []}
        self.assertEqual(FORCED_ARGUMENT_NAMES["lookup_drug_identity"], ["case_id", "notice"])
        self.assertEqual(build_forced_arguments(case, "lookup_drug_identity", None),
                         {"case_id": "C1", "notice": NOTICE})
        identity = {"found": True, "official_name": "amoxicillin 500 MG Oral Capsule"}
        self.assertEqual(build_forced_arguments({**case, "drug_identity": identity}, "search_fda_recalls", None),
                         {"case_id": "C1", "notice": NOTICE, "drug_identity": identity})

    def test_fda_search_uses_rxnorm_name(self):
        from backend.agent.openfda_recalls import choose_search_name
        identity = {"found": True, "official_name": "amoxicillin 500 MG Oral Capsule"}
        self.assertEqual(choose_search_name({"product": "Amoxicilin"}, identity), "amoxicillin")
        self.assertEqual(choose_search_name({"product": "Amoxicilin"}, {"found": False}), "Amoxicilin")

    def test_store_and_parse_reset(self):
        case = {}
        store_tool_result(case, "lookup_drug_identity", {}, {"found": True})
        store_tool_result(case, "search_fda_recalls", {}, {"total_found": 0})
        self.assertEqual((case["drug_identity"], case["fda_check"]), ({"found": True}, {"total_found": 0}))
        store_tool_result(case, "parse_notice", {}, NOTICE)
        self.assertEqual((case["drug_identity"], case["fda_check"]), (None, None))

    def test_tool_failure_returns_error_to_claude(self):
        case = {"case_id": "C1", "raw_text": "", "notice": NOTICE, "constraints": [], "plan": [], "state": "matching"}
        request = mock.Mock(input={"case_id": "C1"})
        request.name = "search_fda_recalls"
        with mock.patch("backend.agent.agent_loop.log_case_event"), \
                mock.patch("httpx.get", side_effect=httpx.TimeoutException("slow")):
            text, is_error = execute_tool_request(case, request, None, set())
        self.assertTrue(is_error)
        self.assertIn("timed out", text)



class FdaArabicNameTests(unittest.TestCase):
    def test_unknown_arabic_name_is_refused_before_any_http_call(self):
        from unittest import mock
        from backend.agent import openfda_recalls
        with mock.patch.object(openfda_recalls, "fetch_json") as fetch:
            with self.assertRaises(ValueError):
                openfda_recalls.search_fda_recalls("CASE-1", notice={"product": "دواءمجهول", "lots": ["B-204"]})
            fetch.assert_not_called()

    def test_known_arabic_name_searches_openfda_in_english(self):
        from unittest import mock
        from backend.agent import openfda_recalls
        with mock.patch.object(openfda_recalls, "fetch_json", return_value=({}, "live")) as fetch:
            openfda_recalls.search_fda_recalls("CASE-1", notice={"product": "أموكسيسيلين", "lots": ["B-204"]})
        self.assertIn("amoxicillin", str(fetch.call_args))


if __name__ == "__main__":
    unittest.main()
