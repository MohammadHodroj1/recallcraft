import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from backend.data.tools import get_events, inventory_snapshot_hash, log_event


class AuditSnapshotTests(unittest.TestCase):
    def test_audit_persists_and_rejects_updates_and_deletes(self):
        with tempfile.TemporaryDirectory() as directory:
            database = Path(directory) / "audit.sqlite3"
            with patch("backend.data.tools.AUDIT_DB", database):
                first = log_event("A", "user", "confirmed", "تفاصيل")
                log_event("B", "agent", "matched", "other case")
                second = log_event("A", "agent", "planned", "done")
                events = get_events("A")
                self.assertEqual([event["event_id"] for event in events],
                                 [first["event_id"], second["event_id"]])
                self.assertEqual(events[0]["details"], "تفاصيل")
                with closing(sqlite3.connect(database)) as connection:
                    with self.assertRaises(sqlite3.IntegrityError):
                        connection.execute("UPDATE audit SET details = 'changed'")
                    with self.assertRaises(sqlite3.IntegrityError):
                        connection.execute("DELETE FROM audit")
                self.assertEqual(len(get_events("A")), 2)

    def test_snapshot_tracks_files_and_contents(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            with patch("backend.data.tools.INVENTORY_DIR", folder):
                with self.assertRaises(FileNotFoundError):
                    inventory_snapshot_hash("A")
                first_file = folder / "a.csv"
                first_file.write_text("lot,qty\nA,1\n", encoding="utf-8")
                first_hash = inventory_snapshot_hash("A")
                self.assertEqual(first_hash, inventory_snapshot_hash("B"))
                first_file.write_text("lot,qty\nA,2\n", encoding="utf-8")
                changed_hash = inventory_snapshot_hash("A")
                self.assertNotEqual(first_hash, changed_hash)
                (folder / "b.csv").write_text("lot,qty\nB,3\n", encoding="utf-8")
                self.assertNotEqual(changed_hash, inventory_snapshot_hash("A"))


if __name__ == "__main__":
    unittest.main()
