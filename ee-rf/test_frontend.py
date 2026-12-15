import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent
ASSETS = ROOT / "assets"


class FrontendTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name)
        self.plan = json.loads((ASSETS/"frontend.json").read_text())
        self.plan["blockers"] = str(ASSETS/"blockers.json")

    def run_plan(self, code=0):
        path = self.base/"input.json"
        path.write_text(json.dumps(self.plan))
        proc = subprocess.run([sys.executable, ROOT/"scripts/frontend.py", path],
                              cwd=self.base, capture_output=True, text=True)
        self.assertEqual(proc.returncode, code, proc.stderr or proc.stdout[:300])
        self.assertNotIn("Traceback", proc.stderr)
        if code != 2:
            return json.loads(proc.stdout)

    def test_nominal_and_hot(self):
        result = self.run_plan()
        self.assertEqual(result["feasible_by_case"], {"nominal": 4, "hot": 3})
        self.assertEqual(result["feasible"], 3)
        self.assertEqual(result["evaluated"], 8)
        first = result["designs"][0]["cases"]["nominal"]
        self.assertAlmostEqual(first["sensitivity_dbm"], -99.72879711)
        self.assertAlmostEqual(first["im3_margin_db"], 45.74250564)
        for row in result["designs"]:
            self.assertEqual(row["passed"], row["pareto"])
            self.assertEqual(row["passed"], all(c["passed"] for c in row["cases"].values()))

    def test_cannot_switch_parts_between_cases(self):
        lna = self.plan["options"]["lna"]
        invalid = {"nf_db": 20}
        lna["alternate"] = {"nominal": invalid, "hot": lna["linear"]["hot"]}
        lna["linear"]["hot"] = invalid
        result = self.run_plan(1)
        self.assertTrue(all(result["feasible_by_case"].values()))
        self.assertEqual(result["feasible"], 0)
        self.assertEqual(result["pareto_count"], 0)

    def test_pareto_and_ties_against_pairwise_comparison(self):
        lna = self.plan["options"]["lna"]
        lna["duplicate"] = lna["linear"]
        lna["weaker"] = {case: dict(v, iip3_dbm=v["iip3_dbm"]-1) for case, v in lna["linear"].items()}
        result = self.run_plan()
        good = [r for r in result["designs"] if r["passed"]]
        self.assertGreater(len(good), result["pareto_count"])
        self.assertEqual(result["pareto_count"], 6)
        for row in good:
            keys = ("tone_margin_db", "sensitivity_margin_db")
            dominated = any(all(other[k] >= row[k] for k in keys) and
                            any(other[k] > row[k] for k in keys) for other in good)
            self.assertEqual(row["pareto"], not dominated)

    def test_distinct_worst_cases_and_order_independence(self):
        self.plan["cases"]["nominal"]["tone_delta_db"] = [6, 6]
        first = self.run_plan()
        self.assertEqual(first['feasible'], 1)
        self.plan["cases"] = dict(reversed(list(self.plan["cases"].items())))
        self.assertEqual(first, self.run_plan())
        row = first["designs"][0]
        self.assertEqual(row["tone_case"], "nominal")
        self.assertEqual(row["sensitivity_case"], "hot")

    def test_incomplete_choices(self):
        model = self.plan["options"]["lna"]["linear"]
        del model["hot"]
        self.run_plan(2)
        model["hot"] = {"typo": 1}
        self.run_plan(2)
