import json
import math
from pathlib import Path
import subprocess
import unittest

ROOT = Path(__file__).parent


class MatchingTests(unittest.TestCase):
    def run_match(self, *cases, code=0):
        cmd = ["uv", "run", ROOT / "scripts/match.py", ROOT / "assets/load.s1p"]
        for case in cases:
            cmd.extend(["--candidate", case])
        proc = subprocess.run(cmd, capture_output=True, text=True)
        self.assertEqual(proc.returncode, code, proc.stderr)
        if code == 0:
            return json.loads(proc.stdout)

    def test_rank(self):
        r = self.run_match("PL:3", "PL:3.6", "PL:3.3")
        best = r["candidates"][0]
        self.assertAlmostEqual(r["baseline"]["s11_db"][1], -6.9897, places=4)
        self.assertEqual(best["load_to_source"], ["PL:3.3"])
        self.assertEqual(best["worst_hz"], 2.4e9)
        self.assertAlmostEqual(best["worst_db"], -20.9653, places=4)

    def test_independent_impedance_calculation(self):
        w = 2*math.pi*2.45e9
        z = 25-25j
        z += 1j*w*3e-9
        z = 1/(1/z + 1j*w*1e-12)
        z += 1/(1j*w*2e-12)
        z = 1/(1/z + 1/(1j*w*5e-9))
        db = 20*math.log10(abs((z-50)/(z+50)))
        r = self.run_match("SL:3,PC:1,SC:2,PL:5")
        self.assertAlmostEqual(r["candidates"][0]["s11_db"][1], db)

    def test_bad_value(self):
        self.run_match("PL:0", code=2)
