"""فحص الخواص: مخازن عشوائية كثيرة، وكل خطة يبنيها الكود يجب أن يقبلها المدقق وألا تكسر قاعدة أمان."""
import random
import unittest
from datetime import date

from backend.agent.notice_parser import normalize_lot
from backend.agent.plan_builder import (
    THRESHOLD_DAYS,
    WAREHOUSE_MIN_RESERVE,
    WAREHOUSE_SITE,
    build_plan,
    is_same_product,
    list_usable_rows,
    mark_suspended_rows,
)
from backend.agent.plan_validator import validate_plan_lines

TODAY = date(2026, 12, 26)
SITES = [WAREHOUSE_SITE, "Branch A", "Branch B", "Branch C", "Branch D"]
LOTS = ["B204", "B-205", "B 206", "C1", "C-1", "D9", "O12", "012"]
NOTICE = {"product": "Amoxicillin", "strength": "500 mg", "form": "Capsules",
          "lots": ["B-204"], "lots_normalized": ["B204"]}


def row(site, lot, qty, expiry="2028-01", demand=0, product="Amoxicillin", strength="500 mg"):
    return {"site": site, "product": product, "strength": strength, "form": "Capsules", "lot": lot,
            "qty": qty, "expiry": expiry, "daily_demand": demand}


def random_case(rng):
    demand = {site: 0 if site == WAREHOUSE_SITE else rng.choice([0, 1, 3, 7, 10, 13]) for site in SITES}
    rows = [row(site, rng.choice(LOTS), rng.choice([0, 3, 10, 25, 40, 77, 150]),
                rng.choice(["2027-01", "2027-03", "2027-03-26", "2027-06", "2028-01", "bad", "03/2027"]),
                demand[site], rng.choice(["Amoxicillin"] * 4 + ["Ibuprofen"]),
                rng.choice(["500 mg", "500mg", "250 mg"]))
            for site in SITES for _ in range(rng.randint(0, 5))]
    notice = {**NOTICE, "held_lots": ["D9"]} if rng.random() < 0.3 else dict(NOTICE)
    suspended = [{"site": item["site"], "lot": item["lot"]} for item in rows
                 if normalize_lot(item["lot"]) == "C1" and rng.random() < 0.3]
    constraints = []
    if rng.random() < 0.3:
        constraints.append({"type": "max_qty", "value": rng.choice([5, 10, 35])})
    if rng.random() < 0.2:
        constraints.append({"type": "exclude_source", "value": rng.choice(SITES)})
    if rng.random() < 0.2:
        constraints.append({"type": "exclude_lot", "value": rng.choice(LOTS)})
    return rows, notice, constraints, suspended


class PlanPropertyTests(unittest.TestCase):
    def assert_safe(self, rows, notice, constraints, suspended):
        plan = build_plan(rows, notice, constraints, TODAY, suspended)["lines"]
        for result in validate_plan_lines(plan, rows, notice, constraints, TODAY, suspended):
            self.assertTrue(result["valid"], result["invalid_reason"])
        self.assertFalse({line["from"] for line in plan} & {line["to"] for line in plan})
        banned = {"B204", *map(normalize_lot, notice.get("held_lots", [])),
                  *(normalize_lot(item["lot"]) for item in suspended)}
        self.assertFalse(banned & {normalize_lot(line["lot"]) for line in plan})
        # احتياطي الموقع من علب يقدر يصرفها: لا دفعة معلقة أو غير محسومة ولو في موقع آخر
        usable = [row for row in list_usable_rows(mark_suspended_rows(rows, suspended), notice, TODAY)
                  if normalize_lot(row["lot"]) not in banned]
        for site in {line["from"] for line in plan}:
            sent = sum(line["qty"] for line in plan if line["from"] == site)
            demand = max(item["daily_demand"] for item in rows if item["site"] == site)
            keep = WAREHOUSE_MIN_RESERVE if site == WAREHOUSE_SITE else THRESHOLD_DAYS * demand
            self.assertGreaterEqual(sum(item["qty"] for item in usable if item["site"] == site) - sent, keep)
        for site, lot in {(line["from"], normalize_lot(line["lot"])) for line in plan}:
            sent = sum(line["qty"] for line in plan
                       if line["from"] == site and normalize_lot(line["lot"]) == lot)
            self.assertLessEqual(sent, sum(item["qty"] for item in rows if item["site"] == site
                                           and normalize_lot(item["lot"]) == lot and is_same_product(item, notice)))
        return len(plan)

    def test_random_inventories_always_give_a_plan_the_checker_accepts(self):
        rng = random.Random(20261226)
        lines = 0
        for number in range(1500):
            rows, notice, constraints, suspended = random_case(rng)
            with self.subTest(number=number):
                lines += self.assert_safe(rows, notice, constraints, suspended)
        self.assertGreater(lines, 300)  # الفحص بلا أسطر لا يثبت شيئاً


class LeftoverAndDuplicateRowTests(unittest.TestCase):
    """حالات وجدها الفحص العشوائي: كانت الخطة تُبنى ثم يرفضها المدقق، فتتوقف القضية."""

    NEEDY = row("Branch A", "B204", 5, demand=5)

    def check(self, rows, constraints=()):
        plan = build_plan(rows, NOTICE, list(constraints), TODAY)["lines"]
        results = validate_plan_lines(plan, rows, NOTICE, list(constraints), TODAY)
        self.assertEqual([item["invalid_reason"] for item in results], [None] * len(plan))
        return [(line["lot"], line["qty"], line["expiry"]) for line in plan]

    def test_leftover_smaller_than_a_pack_does_not_block_the_next_lot(self):
        rows = [self.NEEDY, row(WAREHOUSE_SITE, "EARLY", 25, "2027-06"), row(WAREHOUSE_SITE, "LATE", 100)]
        self.assertEqual(self.check(rows), [("EARLY", 20, "2027-06"), ("LATE", 10, "2028-01")])

    def test_a_cap_moves_on_to_the_next_lot(self):
        rows = [self.NEEDY, row(WAREHOUSE_SITE, "EARLY", 40, "2027-06"), row(WAREHOUSE_SITE, "LATE", 100)]
        self.assertEqual(self.check(rows, [{"type": "max_qty", "value": 10}]),
                         [("EARLY", 10, "2027-06"), ("LATE", 10, "2028-01")])

    def test_one_lot_with_two_expiry_dates_uses_the_nearer_one(self):
        rows = [self.NEEDY, row(WAREHOUSE_SITE, "X1", 30, "2028-01"), row(WAREHOUSE_SITE, "X-1", 30, "2027-06")]
        self.assertEqual(self.check(rows), [("X-1", 30, "2027-06")])

    def test_one_lot_with_an_unreadable_or_short_expiry_is_not_a_source(self):
        for expiry in ("bad", "2027-01"):
            rows = [self.NEEDY, row(WAREHOUSE_SITE, "X1", 100), row(WAREHOUSE_SITE, "X1", 5, expiry)]
            self.assertEqual(self.check(rows), [], expiry)

    def test_a_whole_pack_left_in_an_older_lot_is_still_refused(self):
        rows = [self.NEEDY, row(WAREHOUSE_SITE, "EARLY", 30, "2027-06"), row(WAREHOUSE_SITE, "LATE", 100)]
        plan = [{"line_id": "L1", "from": WAREHOUSE_SITE, "to": "Branch A", "lot": "EARLY", "qty": 10},
                {"line_id": "L2", "from": WAREHOUSE_SITE, "to": "Branch A", "lot": "LATE", "qty": 20}]
        results = validate_plan_lines(plan, rows, NOTICE, [], TODAY)
        self.assertTrue(results[0]["valid"])
        self.assertIn("FEFO", results[1]["invalid_reason"])


if __name__ == "__main__":
    unittest.main()
