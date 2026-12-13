import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from backend.agent.agent import call_tool
from backend.data.tools import get_events


class DataWorkflowTests(unittest.TestCase):
    def test_match_confirmation_impact_and_audit(self):
        notice = {"product": "Amoxicillin", "strength": "500 mg",
                  "form": "Capsules", "lots": ["B-204"]}
        with tempfile.TemporaryDirectory() as directory:
            with patch("backend.data.tools.AUDIT_DB", Path(directory) / "audit.sqlite3"):
                rows = call_tool("find_matches", case_id="demo", notice=notice)
                confirmed = [row["row_ref"] for row in rows if row["decision"] == "matched"]
                call_tool("log_event", case_id="demo", actor="user", action="confirmed",
                          details=", ".join(confirmed))
                impact = call_tool("compute_impact", case_id="demo", notice=notice,
                                   confirmed_rows=confirmed)
                snapshot = call_tool("inventory_snapshot_hash", case_id="demo")
                self.assertEqual(next(row["available"] for row in impact if row["site"] == "Branch A"), 15)
                self.assertEqual(len(snapshot["hash"]), 64)
                self.assertEqual(get_events("demo")[0]["action"], "confirmed")


if __name__ == "__main__":
    unittest.main()
