"""اختبارات فحص الخطة (قواعد صافية، تاريخ ثابت، بلا Claude)."""
import unittest
from datetime import date

from backend.agent.inventory_source import get_inventory_rows
from backend.agent.plan_builder import build_plan
from backend.agent.plan_validator import find_lot_rows, validate_plan_lines
from backend.agent.tools import validate_plan

TODAY = date(2026, 12, 5)
NOTICE = {"product": "Amoxicillin", "strength": "500 mg", "form": "Capsules",
          "lots_normalized": ["B204"]}
BASE_LINE = {"line_id": "L1", "from": "Warehouse", "to": "Branch A", "lot": "B311", "qty": 40,
             "expiry": "2027-09", "reason": "test"}


def make_row(site, lot, qty, expiry="2027-09", demand=0):
    return {"site": site, "product": "Amoxicillin", "strength": "500 mg", "form": "Capsules",
            "lot": lot, "qty": qty, "expiry": expiry, "daily_demand": demand}


def make_line(line_id="L1", **changes):
    return {**BASE_LINE, "line_id": line_id, **changes}


def check(plan, rows=None, constraints=None):
    return validate_plan_lines(plan, rows or get_inventory_rows(), NOTICE, constraints or [], TODAY)


def reason_of(plan, rows=None, constraints=None, index=0):
    return check(plan, rows, constraints)[index]["invalid_reason"]


class ValidPlanTests(unittest.TestCase):
    def test_reference_plan_all_valid(self):
        plan = build_plan(get_inventory_rows(), NOTICE, [], TODAY)["lines"]
        results = check(plan)
        self.assertEqual([r["line_id"] for r in results], ["L1", "L2"])
        self.assertTrue(all(r["valid"] and r["invalid_reason"] is None for r in results))

    def test_constrained_plans_from_builder_are_valid(self):
        for constraints in ([{"type": "exclude_source", "value": "Warehouse"}],
                            [{"type": "max_qty", "value": 20}]):
            plan = build_plan(get_inventory_rows(), NOTICE, constraints, TODAY)["lines"]
            self.assertTrue(all(r["valid"] for r in check(plan, constraints=constraints)))

    def test_validate_plan_tool_needs_notice(self):
        with self.assertRaises(ValueError):
            validate_plan([BASE_LINE])
        self.assertTrue(validate_plan([BASE_LINE], notice=NOTICE, today=TODAY)[0]["valid"])


class LineRuleTests(unittest.TestCase):
    def test_syrup_source_rejected(self):
        line = make_line(**{"from": "Branch C", "lot": "B204", "qty": 10})
        self.assertIn("غير موجودة", reason_of([line]))  # صف المحلول لا يُحسب مصدراً

    def test_recalled_lot_rejected(self):
        self.assertIn("مسحوبة", reason_of([make_line(lot="B-204", qty=10)]))

    def test_quantity_must_be_pack_multiple(self):
        for quantity in (35, 0, -10, "40", 10.0, None):
            self.assertIn("مضاعفات", reason_of([make_line(qty=quantity)]))

    def test_quantity_more_than_held(self):
        self.assertIn("يحمل 120", reason_of([make_line(qty=130)]))

    def test_same_source_and_destination(self):
        self.assertIn("متطابقان", reason_of([make_line(to="Warehouse")]))

    def test_unknown_site_and_lot(self):
        self.assertIn("غير معروف", reason_of([make_line(**{"from": "Branch Z"})]))
        self.assertIn("غير معروف", reason_of([make_line(to="Branch Z")]))
        self.assertIn("غير موجودة", reason_of([make_line(lot="ZZZ")]))

    def test_short_shelf_life_rejected(self):
        rows = [make_row("Branch A", "X1", 0, demand=8), make_row("Warehouse", "SHORT", 500, "2027-02")]
        self.assertIn("قصيرة", reason_of([make_line(lot="SHORT", qty=10)], rows))

    def test_constraints_rejected(self):
        exclude_source = [{"type": "exclude_source", "value": "Warehouse"}]
        exclude_lot = [{"type": "exclude_lot", "value": "b-311"}]
        max_qty = [{"type": "max_qty", "value": 30}]
        for constraints in (exclude_source, exclude_lot):
            self.assertIn("قيد", reason_of([make_line()], constraints=constraints))
        self.assertIn("max_qty", reason_of([make_line()], constraints=max_qty))
        self.assertIsNone(reason_of([make_line(qty=30)], constraints=max_qty))


class FefoTests(unittest.TestCase):
    ROWS = [make_row("Branch A", "X1", 0, demand=8),
            make_row("Warehouse", "EARLY", 100, "2027-06"),
            make_row("Warehouse", "LATE", 100, "2028-05")]

    def test_later_lot_while_earlier_has_stock_rejected(self):
        self.assertIn("FEFO", reason_of([make_line(lot="LATE", qty=50, expiry="2028-05")], self.ROWS))

    def test_earlier_lot_is_valid(self):
        self.assertIsNone(reason_of([make_line(lot="EARLY", qty=50, expiry="2027-06")], self.ROWS))

    def test_later_lot_valid_when_earlier_fully_used_by_plan(self):
        plan = [make_line(lot="EARLY", qty=100, expiry="2027-06"), make_line("L2", lot="LATE", qty=10, expiry="2028-05")]
        self.assertEqual([r["valid"] for r in check(plan, self.ROWS)], [True, True])

    def test_excluded_earlier_lot_does_not_force_fefo(self):
        constraints = [{"type": "exclude_lot", "value": "EARLY"}]
        self.assertIsNone(reason_of([make_line(lot="LATE", qty=50, expiry="2028-05")], self.ROWS, constraints))


class DrainTests(unittest.TestCase):
    def test_two_lines_together_drain_branch_c(self):
        plan = [make_line(**{"from": "Branch C", "lot": "B311", "qty": 20}),
                make_line("L2", **{"from": "Branch C", "to": "Branch B", "lot": "B311", "qty": 20})]
        self.assertIsNone(reason_of(plan[:1]))
        results = check(plan)
        self.assertEqual([r["valid"] for r in results], [False, False])
        self.assertIn("تستنفد", results[1]["invalid_reason"])

    def test_warehouse_reserve_kept(self):
        plan = [make_line(qty=60), make_line("L2", to="Branch B", qty=50)]
        self.assertTrue(check(plan)[0]["valid"] is False)
        self.assertIn("تستنفد", reason_of(plan, index=1))


class ReviewFixTests(unittest.TestCase):
    def test_lot_rows_filtered_by_same_product(self):
        rows = [make_row("Branch C", "B204", 5)] + [{**get_inventory_rows()[4]}]  # + صف المحلول
        self.assertEqual(len(find_lot_rows(rows, "Branch C", "b-204", NOTICE)), 1)
        self.assertEqual(find_lot_rows(get_inventory_rows(), "Branch C", "B204", NOTICE), [])

    def test_held_quantity_ignores_other_product_with_same_lot(self):
        rows = get_inventory_rows() + [make_row("Branch C", "B311", 5)]
        rows.append({**make_row("Branch C", "SYR", 500), "form": "Syrup"})
        reason = reason_of([make_line(**{"from": "Branch C", "lot": "SYR", "qty": 10})], rows)
        self.assertIn("غير موجودة", reason)

    def test_confirmed_suspended_row_rejected_as_source(self):
        suspended = [{"site": "Warehouse", "lot": "B311"}]
        results = validate_plan_lines([make_line()], get_inventory_rows(), NOTICE, [], TODAY, suspended)
        self.assertIn("مسحوبة", results[0]["invalid_reason"])
        self.assertIsNone(validate_plan_lines([make_line()], get_inventory_rows(), NOTICE, [], TODAY)[0]["invalid_reason"])

    def test_lot_suspended_at_another_site_rejected_as_source(self):
        suspended = [{"site": "Branch A", "lot": "B311"}]
        results = validate_plan_lines([make_line()], get_inventory_rows(), NOTICE, [], TODAY, suspended)
        self.assertIn("معلّقة في موقع آخر", results[0]["invalid_reason"])

    def test_validate_plan_tool_accepts_suspended(self):
        result = validate_plan([BASE_LINE], notice=NOTICE, suspended=[{"site": "Warehouse", "lot": "B311"}],
                               today=TODAY)
        self.assertFalse(result[0]["valid"])

    def test_int_lot_in_plan_line(self):
        rows = get_inventory_rows() + [make_row("Warehouse", "12345", 100)]
        self.assertIsNone(reason_of([make_line(lot=12345, qty=10)], rows))


if __name__ == "__main__":
    unittest.main()
