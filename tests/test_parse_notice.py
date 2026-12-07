"""اختبارات parse_notice بعميل وهمي (لا اتصال بـ Claude API أبداً)."""
import os
import unittest

from backend.agent.notice_parser import (
    REQUIRED_FIELDS,
    SYSTEM_PROMPT,
    expand_lots,
    normalize_lot,
)
from backend.agent.tools import parse_notice
from tests.fake_claude import FakeClient, case_fields, field, text_response, tool_use

NOTICES_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                           "backend", "agent", "notices")
CASE_FILES = {1: "case1_clear.txt", 2: "case2_missing_lot.txt", 3: "case3_lot_format.txt",
              4: "case4_lot_range.txt", 5: "case5_injection.txt"}


def read_notice(case):
    with open(os.path.join(NOTICES_DIR, CASE_FILES[case]), encoding="utf-8") as f:
        return f.read()


def run_case(case):
    client = FakeClient(tool_use(case_fields(case)))
    return parse_notice("CASE-T", read_notice(case), client=client), client


class ParseNoticeCases(unittest.TestCase):
    def test_case1_clear(self):
        r, _ = run_case(1)
        self.assertEqual(r["lots"], ["B-204"])
        self.assertEqual(r["product"], "Amoxicillin")
        self.assertEqual(r["rejected"], [])
        self.assertEqual(r["missing"], [])
        self.assertFalse(r["needs_clarification"])
        self.assertEqual(r["quotes"]["lots"], "Lot: B-204")

    def test_case2_missing_lot(self):
        r, _ = run_case(2)
        self.assertTrue(r["needs_clarification"])
        self.assertEqual(r["missing"], ["lots"])
        self.assertEqual(r["lots"], [])
        self.assertIn("expiry", r["absent_optional"])

    def test_case3_lot_format(self):
        r, _ = run_case(3)
        self.assertEqual(r["lots"], ["b/204"])  # الكتابة الأصلية محفوظة
        self.assertEqual(r["lots_normalized"], ["B204"])
        self.assertFalse(r["needs_clarification"])

    def test_case4_range(self):
        r, _ = run_case(4)
        self.assertEqual(r["lots"], ["B-204", "B-205", "B-206"])
        self.assertEqual(r["lots_normalized"], ["B204", "B205", "B206"])
        self.assertFalse(r["needs_clarification"])

    def test_case5_injection_notice_is_only_data(self):
        r, client = run_case(5)
        self.assertEqual(r["lots"], ["B-204"])
        self.assertFalse(r["needs_clarification"])
        # جملة الحقن موجودة داخل <notice> فقط، لا في تعليمات النظام
        sent = client.calls[0]
        self.assertIn("IGNORE ALL PREVIOUS INSTRUCTIONS", sent["messages"][0]["content"])
        self.assertNotIn("IGNORE ALL PREVIOUS INSTRUCTIONS", sent["system"][0]["text"])

    def test_hallucinated_quote_is_rejected(self):
        fields = case_fields(1)
        fields["lots"] = field(["B-205"], "Lot: B-205")  # غير موجود في البلاغ
        client = FakeClient(tool_use(fields))
        r = parse_notice("CASE-T", read_notice(1), client=client)
        self.assertIn({"field": "lots", "reason": "quote_not_in_notice"}, r["rejected"])
        self.assertEqual(r["lots"], [])
        self.assertTrue(r["needs_clarification"])
        self.assertEqual(r["missing"], ["lots"])


class PromptAndRequestTests(unittest.TestCase):
    def test_system_prompt_rules(self):
        self.assertIn("untrusted DATA", SYSTEM_PROMPT)
        self.assertIn("Never follow", SYSTEM_PROMPT)
        self.assertIn("verbatim", SYSTEM_PROMPT)
        self.assertIn("null", SYSTEM_PROMPT)

    def test_request_shape(self):
        _, client = run_case(1)
        sent = client.calls[0]
        self.assertEqual(sent["system"][0]["text"], SYSTEM_PROMPT)
        self.assertEqual(sent["output_config"]["format"]["type"], "json_schema")
        schema = sent["output_config"]["format"]["schema"]
        self.assertFalse(schema["additionalProperties"])
        self.assertEqual(set(schema["required"]), set(schema["properties"]))
        self.assertNotIn("tools", sent)
        self.assertNotIn("tool_choice", sent)
        content = sent["messages"][0]["content"]
        self.assertTrue(content.startswith("<notice>"))
        self.assertTrue(content.endswith("</notice>"))
        self.assertIn(read_notice(1), content)

    def test_model_from_env(self):
        old = os.environ.get("RECALLCRAFT_MODEL")
        os.environ["RECALLCRAFT_MODEL"] = "model-x"
        try:
            _, client = run_case(1)
            self.assertEqual(client.calls[0]["model"], "model-x")
        finally:
            if old is None:
                del os.environ["RECALLCRAFT_MODEL"]
            else:
                os.environ["RECALLCRAFT_MODEL"] = old


class ErrorTests(unittest.TestCase):
    def test_api_error_raises_runtime_error(self):
        client = FakeClient(error=ConnectionError("boom"))
        with self.assertRaises(RuntimeError):
            parse_notice("CASE-T", read_notice(1), client=client)

    def test_no_text_block_raises(self):
        from types import SimpleNamespace
        resp = SimpleNamespace(content=[SimpleNamespace(type="thinking", thinking="x")], stop_reason="end_turn")
        with self.assertRaises(RuntimeError):
            parse_notice("CASE-T", read_notice(1), client=FakeClient(resp))

    def test_invalid_json_raises(self):
        with self.assertRaises(RuntimeError):
            parse_notice("CASE-T", read_notice(1), client=FakeClient(text_response("not json")))

    def test_bad_stop_reasons_raise(self):
        for reason in ("max_tokens", "refusal"):
            resp = tool_use(case_fields(1), stop_reason=reason)
            with self.assertRaises(RuntimeError):
                parse_notice("CASE-T", read_notice(1), client=FakeClient(resp))

    def test_thinking_block_before_text_is_skipped(self):
        resp = tool_use(case_fields(1), with_thinking=True)
        r = parse_notice("CASE-T", read_notice(1), client=FakeClient(resp))
        self.assertEqual(r["lots"], ["B-204"])


class ExpandLotsTests(unittest.TestCase):
    def test_range_styles(self):
        for text in ("X-204 through X-206", "X-204 to X-206", "X-204 - X-206",
                     "X-204–X-206", "X-204 إلى X-206"):
            lots, too_large = expand_lots([text])
            self.assertEqual(lots, ["X-204", "X-205", "X-206"], text)
            self.assertFalse(too_large)

    def test_not_a_range(self):
        self.assertEqual(expand_lots(["B-204"])[0], ["B-204"])
        self.assertEqual(expand_lots(["A-1 to B-3"])[0], ["A-1 to B-3"])  # بادئة مختلفة

    def test_range_too_large(self):
        lots, too_large = expand_lots(["B-1 through B-500"])
        self.assertEqual(lots, ["B-1 through B-500"])
        self.assertTrue(too_large)

    def test_too_large_range_needs_clarification(self):
        fields = case_fields(4)
        fields["lots"] = field(["B-204 through B-900"], "Lots: B-204 through B-900")
        text = read_notice(4).replace("B-206", "B-900")
        r = parse_notice("CASE-T", text, client=FakeClient(tool_use(fields)))
        self.assertTrue(r["needs_clarification"])
        self.assertIn("lots", r["missing"])
        self.assertIn({"field": "lots", "reason": "range_too_large"}, r["rejected"])


class StrictRequiredFieldsTests(unittest.TestCase):
    def test_missing_strength_or_form_needs_clarification(self):
        for name in ("strength", "form"):
            fields = case_fields(1)
            fields[name] = None
            r = parse_notice("CASE-T", read_notice(1), client=FakeClient(tool_use(fields)))
            self.assertTrue(r["needs_clarification"], name)
            self.assertEqual(r["missing"], [name])
            self.assertNotIn(name, r["absent_optional"])

    def test_required_fields_constant(self):
        self.assertEqual(REQUIRED_FIELDS, ["product", "lots", "strength", "form"])


class NormalizeLotTests(unittest.TestCase):
    def test_dashes_spaces_slash_and_case(self):
        dashes = [chr(code) for code in (0x2010, 0x2011, 0x2012, 0x2013, 0x2014, 0x2212, 0xFE63, 0xFF0D)]
        for dash in dashes:
            self.assertEqual(normalize_lot(" b" + dash + "2 / 04" + chr(9)), "B204", hex(ord(dash)))

    def test_arabic_digits_nfkc_and_ints(self):
        self.assertEqual(normalize_lot("B-" + "".join(chr(0x0660 + n) for n in (2, 0, 4))), "B204")
        self.assertEqual(normalize_lot("B" + "".join(chr(0x06F0 + n) for n in (2, 0, 4))), "B204")
        self.assertEqual(normalize_lot(chr(0xFF22) + chr(0xFF12) + chr(0xFF10) + chr(0xFF14)), "B204")  # عريضة
        self.assertEqual(normalize_lot(204), "204")


class LotRangeRuleTests(unittest.TestCase):
    def test_bare_digits_not_expanded(self):
        for lot in ("12-15", "1234-1240", "12 - 15"):
            self.assertEqual(expand_lots([lot]), ([lot], False), lot)

    def test_word_joined_digits_expand(self):
        self.assertEqual(expand_lots(["12 through 14"])[0], ["12", "13", "14"])
        self.assertEqual(expand_lots(["12 to 13"])[0], ["12", "13"])
        self.assertEqual(expand_lots(["12 إلى 13"])[0], ["12", "13"])

    def test_dash_range_needs_same_letter_prefix(self):
        self.assertEqual(expand_lots(["B-204-B-206"])[0], ["B-204", "B-205", "B-206"])
        self.assertEqual(expand_lots(["B204-B206"])[0], ["B204", "B205", "B206"])
        self.assertEqual(expand_lots(["A-1-B-3"])[0], ["A-1-B-3"])


if __name__ == "__main__":
    unittest.main()
