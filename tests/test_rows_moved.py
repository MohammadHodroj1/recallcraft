"""ثغرة row_ref: المسؤول يؤكد "branch_A.csv:2"، ثم يُدرج صف في أول الملف فيصبح السطر 2 دواءً آخر.

بصمة معنى الصفوف تُحفظ لحظة عرضها (find_matches)، وتُفحص عند الموافقتين وقبل التخطيط.
تغير المعنى يعيد القضية للمطابقة؛ تغير الكمية وحده لا يعيدها (يكفيه إعادة التخطيط).
لا اتصال بـ Claude API.
"""
import shutil
import tempfile
from pathlib import Path
from unittest.mock import patch

from backend.agent.agent import approve_plan, confirm_lines, new_case, run_step
from backend.agent.case_lifecycle import apply_transition, fingerprint_rows
from backend.agent.state_rules import TRANSITIONS
from backend.data import tools as data_tools
from backend.data.tools import find_matches, get_events, inventory_snapshot_hash
from tests.fake_claude import ScriptedClient
from tests.test_agent import MATCHING_SCRIPT, RAW, AgentTestCase

INSERTED_ROW = "Branch A,Paracetamol,500 mg,Tablets,P900,200,2028-01-31,20,0\n"


class RowsMovedTests(AgentTestCase):
    def setUp(self):
        super().setUp()
        inventory = tempfile.TemporaryDirectory()
        self.addCleanup(inventory.cleanup)
        self.inventory = Path(inventory.name)
        for path in data_tools.INVENTORY_DIR.glob("*.csv"):
            shutil.copy(path, self.inventory / path.name)
        patcher = patch("backend.data.tools.INVENTORY_DIR", self.inventory)
        patcher.start()
        self.addCleanup(patcher.stop)

    def matched_case(self):
        case = new_case(RAW)
        run_step(case, ScriptedClient(list(MATCHING_SCRIPT)))
        self.assertEqual(case["state"], "awaiting_confirmation")
        return case

    def insert_row_at_top(self, file_name):
        path = self.inventory / file_name
        header, *rows = path.read_text(encoding="utf-8-sig").splitlines(keepends=True)
        columns = header.strip().split(",")
        row = dict(zip(["site", "product", "strength", "form", "lot", "qty", "expiry",
                        "daily_demand", "dispensed_before_stop"], INSERTED_ROW.strip().split(",")))
        line = ",".join(row.get(column, "") for column in columns) + "\n"
        path.write_text(header + line + "".join(rows), encoding="utf-8")

    def matched_refs(self, case):
        return [line["row_ref"] for line in case["lines"] if line["decision"] == "matched"]

    def assert_back_to_matching(self, case):
        self.assertEqual(case["state"], "matching")
        self.assertEqual((case["lines"], case["confirmed_rows"], case["plan"]), ([], [], []))
        self.assertIsNone(case["rows_fingerprint"])
        self.assertNotIn("confirmed_identity", case)
        details = [event["details"] for event in get_events(case["case_id"])
                   if event["action"] == "transition"]
        self.assertIn("-> matching: inventory changed after rows were shown", details[-1])

    def test_fingerprint_is_saved_when_rows_are_shown(self):
        case = self.matched_case()
        self.assertEqual(case["rows_fingerprint"],
                         fingerprint_rows(find_matches(case["case_id"], case["notice"])))

    def test_unchanged_inventory_confirms_normally(self):
        case = self.matched_case()
        confirm_lines(case, self.matched_refs(case))
        self.assertEqual(case["state"], "planning")

    def test_shifted_rows_block_first_approval(self):
        case = self.matched_case()
        refs = self.matched_refs(case)
        self.insert_row_at_top(refs[0].split(":")[0])
        confirm_lines(case, refs)
        self.assert_back_to_matching(case)

    def test_shifted_rows_stop_planning_before_claude_runs(self):
        case = self.matched_case()
        refs = self.matched_refs(case)
        confirm_lines(case, refs)
        self.insert_row_at_top(refs[0].split(":")[0])
        run_step(case, ScriptedClient([]))  # عميل فارغ: أي نداء لـ Claude يفشل
        self.assertIsNone(case["error"])
        self.assert_back_to_matching(case)

    def test_shifted_rows_block_second_approval(self):
        case = self.matched_case()
        confirm_lines(case, self.matched_refs(case))
        case["plan"] = [{"line_id": "L1"}]
        case["validated_hash"] = inventory_snapshot_hash("x")["hash"]
        apply_transition(case, "awaiting_plan_approval", "agent", "test")
        self.insert_row_at_top("branch_A.csv")
        approve_plan(case)
        self.assert_back_to_matching(case)
        self.assertIsNone(case["approved_hash"])

    def test_hash_failure_stops_instead_of_confirming(self):
        case = self.matched_case()
        with patch("backend.agent.case_lifecycle.read_rows_fingerprint", side_effect=RuntimeError("db down")):
            confirm_lines(case, self.matched_refs(case))
        self.assertIn("db down", case["error"])
        self.assertEqual(case["state"], "awaiting_confirmation")

    def test_quantity_change_keeps_the_confirmed_rows(self):
        case = self.matched_case()
        refs = self.matched_refs(case)
        confirm_lines(case, refs)
        path = self.inventory / refs[0].split(":")[0]
        lines = path.read_text(encoding="utf-8-sig").splitlines(keepends=True)
        index = int(refs[0].split(":")[1]) - 1
        cells = lines[index].rstrip("\n").split(",")
        cells[5] = str(int(cells[5]) + 7)  # qty فقط
        lines[index] = ",".join(cells) + "\n"
        path.write_text("".join(lines), encoding="utf-8")
        run_step(case, ScriptedClient([]))  # يصل للتخطيط فيطلب Claude: العميل الفارغ يوقفه بخطأ
        self.assertEqual(case["state"], "planning")
        self.assertEqual(case["confirmed_rows"], refs)

    def test_claude_cannot_choose_the_return_itself(self):
        for state in ("awaiting_confirmation", "planning", "awaiting_plan_approval"):
            self.assertNotIn("matching", TRANSITIONS[state])
