"""اختبارات تسجيل وإعادة ردود Claude (بلا اتصال)."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from backend.agent import notice_parser
from backend.agent.agent import new_case, run_until_wait
from backend.agent.claude_replay import RecordingClient, ReplayClient
from tests.fake_claude import ScriptedClient, tool_use_response
from tests.test_agent import MATCHING_SCRIPT, RAW


class ReplayTestCase(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.folder = Path(self.temp_dir.name) / "claude"
        os.environ["RECALLCRAFT_CASES_DIR"] = self.temp_dir.name
        self.addCleanup(self.temp_dir.cleanup)
        self.addCleanup(os.environ.pop, "RECALLCRAFT_CASES_DIR", None)


class RoundTripTests(ReplayTestCase):
    def test_record_then_replay_gives_same_tool_use(self):
        real = ScriptedClient([tool_use_response("find_matches", {"a": 1}, call_id="toolu_9")])
        recorder = RecordingClient(real, self.folder)
        recorder.messages.create(model="m", messages=[])
        self.assertTrue((self.folder / "001.json").exists())
        block = ReplayClient(self.folder).messages.create(model="ignored").content[0]
        self.assertEqual((block.type, block.name, block.input, block.id),
                         ("tool_use", "find_matches", {"a": 1}, "toolu_9"))

    def test_saved_file_has_response_only_no_request_data(self):
        real = ScriptedClient([tool_use_response("find_matches")])
        RecordingClient(real, self.folder).messages.create(api_key="SECRET-KEY", messages=[])
        self.assertNotIn("SECRET-KEY", (self.folder / "001.json").read_text(encoding="utf-8"))

    def test_runs_out_raises_runtime_error(self):
        RecordingClient(ScriptedClient([tool_use_response("x")]), self.folder).messages.create()
        replay = ReplayClient(self.folder)
        replay.messages.create()
        with self.assertRaisesRegex(RuntimeError, "no more recorded Claude responses"):
            replay.messages.create()


class OfflineRunTests(ReplayTestCase):
    def test_full_matching_step_runs_from_recording(self):
        recorder = RecordingClient(ScriptedClient(MATCHING_SCRIPT), self.folder)
        run_until_wait(new_case(RAW), recorder)
        case = new_case(RAW)
        run_until_wait(case, ReplayClient(self.folder))
        self.assertEqual(case["state"], "awaiting_confirmation")
        self.assertIsNone(case["error"])

    def test_empty_recording_stops_safely(self):
        case = new_case(RAW)
        run_until_wait(case, ReplayClient(self.folder))
        self.assertIn("no more recorded Claude responses", case["error"])


class ClientFactoryTests(ReplayTestCase):
    def test_offline_flag_returns_replay_client_and_marks_case(self):
        env = {"RECALLCRAFT_OFFLINE": "1", "RECALLCRAFT_REPLAY_DIR": str(self.folder)}
        with patch.dict(os.environ, env):
            self.assertIsInstance(notice_parser._get_client(), ReplayClient)
            self.assertEqual(new_case(RAW)["demo_mode"], "recorded")

    def test_default_case_is_live(self):
        with patch.dict(os.environ, {"RECALLCRAFT_OFFLINE": "0"}):
            self.assertEqual(new_case(RAW)["demo_mode"], "live")


if __name__ == "__main__":
    unittest.main()
