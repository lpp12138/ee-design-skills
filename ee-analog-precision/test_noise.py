import json
import math
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent


class NoiseTests(unittest.TestCase):
    def setUp(self):
        self.cfg = json.loads((ROOT/"assets/noise.json").read_text())

    def evaluate(self, code=0, density=100):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, "noise.json")
            path.write_text(json.dumps(self.cfg))
            proc = subprocess.run([sys.executable, ROOT/"scripts/noise.py", path,
                                   "--points-per-decade", str(density)], capture_output=True, text=True, cwd=tmp)
            self.assertEqual(proc.returncode, code, proc.stderr or proc.stdout[:300])
            self.assertNotIn("Traceback", proc.stderr)
            if code != 2:
                return json.loads(proc.stdout)

    def test_rss_and_budget(self):
        r = self.evaluate(1)
        self.assertEqual(r["failed"], ["sensor"])
        self.assertEqual(r["lsb_uv"], 62.5)
        self.assertEqual(r["cases"]["sensor"]["dominant"], "source_r")
        self.assertEqual(r["cases"]["buffered"]["dominant"], "voltage")
        for case in r["cases"].values():
            terms = case["contributions"].values()
            self.assertAlmostEqual(sum(t["variance_fraction"] for t in terms), 1)
            self.assertAlmostEqual(math.sqrt(sum(t["rms_uv"]**2 for t in terms)), case["output_rms_uv"])
            self.assertLess(case["refinement_change_uv"], 1e-5)

    def test_white_noise_spice(self):
        self.cfg.update(current_corner_hz=0, voltage_corner_hz=0)
        del self.cfg["max_rms_lsb"]
        r = self.evaluate()
        self.assertEqual(r["sampled_status"], "unrated")
        text = subprocess.check_output(["ngspice", "-n", "-b", ROOT/"assets/noise.cir"], text=True)
        measured = float(re.search(r"onoise_total\s*=\s*(\S+)", text)[1])*1e6
        self.assertAlmostEqual(r["cases"]["sensor"]["output_rms_uv"], measured, delta=.002)

    def test_flat_gain_and_integrated_flicker(self):
        self.cfg.update(gbw_hz=1e16, cf_pf=0, output_r_ohm=0, band_hz=[1, 1000])
        self.cfg["sources"]["sensor"]["cs_pf"] = 0
        row = self.evaluate(density=1000)["cases"]["sensor"]
        expected = 5e-9*10*math.sqrt(999+100*math.log(1000))*1e6
        self.assertAlmostEqual(row["contributions"]["voltage"]["rms_uv"], expected, places=6)
        expected_current = 1e-12*9000*math.sqrt(999+50*math.log(1000))*1e6
        self.assertAlmostEqual(row["contributions"]["minus_current"]["rms_uv"], expected_current, places=6)
        self.assertAlmostEqual(row["signal_enbw_hz"], 999, delta=.0001)

    def test_refinement_crosses_limit(self):
        del self.cfg["max_rms_lsb"]
        coarse = self.evaluate(density=1)["cases"]["sensor"]["output_rms_lsb"]
        fine = self.evaluate(density=2)["cases"]["sensor"]["output_rms_lsb"]
        self.cfg["max_rms_lsb"] = (coarse+fine)/2
        self.assertEqual(self.evaluate(3, 2)["pending"], ["sensor"])

    def test_bad_data(self):
        for key, bad in [("band_hz", [0, 1]), ("adc_bits", 3.5), ("gbw_hz", 0),
                         ("plus_pa_sqrt_hz", -1), ("sources", {})]:
            old, self.cfg[key] = self.cfg[key], bad
            self.evaluate(2)
            self.cfg[key] = old
