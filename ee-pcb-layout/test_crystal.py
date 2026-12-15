import json
import math
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent


class CrystalTests(unittest.TestCase):
    def setUp(self):
        self.cfg = json.loads((ROOT/"assets/crystal.json").read_text())

    def run_case(self, code=1):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"config.json"
            path.write_text(json.dumps(self.cfg))
            proc = subprocess.run([sys.executable, ROOT/"scripts/crystal.py", path],
                                  capture_output=True, text=True, cwd=tmp)
            self.assertEqual(proc.returncode, code, proc.stderr)
            if code != 2:
                return json.loads(proc.stdout)
            self.assertNotIn("Traceback", proc.stderr)

    def test_selection(self):
        data = self.run_case()
        self.assertEqual(data["recommended"]["cap_pf"], 21)
        self.assertLess(data["installed"]["margin_ppm"], 0)
        self.assertLess(data["installed"]["gain_margin"], 0)
        self.cfg["installed_pf"] = 21
        self.assertTrue(self.run_case(0)["installed"]["meets"])

    def test_no_feasible_capacitor(self):
        self.cfg["gm_min_ms"] = 3.3
        self.assertIsNone(self.run_case()["recommended"])
        self.cfg.update(limit_ppm=20, gm_min_ms=20, candidates_pf=[])
        self.assertIsNone(self.run_case()["recommended"])

    def test_symmetric_rated_load(self):
        self.cfg.update(pin_a_pf=[2,2], pin_b_pf=[2,2], mutual_pf=[0,0],
                        cap_tolerance_pct=0, gm_min_ms=10)
        current = self.run_case(0)["installed"]
        nominal = current["nominal"]
        self.assertEqual(nominal["load_pf"],12)
        self.assertAlmostEqual(nominal["pull_ppm"],0)
        self.assertAlmostEqual(nominal["gmcrit_ms"],4*70*(math.tau*16e6*14.5e-12)**2*1000)
        self.assertAlmostEqual(current["margin_ppm"],22)

    def test_same_load_asymmetric_drive(self):
        self.cfg.update(pin_a_pf=[0,0], pin_b_pf=[18,18], mutual_pf=[0,0],
                        installed_pf=18, cap_tolerance_pct=0, gm_min_ms=10)
        nominal = self.run_case(0)["installed"]["nominal"]
        self.assertEqual(nominal["load_pf"],12)
        self.assertAlmostEqual(nominal["gmcrit_ms"],4.5*70*(math.tau*16e6*14.5e-12)**2*1000)

    def test_invalid_bounds(self):
        for key, value in [("cap_tolerance_pct",100),("mutual_pf",[2,1]),("gm_min_ms",0)]:
            with self.subTest(key=key):
                original = self.cfg[key]
                self.cfg[key] = value
                self.run_case(2)
                self.cfg[key] = original

    def test_spice_loaded_resonance_and_negative_resistance(self):
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run(["ngspice","-n","-b",ROOT/"assets/crystal.cir"], cwd=tmp,
                           capture_output=True, check=True)
            rows = [list(map(float,line.split())) for line in Path(tmp,"quartz.dat").read_text().splitlines()]
        lo,hi = next((a,b) for a,b in zip(rows,rows[1:]) if a[1]<=0<b[1])
        freq = lo[0]-lo[1]*(hi[0]-lo[0])/(hi[1]-lo[1])
        current = self.run_case()["installed"]["max_load"]
        self.assertAlmostEqual(current["frequency_hz"],freq,delta=.01)
        # Scale the 1 uS test source to offset 70 ohms of loss.
        critical_ms = -.001*70/lo[2]
        self.assertAlmostEqual(current["gmcrit_ms"],critical_ms,delta=.00001)
