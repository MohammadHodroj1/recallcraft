import os
import unittest
from unittest.mock import patch

from backend.agent.case_export import build_cost_section
from backend.agent.notice_parser import DEFAULT_MODEL, get_model


class ModelChoiceTests(unittest.TestCase):
    def test_blank_or_missing_variable_uses_default_model(self):
        for value in ("", "   "):
            with patch.dict(os.environ, {"RECALLCRAFT_MODEL": value}):
                self.assertEqual(get_model(), DEFAULT_MODEL, repr(value))
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(get_model(), DEFAULT_MODEL)

    def test_set_variable_overrides_default(self):
        with patch.dict(os.environ, {"RECALLCRAFT_MODEL": " other-model "}):
            self.assertEqual(get_model(), "other-model")

    def test_blank_variable_still_shows_cost_in_report(self):
        case = {"usage": {"calls": 1, "input_tokens": 1000, "output_tokens": 100}}
        with patch.dict(os.environ, {"RECALLCRAFT_MODEL": ""}):
            text = str(build_cost_section(case))
        self.assertNotIn("not available", text)
        self.assertIn(DEFAULT_MODEL, text)


if __name__ == "__main__":
    unittest.main()
