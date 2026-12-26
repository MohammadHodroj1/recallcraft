"""اختبارات بناء الخطة (قواعد صافية، تاريخ ثابت، بلا Claude)."""
import unittest
from datetime import date

from backend.agent.inventory_source import get_inventory_rows
from backend.agent.plan_builder import (
    build_plan,
    find_sites_in_need,
    has_enough_shelf_life,
    is_same_product,
    parse_expiry,
)
from backend.agent.tools import propose_plan

TODAY = date(2026, 12, 5)
NOTICE = {"product": "Amoxicillin", "strength": "500 mg", "form": "Capsules",
          "lots_normalized": ["B204"]}


def make_row(site, lot, qty, expiry="2027-09", demand=0, strength="500 mg", form="Capsules"):
    return {"site": site, "product": "Amoxicillin", "strength": strength, "form": form,
            "lot": lot, "qty": qty, "expiry": expiry, "daily_demand": demand}


def summarize(plan):
    return [(line["from"], line["to"], line["lot"], line["qty"], line["expiry"])
            for line in plan["lines"]]


class ReferenceCaseTests(unittest.TestCase):
    def test_reference_plan_is_exact(self):
        plan = build_plan(get_inventory_rows(), NOTICE, [], TODAY)
        self.assertEqual(summarize(plan), [("Warehouse", "Branch A", "B311", 40, "2027-09"),
                                           ("Warehouse", "Branch B", "B311", 50, "2027-09")])
        self.assertEqual([line["line_id"] for line in plan["lines"]], ["L1", "L2"])
        self.assertEqual(plan["uncovered"], [])
        self.assertIn("Branch A", plan["lines"][0]["reason"])

    def test_sources_explain_the_reference_quantities(self):
        # المستودع: 120 صالحة، يبقى 20 احتياطاً، فأقصى نقل 100. الخطة تأخذ 90 فقط.
        plan = build_plan(get_inventory_rows(), NOTICE, [], TODAY)
        by_site = {source["site"]: source for source in plan["sources"]}
        self.assertEqual(by_site["Warehouse"], {"site": "Warehouse", "stock": 120, "keep": 20, "movable": 100})
        self.assertNotIn("Branch A", by_site)  # الفرع المحتاج لا يكون مصدراً
        self.assertLessEqual(sum(l["qty"] for l in plan["lines"] if l["from"] == "Warehouse"),
                             by_site["Warehouse"]["movable"])

    def test_needs_sorted_most_urgent_first(self):
        needs = find_sites_in_need(get_inventory_rows(), NOTICE, TODAY)
        self.assertEqual([need["site"] for need in needs], ["Branch A", "Branch B"])
        self.assertEqual([need["need"] for need in needs], [41, 50])

    def test_syrup_never_used(self):
        plan = build_plan(get_inventory_rows(), NOTICE, [], TODAY)
        self.assertTrue(is_same_product(get_inventory_rows()[0], {**NOTICE, "product": "  amoxicillin "}))
        self.assertFalse(is_same_product(get_inventory_rows()[4], NOTICE))
        self.assertEqual({line["lot"] for line in plan["lines"]}, {"B311"})
        self.assertEqual({line["from"] for line in plan["lines"]}, {"Warehouse"})

    def test_propose_plan_returns_lines_and_needs_notice(self):
        result = propose_plan("CASE-001", [], notice=NOTICE, today=TODAY)
        self.assertEqual([line["qty"] for line in result["lines"]], [40, 50])
        self.assertEqual(result["uncovered"], [])
        with self.assertRaises(ValueError):
            propose_plan("CASE-001", [])

    def test_propose_plan_exposes_uncovered_sites(self):
        constraints = [{"type": "exclude_source", "value": "Warehouse"}]
        result = propose_plan("CASE-001", constraints, notice=NOTICE, today=TODAY)
        self.assertIn({"site": "Branch B", "missing_qty": 50}, result["uncovered"])


class SourceRuleTests(unittest.TestCase):
    def test_recalled_lot_never_source(self):
        rows = [make_row("Branch A", "B311", 0, demand=8), make_row("Warehouse", "B-204", 500)]
        self.assertEqual(build_plan(rows, NOTICE, [], TODAY)["lines"], [])

    def test_fefo_picks_earlier_expiry(self):
        rows = [make_row("Branch A", "X1", 0, demand=8),
                make_row("Warehouse", "LATE", 100, expiry="2028-05"),
                make_row("Warehouse", "EARLY", 100, expiry="2027-06")]
        lines = build_plan(rows, NOTICE, [], TODAY)["lines"]
        self.assertEqual([(line["lot"], line["qty"]) for line in lines], [("EARLY", 50)])

    def test_fefo_across_sites_prefers_earlier_expiry(self):
        rows = [make_row("Branch A", "X1", 0, demand=8),
                make_row("Warehouse", "LATE", 100, expiry="2028-05"),
                make_row("Branch C", "EARLY", 100, expiry="2027-06", demand=1)]
        lines = build_plan(rows, NOTICE, [], TODAY)["lines"]
        self.assertEqual([(line["from"], line["lot"]) for line in lines], [("Branch C", "EARLY")])

    def test_short_shelf_life_excluded(self):
        self.assertFalse(has_enough_shelf_life(make_row("W", "S", 1, expiry="2027-02"), TODAY))
        self.assertFalse(has_enough_shelf_life(make_row("W", "S", 1, expiry="bad"), TODAY))
        self.assertTrue(has_enough_shelf_life(make_row("W", "S", 1, expiry="2027-03-31"), TODAY))
        rows = [make_row("Branch A", "X1", 0, demand=8),
                make_row("Warehouse", "SHORT", 500, expiry="2027-02")]
        self.assertEqual(build_plan(rows, NOTICE, [], TODAY)["lines"], [])

    def test_source_branch_keeps_threshold_days(self):
        rows = [make_row("Branch A", "X1", 0, demand=8), make_row("Branch C", "C1", 60, demand=6)]
        lines = build_plan(rows, NOTICE, [], TODAY)["lines"]
        self.assertEqual([line["qty"] for line in lines], [30])  # 60 - 5*6

    def test_warehouse_keeps_reserve(self):
        rows = [make_row("Branch A", "X1", 0, demand=8), make_row("Warehouse", "W1", 50)]
        lines = build_plan(rows, NOTICE, [], TODAY)["lines"]
        self.assertEqual([line["qty"] for line in lines], [30])  # 50 - 20


class ConstraintTests(unittest.TestCase):
    def test_exclude_source_forces_branch_c(self):
        constraints = [{"type": "exclude_source", "value": "Warehouse"}]
        plan = build_plan(get_inventory_rows(), NOTICE, constraints, TODAY)
        self.assertEqual(summarize(plan), [("Branch C", "Branch A", "B311", 20, "2027-09")])
        self.assertEqual(plan["uncovered"], [{"site": "Branch A", "missing_qty": 21},
                                             {"site": "Branch B", "missing_qty": 50}])

    def test_exclude_lot_uses_normalized_lot(self):
        rows = [make_row("Branch A", "X1", 0, demand=8),
                make_row("Warehouse", "EARLY", 100, expiry="2027-06"),
                make_row("Warehouse", "L-2", 100, expiry="2028-01")]
        constraints = [{"type": "exclude_lot", "value": "early"}]
        lines = build_plan(rows, NOTICE, constraints, TODAY)["lines"]
        self.assertEqual([(line["lot"], line["qty"]) for line in lines], [("L-2", 50)])

    def test_max_qty_caps_each_line(self):
        constraints = [{"type": "max_qty", "value": 20}]
        plan = build_plan(get_inventory_rows(), NOTICE, constraints, TODAY)
        self.assertEqual([(line["from"], line["to"], line["qty"]) for line in plan["lines"]],
                         [("Warehouse", "Branch A", 20), ("Branch C", "Branch A", 20),
                          ("Warehouse", "Branch B", 20)])
        self.assertEqual(plan["uncovered"], [{"site": "Branch B", "missing_qty": 30}])


class CoverageTests(unittest.TestCase):
    def test_not_enough_stock_gives_partial_lines_and_uncovered(self):
        rows = [make_row("Branch A", "X1", 0, demand=8), make_row("Branch B", "X2", 0, demand=10),
                make_row("Warehouse", "W1", 80)]
        plan = build_plan(rows, NOTICE, [], TODAY)
        self.assertEqual(summarize(plan), [("Warehouse", "Branch A", "W1", 50, "2027-09"),
                                           ("Warehouse", "Branch B", "W1", 10, "2027-09")])
        self.assertEqual(plan["uncovered"], [{"site": "Branch B", "missing_qty": 60}])

    def test_no_needs_gives_empty_plan(self):
        rows = [make_row("Branch A", "X1", 100, demand=8), make_row("Warehouse", "W1", 100)]
        plan = build_plan(rows, NOTICE, [], TODAY)
        self.assertEqual((plan["lines"], plan["uncovered"]), ([], []))


class ProductMatchingTests(unittest.TestCase):
    def test_strength_ignores_case_and_spaces(self):
        for strength in ("500mg", "500 mg", "500  MG"):
            self.assertTrue(is_same_product(make_row("W", "L", 1, strength=strength), NOTICE), strength)
        self.assertFalse(is_same_product(make_row("W", "L", 1, strength="250 mg"), NOTICE))

    def test_form_ignores_case_and_plural(self):
        for form in ("capsule", "Capsules", " CAPSULE "):
            self.assertTrue(is_same_product(make_row("W", "L", 1, form=form), NOTICE), form)
        self.assertFalse(is_same_product(make_row("W", "L", 1, form="Syrup"), NOTICE))

    def test_name_whole_word_containment(self):
        long_notice = {**NOTICE, "product": "Amoxicillin 500 mg Capsules"}
        self.assertTrue(is_same_product(make_row("W", "L", 1), long_notice))
        row = {**make_row("W", "L", 1), "product": "Amoxicillin 500 mg Capsules"}
        self.assertTrue(is_same_product(row, NOTICE))
        self.assertFalse(is_same_product({**row, "product": "Amoxicillinate"}, NOTICE))  # ليست كلمة كاملة
        self.assertFalse(is_same_product({**row, "product": "Ibuprofen"}, NOTICE))
        self.assertFalse(is_same_product({**row, "product": ""}, NOTICE))


class SuspendedAndRobustnessTests(unittest.TestCase):
    def test_confirmed_row_suspended_even_if_lot_not_recalled(self):
        rows = [make_row("Branch A", "X1", 0, demand=8), make_row("Warehouse", "W1", 100),
                make_row("Branch C", "C1", 100, demand=1)]
        suspended = [{"site": "Warehouse", "lot": "w-1"}]
        lines = build_plan(rows, NOTICE, [], TODAY, suspended)["lines"]
        self.assertEqual({line["from"] for line in lines}, {"Branch C"})
        self.assertIn("Warehouse", {line["from"] for line in build_plan(rows, NOTICE, [], TODAY)["lines"]})

    def test_lot_suspended_at_one_site_never_comes_back_from_another(self):
        rows = [make_row("Branch A", "X1", 40, demand=8), make_row("Warehouse", "X1", 60, expiry="2027-06"),
                make_row("Warehouse", "W1", 100)]
        plan = build_plan(rows, NOTICE, [], TODAY, [{"site": "Branch A", "lot": "x-1"}])
        self.assertEqual({line["lot"] for line in plan["lines"]}, {"W1"})
        # الستون المعلقة ليست صالحة ولا احتياطاً: الاحتياطي 20 يبقى من W1 نفسها
        self.assertEqual(plan["sources"], [{"site": "Warehouse", "stock": 100, "keep": 20, "movable": 80}])

    def test_daily_demand_none_is_zero(self):
        rows = [make_row("Branch A", "X1", 0, demand=8), {**make_row("Branch C", "C1", 100), "daily_demand": None},
                make_row("Warehouse", "W1", 100)]
        self.assertTrue(build_plan(rows, NOTICE, [], TODAY)["lines"])

    def test_expiry_formats(self):
        for text in ("2027-03", "2027-03-15", "2027/03", "03/2027"):
            self.assertEqual(parse_expiry(text).year, 2027, text)
            self.assertEqual(parse_expiry(text).month, 3, text)
        self.assertIsNone(parse_expiry("bad"))
        self.assertIsNone(parse_expiry(None))

    def test_exclude_source_is_case_insensitive(self):
        constraints = [{"type": "exclude_source", "value": " warehouse "}]
        plan = build_plan(get_inventory_rows(), NOTICE, constraints, TODAY)
        self.assertNotIn("Warehouse", {line["from"] for line in plan["lines"]})

    def test_exclude_lot_ignores_case_dashes_spaces(self):
        constraints = [{"type": "exclude_lot", "value": " b-311 "}]
        plan = build_plan(get_inventory_rows(), NOTICE, constraints, TODAY)
        self.assertNotIn("B311", {line["lot"] for line in plan["lines"]})


if __name__ == "__main__":
    unittest.main()
