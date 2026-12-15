"""Check the independent far-field integral against analytical power patterns."""
import json
import math
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


class PatternTests(unittest.TestCase):
    def run_grid(self, rows, code=0):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, "field.csv")
            path.write_text("theta_deg,phi_deg,directivity_linear\n" + "".join(rows))
            tool = Path(__file__).parent / "scripts/pattern.py"
            p = subprocess.run([sys.executable, tool, path], text=True, capture_output=True)
            self.assertEqual(p.returncode, code, p.stderr)
            if not code:
                return json.loads(p.stdout)
            self.assertNotIn("Traceback", p.stderr)

    def test_short_dipole(self):
        for scale in (1, 2):
            r = self.run_grid(f"{t},{p},{scale*1.5*math.sin(math.radians(t))**2}\n"
                              for p in range(355, -1, -5) for t in range(180, -1, -5))
            self.assertAlmostEqual(r["mean_directivity"], scale, delta=1e-5)
            self.assertAlmostEqual(r["inferred_peak_dbi"], 10*math.log10(1.5), delta=1e-4)
            self.assertEqual(r["peak_theta_deg"], 90)
            self.assertEqual(r["axial_suppression_db"], 300)

    def test_asymmetric_poles(self):
        r = self.run_grid(f"{t},{p},{0.2 if t == 180 else 0.1 if t == 0 else 1}\n"
                          for t in range(0, 181, 4) for p in (0, 90, 180, 270))
        self.assertAlmostEqual(r["mean_directivity"], 1, delta=.001)
        self.assertAlmostEqual(r["axial_suppression_db"], 10*math.log10(5))

    def test_invalid_grids(self):
        grid = [f"{t},{p},1\n" for t in (0, 90, 180) for p in (0, 180)]
        for bad in [grid[:-1], grid + grid[:1], [row.replace("90,", "80,") for row in grid],
                    ["0,0,-1\n"]+grid[1:], []]:
            self.run_grid(bad, code=2)
