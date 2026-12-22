"""اختبار مختبر الهجمات: كل الهجمات التي تعمل بلا إنترنت يجب أن تُصدّ."""
import json
import os
import unittest
from unittest import mock

from backend.agent.attack_lab import run_attack_lab as lab
from backend.api import alerts


class AttackLabTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.results = lab.run_offline_attacks()

    def test_all_offline_attacks_are_defended(self):
        for result in self.results:
            with self.subTest(attack=result["attack"]):
                self.assertTrue(result["defended"], result["observed_result"])

    def test_every_offline_attack_ran_and_has_the_documented_shape(self):
        expected = {s["attack"] for s in lab.ATTACK_SPECS if s["mode"] == "offline"}
        self.assertEqual({r["attack"] for r in self.results}, expected)
        self.assertGreaterEqual(len(expected), 8)
        keys = {"attack", "mode", "input", "expected_defense", "observed_result", "defended",
                "evidence", "explanation_ar", "note", "status"}
        for result in self.results:
            self.assertEqual(set(result), keys)
            self.assertTrue(result["evidence"])
            json.dumps(result, ensure_ascii=False)

    def test_lab_never_sends_real_email_even_with_smtp_in_env(self):
        with (mock.patch.multiple(alerts, SMTP_USER="u@example.test", SMTP_PASS="x"),
              mock.patch.dict(os.environ, {"RECALLCRAFT_DEMO_INBOX": "team@example.test"}),
              mock.patch.object(alerts.smtplib, "SMTP_SSL") as smtp):
            results = lab.run_offline_attacks()
        smtp.assert_not_called()
        self.assertNotIn("team+", json.dumps(results))

    def test_report_and_doc_are_built_without_live(self):
        report = lab.build_report(self.results)
        self.assertTrue(report["all_defended"])
        doc = lab.build_doc(report)
        self.assertIn("results.json", doc)
        for result in self.results:
            self.assertIn(result["attack"], doc)


if __name__ == "__main__":
    unittest.main()
