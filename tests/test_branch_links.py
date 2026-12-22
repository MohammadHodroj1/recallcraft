"""روابط الفروع الموقّعة: فرع واحد، نسخة خطة واحدة، مدة محدودة، ولا تُحفظ في القضية."""
import os
import unittest
from unittest import mock
from urllib.parse import parse_qs, urlparse

from backend.agent import alert_sender, branch_links


class TokenTests(unittest.TestCase):
    def test_token_fits_only_its_site_revision_and_time(self):
        token = branch_links.make_token("CASE-1", "Branch A", 2, now=1000)
        self.assertIsNone(branch_links.token_problem(token, "CASE-1", "Branch A", 2, now=1000))
        self.assertEqual(branch_links.token_problem(token, "CASE-1", "Branch B", 2, now=1000), "invalid")
        self.assertEqual(branch_links.token_problem(token, "CASE-1", "Branch A", 3, now=1000), "invalid")
        self.assertEqual(branch_links.token_problem(token, "CASE-2", "Branch A", 2, now=1000), "invalid")

    def test_expiry_boundary(self):
        token = branch_links.make_token("CASE-1", "Branch A", 1, now=0)
        last_second = branch_links.LINK_TTL_SECONDS
        self.assertIsNone(branch_links.token_problem(token, "CASE-1", "Branch A", 1, now=last_second))
        self.assertEqual(branch_links.token_problem(token, "CASE-1", "Branch A", 1, now=last_second + 1), "expired")

    def test_missing_malformed_and_edited_tokens(self):
        self.assertEqual(branch_links.token_problem(None, "C", "S", 1), "missing")
        self.assertEqual(branch_links.token_problem("abc", "C", "S", 1), "malformed")
        expires, _, sig = branch_links.make_token("C", "S", 1).partition(".")
        later = str(int(expires) + 999)  # تمديد الصلاحية يدوياً يكسر التوقيع
        self.assertEqual(branch_links.token_problem(f"{later}.{sig}", "C", "S", 1), "invalid")


class OddTokenTests(unittest.TestCase):
    """وجدها فحص QA وCodex: رموز غريبة كانت ترجع 500 أو تمر بصفر بادئ."""

    def test_odd_tokens_are_malformed_not_errors(self):
        good = branch_links.make_token("C", "S", 1)
        for odd in ("\u00b2.abc", "9" * 5000 + "." + "a" * 32, "0" + good, good.upper(), good + " ", "١٢٣." + "a" * 32):
            self.assertEqual(branch_links.token_problem(odd, "C", "S", 1), "malformed", odd[:20])
        self.assertIsNone(branch_links.token_problem(good, "C", "S", 1))


class AlertLinkTests(unittest.TestCase):
    def test_email_gets_signed_link_only_when_site_url_is_known(self):
        case = {"case_id": "CASE-9", "plan_revision": 4}
        args = {"site": "Branch A", "body": "نص", "channel": "email"}
        with mock.patch.dict(os.environ, {"RECALLCRAFT_PUBLIC_URL": "", "RENDER_EXTERNAL_URL": ""}):
            self.assertEqual(alert_sender.add_branch_link(case, args), "نص")
        with mock.patch.dict(os.environ, {"RECALLCRAFT_PUBLIC_URL": "https://x.test/"}):
            body = alert_sender.add_branch_link(case, args)
            self.assertEqual(alert_sender.add_branch_link(case, {**args, "channel": "dashboard"}), "نص")
        url = body.split()[-1]
        self.assertTrue(url.startswith("https://x.test/branch.html?"))
        token = parse_qs(urlparse(url).query)["token"][0]
        self.assertIsNone(branch_links.token_problem(token, "CASE-9", "Branch A", 4))


if __name__ == "__main__":
    unittest.main()
