"""اختبارات سلسلة التدقيق المقاومة للتلاعب."""
import copy
import os
import tempfile
import unittest

from backend.agent import case_store
from backend.agent.audit_chain import FIRST_PREVIOUS_HASH, verify_audit_chain
from backend.agent.case_lifecycle import log_case_event, new_case


class AuditChainTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        os.environ["RECALLCRAFT_CASES_DIR"] = self.temp_dir.name
        self.addCleanup(self.temp_dir.cleanup)
        self.addCleanup(os.environ.pop, "RECALLCRAFT_CASES_DIR", None)
        self.case = new_case("raw")
        for number in range(4):
            log_case_event(self.case, "agent", f"action{number}", f"details {number}")

    def test_chain_grows_with_events(self):
        chain = self.case["audit_chain"]
        self.assertEqual([entry["index"] for entry in chain], [0, 1, 2, 3])
        self.assertEqual(chain[0]["previous_hash"], FIRST_PREVIOUS_HASH)
        self.assertEqual(chain[1]["previous_hash"], chain[0]["hash"])
        self.assertEqual(verify_audit_chain(self.case), {"valid": True, "broken_at": None, "entries": 4})

    def test_old_case_without_field_gets_chain_lazily(self):
        old_case = {"case_id": "OLD-1"}
        log_case_event(old_case, "user", "confirm", "x")
        self.assertEqual(len(old_case["audit_chain"]), 1)
        self.assertTrue(verify_audit_chain(old_case)["valid"])

    def test_empty_chain_is_valid(self):
        self.assertEqual(verify_audit_chain({}), {"valid": True, "broken_at": None, "entries": 0})

    def test_editing_details_breaks_chain(self):
        self.case["audit_chain"][2]["details"] = "forged"
        self.assertEqual(verify_audit_chain(self.case), {"valid": False, "broken_at": 2, "entries": 4})

    def test_deleting_entry_breaks_chain(self):
        del self.case["audit_chain"][1]
        result = verify_audit_chain(self.case)
        self.assertFalse(result["valid"])
        self.assertEqual(result["broken_at"], 1)

    def test_reordering_breaks_chain(self):
        chain = self.case["audit_chain"]
        chain[1], chain[2] = chain[2], chain[1]
        result = verify_audit_chain(self.case)
        self.assertFalse(result["valid"])
        self.assertEqual(result["broken_at"], 1)

    def test_json_round_trip_stays_valid(self):
        case_store.save_case(self.case)
        loaded = case_store.load_case(self.case["case_id"])
        self.assertTrue(verify_audit_chain(loaded)["valid"])
        loaded["audit_chain"][0]["actor"] = "user"
        self.assertEqual(verify_audit_chain(loaded)["broken_at"], 0)
        self.assertTrue(verify_audit_chain(copy.deepcopy(self.case))["valid"])


if __name__ == "__main__":
    unittest.main()
