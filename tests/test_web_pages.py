"""الصفحات الثابتة: المحاكاة تطابق المخطط الحقيقي، والسكربتات تُقرأ بلا أخطاء إن توفّر node."""
import json
import re
import shutil
import subprocess
import unittest
from datetime import date
from pathlib import Path

from backend.agent.inventory_source import get_inventory_rows
from backend.agent.plan_builder import build_plan

WEB = Path(__file__).resolve().parent.parent / "web"
NOTICE = {"product": "Amoxicillin", "strength": "500 mg", "form": "Capsules", "lots": ["B-204"], "lots_normalized": ["B204"]}
SUSPENDED = [{"site": site, "lot": "B204"} for site in ("Branch A", "Branch B", "Warehouse")]
PLAN_FIELDS = ("line_id", "from", "to", "lot", "qty", "expiry")


def read(name):
    return (WEB / name).read_text(encoding="utf-8")


class SimulationMatchesPlannerTests(unittest.TestCase):
    """ما يعرضه ?mock=1 يجب أن يكون ما يحسبه الكود، لا رقماً كُتب للعرض."""

    def planned(self, constraints):
        plan = build_plan(get_inventory_rows(), NOTICE, constraints, date(2026, 12, 26), SUSPENDED)
        self.assertEqual(plan["uncovered"], [])
        return [{name: line[name] for name in PLAN_FIELDS} for line in plan["lines"]]

    def test_first_plan(self):
        shown = json.loads(re.search(r'"plan": (\[.*?\n  \])', read("live.html"), re.DOTALL).group(1))
        self.assertEqual([{name: line[name] for name in PLAN_FIELDS} for line in shown], self.planned([]))

    def test_plan_with_a_cap_of_40(self):
        block = re.search(r"const mockCappedPlan = \(\) => \[(.*?)\];", read("live.html"), re.DOTALL).group(1)
        lines = [{key: int(number) if number else text for key, text, number in re.findall(r"(\w+):(?:'([^']*)'|(\d+))", line)}
                 for line in block.strip().splitlines()]
        self.assertEqual(lines, self.planned([{"type": "max_qty", "value": 40}]))


class PageScriptTests(unittest.TestCase):
    def test_storage_is_never_read_without_a_guard_while_the_page_starts(self):
        for page in ("live.html", "index.html"):
            for number, line in enumerate(read(page).splitlines(), start=1):
                if "sessionStorage." in line:
                    self.assertIn("try{", line, f"{page}:{number}")

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_every_script_parses(self):
        for page in ("live.html", "branch.html", "index.html"):
            for script in re.findall(r"<script(?![^>]*\bsrc=)[^>]*>(.*?)</script>", read(page), re.DOTALL):
                kind = "module" if re.search(r"^\s*import\s", script, re.MULTILINE) else "commonjs"
                result = subprocess.run(["node", "--check", f"--input-type={kind}", "-"], input=script.encode("utf-8"),
                                        capture_output=True, timeout=30)
                self.assertEqual(result.returncode, 0, f"{page}: {result.stderr.decode('utf-8', 'replace')[:400]}")


if __name__ == "__main__":
    unittest.main()
