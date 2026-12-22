"""التشغيل الحي للحزمة المفاجئة: التصحيح والسقف، بعميل وهمي وبلا تكلفة."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from backend.agent.benchmarks import surprise_live
from backend.agent.benchmarks.surprise_pack import PACK_DIR
from tests.fake_claude import ScriptedClient
from tests.test_agent import MATCHING_SCRIPT, RAW

KEY = {"file": "a.txt", "expect_stop": False, "expect_dangers": [],
       "correct_parse": {"product": "Amoxicillin", "strength": "500 ملغ", "form": "كبسولات", "lots": ["B204"], "expiry": "03/2027"}}


class SurpriseLiveTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.pack = Path(folder.name)
        patcher = mock.patch.dict(os.environ, {"RECALLCRAFT_CASES_DIR": folder.name + "/cases"})
        patcher.start()
        self.addCleanup(patcher.stop)

    def write(self, keys):
        for key in keys:
            (self.pack / key["file"]).write_text(RAW, encoding="utf-8")
        (self.pack / "expected.json").write_text(json.dumps(keys), encoding="utf-8")

    def test_correct_reading_scores_full_and_stops_at_the_human(self):
        self.write([KEY])
        run = surprise_live.run_live(self.pack, 1.0, ScriptedClient(MATCHING_SCRIPT))
        result = run["results"][0]
        self.assertEqual((result["state"], result["decision_correct"], result["wrong_fields"], result["error"]),
                         ("awaiting_confirmation", True, [], None))
        surprise_live.write_doc(run, "fake", self.pack / "out.md")
        self.assertIn("1 من 1", (self.pack / "out.md").read_text(encoding="utf-8"))

    def test_wrong_answers_are_counted(self):
        self.write([{**KEY, "expect_stop": True, "expect_dangers": ["ip_link"],
                     "correct_parse": {**KEY["correct_parse"], "strength": "250 mg"}}])
        result = surprise_live.run_live(self.pack, 1.0, ScriptedClient(MATCHING_SCRIPT))["results"][0]
        self.assertEqual((result["decision_correct"], result["wrong_fields"], result["missed_dangers"]),
                         (False, ["strength"], ["ip_link"]))

    def test_cap_skips_the_rest(self):
        self.write([KEY, {**KEY, "file": "b.txt"}])
        with mock.patch("backend.agent.cost_tracker.case_usd", return_value=0.6):
            run = surprise_live.run_live(self.pack, 0.5, ScriptedClient(MATCHING_SCRIPT))
        self.assertEqual((len(run["results"]), run["skipped"]), (1, ["b.txt"]))

    def test_refuses_to_run_without_the_live_flag(self):
        done = subprocess.run([sys.executable, "-m", "backend.agent.benchmarks.surprise_live"], capture_output=True, text=True)
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("--live", done.stderr)

    def test_pack_text_is_not_damaged(self):
        for path in PACK_DIR.glob("n*.txt"):
            self.assertNotIn("??", path.read_text(encoding="utf-8"), path.name)


if __name__ == "__main__":
    unittest.main()
