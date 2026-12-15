import json
import math
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parent


class WeaveTests(unittest.TestCase):
    def setUp(self):
        self.cfg = json.loads((ROOT/"assets/weave.json").read_text())

    def execute(self, code=1):
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "case.json").write_text(json.dumps(self.cfg))
            p = subprocess.run([sys.executable, ROOT/"scripts/weave.py", "case.json"],
                               cwd=tmp, capture_output=True, text=True)
            self.assertEqual(p.returncode, code, p.stderr or p.stdout[:200])
            self.assertNotIn("Traceback", p.stderr)
            if code != 2:
                return json.loads(p.stdout)

    def test_half_pitch(self):
        data = self.execute()
        nominal = data["installed"]["cases"]["nominal"]
        self.assertAlmostEqual(nominal["radius_ps"], 2*60*.08)
        self.assertAlmostEqual(nominal["min_ps"], -8.8)
        self.assertAlmostEqual(nominal["max_ps"], 10.4)
        self.assertEqual(data["best"]["angle_deg"], 30)
        self.assertEqual(data["feasible"], 5)

    def test_rotation_and_geometry_invariance(self):
        old = self.execute()
        self.cfg["positive_mm"].insert(1, [25, 0])
        for leg in ("positive_mm", "negative_mm"):
            self.cfg[leg] = [[x+100, y-75] for x, y in reversed(self.cfg[leg])]
        self.cfg["installed_deg"] = 180
        new = self.execute()
        self.assertAlmostEqual(old["installed"]["margin_ps"], new["installed"]["margin_ps"])
        self.assertAlmostEqual(old["best"]["margin_ps"], new["best"]["margin_ps"])

    def test_full_period_common_mode(self):
        self.cfg.update(negative_mm=[[0, .5], [60, .5], [65, 5.5]], candidate_deg=[])
        del self.cfg["cases"]["offset"]
        result = self.execute(0)
        self.assertAlmostEqual(result["installed"]["worst_abs_ps"], .8)

    def test_fixed_offset_and_length(self):
        self.cfg.update(positive_mm=[[0, 0], [3, 4]], negative_mm=[[0, 1], [3, 1]],
                        fixed_n_minus_p_ps=-1)
        for case in self.cfg["cases"].values():
            case["amplitude_ps_mm"] = [0, 0]
        data = self.execute()
        self.assertEqual(data["feasible"], 0)
        self.assertAlmostEqual(data["installed"]["cases"]["nominal"]["center_ps"], -13)

    def test_independent_midpoint_quadrature(self):
        self.cfg.update(positive_mm=[[0, 0], [1, .1], [2, -.3]], negative_mm=[[0, .25], [1.5, .4]])
        case = self.cfg["cases"]["offset"]
        angle = math.radians(15-case["axis_deg"])
        c, s = math.cos(angle), math.sin(angle)
        report = self.execute(0)
        result = next(t for t in report["candidates"] if t["angle_deg"] == 15)["cases"]["offset"]

        def integrate(path, axis, shift):
            total = 0.
            n = 8000
            for a, b in zip(path, path[1:]):
                for i in range(n):
                    x, y = [u+(v-u)*(i+.5)/n for u, v in zip(a, b)]
                    distance = (x*c-y*s, x*s+y*c)[axis]
                    total += math.dist(a,b)/n * math.cos(math.tau*distance/case["pitch_mm"][axis]+shift)
            return total

        for k in (0, 1):
            diff = [integrate(self.cfg["negative_mm"], k, phase) -
                    integrate(self.cfg["positive_mm"], k, phase) for phase in (0, math.pi/2)]
            self.assertAlmostEqual(result["axis_ps"][k], math.hypot(*diff)*case["amplitude_ps_mm"][k],
                                   delta=1e-7)

    def test_invalid_geometry_and_material(self):
        self.cfg["cases"]["offset"]["pitch_mm"] = [0, .5]
        self.execute(2)
        del self.cfg["cases"]["offset"]
        self.cfg["negative_mm"] = [[0, 0], [0, 0]]
        self.execute(2)
