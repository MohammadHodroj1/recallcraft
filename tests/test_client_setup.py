"""تشغيل بلا مفتاح Claude: رسالة تقول ماذا يفعل المشغل، وتوقف آمن للقضية بلا أي نداء."""
import os
import tempfile
import unittest
from unittest.mock import patch

from backend.agent.agent import new_case, run_step
from backend.agent.notice_parser import _get_client

NO_KEY = {name: "" for name in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN",
                                 "RECALLCRAFT_OFFLINE", "RECALLCRAFT_RECORD")}


class MissingKeyTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        env = patch.dict(os.environ, {**NO_KEY, "RECALLCRAFT_CASES_DIR": folder.name})
        env.start()
        self.addCleanup(env.stop)
        dotenv = patch("dotenv.load_dotenv")  # لا نقرأ .env المحلي أثناء الاختبار
        dotenv.start()
        self.addCleanup(dotenv.stop)

    def test_client_explains_the_missing_key(self):
        with self.assertRaisesRegex(RuntimeError, r"ANTHROPIC_API_KEY is not set.*\.env\.example"):
            _get_client()

    def test_case_stops_with_the_hint(self):
        case = run_step(new_case("RECALL NOTICE\nProduct: Amoxicillin 500 mg Capsules\nLot: B-204"))
        self.assertEqual(case["state"], "matching")
        self.assertIn("ANTHROPIC_API_KEY is not set", case["error"])


if __name__ == "__main__":
    unittest.main()
