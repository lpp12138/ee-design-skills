import json
from pathlib import Path
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parent


class PowerTests(unittest.TestCase):
    def run_sweep(self, ppd, expected=1):
        p = subprocess.run([sys.executable, ROOT / "scripts/pdn.py", ROOT / "assets/pdn.csv",
                            "--droop-mv", "50", "--step-a", "0.1", "--ppd", str(ppd)],
                           capture_output=True, text=True)
        self.assertEqual(p.returncode, expected, p.stderr)
        if expected != 2:
            return json.loads(p.stdout)

    def test_nominal_vs_spice(self):
        report = self.run_sweep(200)
        self.assertEqual(report["target_ohm"], 0.5)
        self.assertEqual(report["worst_case"], "biased")
        self.assertEqual(report["cases"]["biased"]["over_samples"], 13)
        nominal = report["cases"]["nominal"]
        self.assertEqual(nominal["status"], "within")
        sim = ROOT.parent / "ee-sim-verify"
        ref = json.loads(subprocess.check_output(["uv", "run", sim / "scripts/check.py",
                                                  "spice", sim / "assets/pdn.cir"]))
        self.assertAlmostEqual(nominal["peak_ohm"], ref["maximum"], places=6)
        self.assertAlmostEqual(nominal["peak_hz"], ref["peak_at"], delta=1)

    def test_refinement(self):
        base, fine = self.run_sweep(200), self.run_sweep(400)
        for name in base["cases"]:
            self.assertAlmostEqual(base["cases"][name]["peak_ohm"],
                                   fine["cases"][name]["peak_ohm"], delta=0.01)

    def test_empty_grid(self):
        self.run_sweep(0, 2)
