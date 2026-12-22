"""اختبارات أداة التنبيه الحقيقية (العضو 3)."""
import unittest

from backend.api.alerts import send_alert


class SendAlertTests(unittest.TestCase):
    def test_send_alert_email_returns_alert_id_and_status(self):
        r = send_alert("branch_a@example.com", "تنبيه سحب دواء", "نص التنبيه", "CASE-001", "email")
        self.assertEqual(set(r) - {"error"}, {"alert_id", "status"})
        self.assertRegex(r["alert_id"], r"^ALERT-\d{3}$")
        self.assertIn(r["status"], {"sent", "queued"})

    def test_send_alert_dashboard_returns_queued(self):
        r = send_alert("branch_a@example.com", "تنبيه سحب دواء", "نص التنبيه", "CASE-001", "dashboard")
        self.assertEqual(r["status"], "queued")

    def test_send_alert_bad_channel_raises(self):
        with self.assertRaises(ValueError):
            send_alert("x", "s", "b", "CASE-001", "sms")

    def test_alert_ids_are_unique(self):
        r1 = send_alert("a@example.com", "s", "b", "CASE-001", "dashboard")
        r2 = send_alert("a@example.com", "s", "b", "CASE-001", "dashboard")
        self.assertNotEqual(r1["alert_id"], r2["alert_id"])


if __name__ == "__main__":
    unittest.main()
