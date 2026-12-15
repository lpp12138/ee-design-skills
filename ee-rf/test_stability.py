import cmath
import json
import math
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent
AMP = ROOT / "assets/amplifier.s2p"


class StabilityTests(unittest.TestCase):
    def run_tool(self, *args, code=0, data=None, path=AMP):
        with tempfile.TemporaryDirectory() as tmp:
            if data:
                path = Path(tmp) / "device.s2p"
                path.write_text("# MHz S RI R 50\n"+data)
            proc = subprocess.run(["uv", "run", ROOT / "scripts/stability.py", path, *args],
                                  cwd=tmp, capture_output=True, text=True)
            self.assertEqual(proc.returncode, code, proc.stderr or proc.stdout)
            self.assertNotIn("Traceback", proc.stderr)
            if code != 2:
                return json.loads(proc.stdout)

    def test_band_and_margin(self):
        sweep = self.run_tool(code=1)
        self.assertEqual(sweep["failed_hz"], [1e8])
        point = sweep["points"][0]
        self.assertAlmostEqual(point["k"], .7825)
        self.assertAlmostEqual(point["mu"], 10/13)
        self.assertAlmostEqual(point["mu_prime"], 14/17)
        self.assertEqual(self.run_tool("--lo", "9e8")["samples"], 3)
        result = self.run_tool("--lo", "9e8", "--min-mu", "2", code=1)
        self.assertEqual(result["conditional_count"], 0)
        self.assertEqual(result["failed_hz"], [9e8])

    def test_complex_terminations_against_scan(self):
        point = self.run_tool("--lo", "9e8", "--hi", "9e8")["points"][0]
        a, b = .3-.2j, -.2+.1j
        p = (2-3j)*(-.04+.02j)
        for name, x, y in [("input", a, b), ("output", b, a)]:
            def magnitude(deg):
                gamma = cmath.exp(1j*math.radians(deg))
                return abs(x+p*gamma/(1-y*gamma))
            report = point[name]
            self.assertAlmostEqual(magnitude(report["termination_deg"]), report["max_abs"])
            best = max(magnitude(i/100) for i in range(36000))
            self.assertAlmostEqual(best, report["max_abs"], places=7)

    def test_unilateral(self):
        ideal, finite = self.run_tool(data="1 0 0 4 0 0 0 0 0\n2 .2 0 4 0 0 0 .5 0\n")["points"]
        self.assertIsNone(ideal["k"])
        self.assertIsNone(ideal["min_mu"])
        self.assertTrue(ideal["unconditional"])
        self.assertEqual(finite["mu"], 2)
        self.assertEqual(finite["mu_prime"], 5)
        self.run_tool(data="1 1 0 4 0 0 0 0 0\n", code=1)

    def test_boundary_and_large_determinant(self):
        result = self.run_tool(data="1 0 0 2 0 .5 0 0 0\n2 0 0 4 0 .5 0 0 0\n3 .2 0 4 0 .1 0 1 0\n", code=1)
        first, second, third = result["points"]
        self.assertEqual(first["mu"], 1)
        self.assertGreater(second["k"], 1)
        self.assertGreater(second["delta_abs"], 1)
        self.assertIsNone(third["input"])
        self.assertEqual(result["violations"], 3)

    def test_invalid_inputs(self):
        self.run_tool(path=ROOT / "assets/load.s1p", code=2)
        self.run_tool("--lo", "1e9", "--hi", "1.1e9", code=2)
        self.run_tool("--hi", "3e9", code=2)
        self.run_tool("--min-mu", ".8", code=2)
