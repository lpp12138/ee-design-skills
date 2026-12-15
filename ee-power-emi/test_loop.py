import json
import math
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parent


class LoopTests(unittest.TestCase):
    def measure(self, data, options="", code=0):
        with tempfile.TemporaryDirectory() as tmp:
            if isinstance(data, Path):
                path = data
            else:
                path = Path(tmp, "sweep.csv")
                path.write_text("hz,gain_db,phase_deg\n"+data)
            p = subprocess.run([sys.executable, ROOT / "scripts/loop.py", path, *options.split()],
                               capture_output=True, text=True)
            self.assertEqual(p.returncode, code, p.stderr)
            if code == 2:
                self.assertNotIn("Traceback", p.stderr)
                return
            return json.loads(p.stdout)

    def test_analytic_rc(self):
        r = self.measure(ROOT / "assets/loop.cir", "--min-pm-deg 40 --min-gm-db 6")
        pole = 1/(2*math.pi*1e-5)
        self.assertEqual(r["sampled_status"], "within")
        self.assertAlmostEqual(r["unity_gain"][0]["hz"], pole, delta=.1)
        self.assertAlmostEqual(r["negative_real_axis"][0]["hz"], pole*math.sqrt(3), delta=.1)
        self.assertAlmostEqual(r["min_pm_deg"], 45, delta=.001)
        self.assertAlmostEqual(r["min_gm_db"], 20*math.log10(math.sqrt(8)), delta=.001)

    def test_many_crossings(self):
        r = self.measure(ROOT / "assets/loop.csv", "--min-pm-deg 30 --min-gm-db 6", 1)
        self.assertEqual([e["direction"] for e in r["unity_gain"]], ["falling", "rising", "falling"])
        self.assertEqual([e["pm_deg"] for e in r["unity_gain"]], [43.75, 18, 7])
        self.assertAlmostEqual(r["min_gm_db"], 2.8)

    def test_exact_hit(self):
        r = self.measure("1,10,-100\n10,0,-135\n100,-10,180\n1000,-20,140",
                         "--min-pm-deg 45 --min-gm-db 10")
        self.assertEqual(len(r["unity_gain"]), 1)
        self.assertEqual(len(r["negative_real_axis"]), 1)
        self.assertEqual(r["min_gm_db"], 10)

    def test_negative_margins(self):
        r = self.measure("10,6,-160\n100,-2,160", "--min-pm-deg 0", 1)
        self.assertEqual(r["min_pm_deg"], -10)
        self.assertEqual(r["min_gm_db"], -2)

    def test_incomplete(self):
        r = self.measure("1,5,-45\n2,-5,-90", "--min-gm-db 6", 3)
        self.assertIsNone(r["min_gm_db"])
        self.assertEqual(r["sampled_status"], "unconfirmed")
        self.assertEqual(self.measure("1,0,-20\n2,-2,-40", "--min-pm-deg 5", 3)
                         ["unity_gain"][0]["direction"], "edge")

    def test_touch_and_plateau(self):
        for middle, kind in [("2,0,-65", "touch"), ("2,0,-65\n3,0,-75", "plateau")]:
            r = self.measure(f"1,5,-40\n{middle}\n4,5,-80", "--min-pm-deg 20", 3)
            self.assertEqual(r["unity_gain"][0]["direction"], kind)

    def test_continuous_phase(self):
        r = self.measure("1,-10,-90\n100,-30,-630", "--unwrapped")
        self.assertEqual([p["phase_deg"] for p in r["negative_real_axis"]], [-180, -540])
        self.assertEqual(r["sampled_status"], "unrated")

    def test_receiver_channels(self):
        for data, ratio in [("1,6,80\n10,-6,20", "B/A"), ("1,-6,-80\n10,6,-20", "A/B")]:
            r = self.measure(data, "--ratio "+ratio)
            self.assertAlmostEqual(r["min_pm_deg"], 50)
            self.assertEqual(r["unity_gain"][0]["direction"], "falling")

    def test_invalid(self):
        for data in ["1,4,0\n2,-4,-180", "1,4,0\n1,5,9", "1,nan,0\n2,0,-90", ""]:
            self.measure(data, code=2)
