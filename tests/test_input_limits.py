import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.api import live_app


class NoticeLimitTests(unittest.TestCase):
    def test_oversized_notice_is_rejected_before_any_case_starts(self):
        client = TestClient(live_app.app)
        with patch.object(live_app, "new_case") as new_case, patch.object(live_app, "_start") as start:
            response = client.post("/api/cases", json={"raw_text": "x" * (live_app.MAX_NOTICE_CHARS + 1)})
        self.assertEqual(response.status_code, 422)
        self.assertIn(str(live_app.MAX_NOTICE_CHARS), response.json()["detail"])
        new_case.assert_not_called()
        start.assert_not_called()

    def test_blank_notice_is_rejected(self):
        client = TestClient(live_app.app)
        with patch.object(live_app, "_start") as start:
            response = client.post("/api/cases", json={"raw_text": "   \n  "})
        self.assertEqual(response.status_code, 422)
        self.assertIn("نص البلاغ فارغ", response.json()["detail"])
        start.assert_not_called()


if __name__ == "__main__":
    unittest.main()
