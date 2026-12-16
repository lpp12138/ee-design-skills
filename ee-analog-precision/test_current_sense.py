import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent


class CurrentSenseTests(unittest.TestCase):
    def setUp(self):
        self.cfg = json.loads((ROOT/"assets/current_sense.json").read_text())

    def solve(self, code=1):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, "model.json")
            path.write_text(json.dumps(self.cfg))
            proc = subprocess.run([sys.executable, ROOT/"scripts/current_sense.py", path],
                                  cwd=tmp, capture_output=True, text=True)
            self.assertEqual(proc.returncode, code, proc.stderr or proc.stdout[:180])
            self.assertNotIn("Traceback", proc.stderr)
            if code != 2:
                return json.loads(proc.stdout)

    def test_pickup_and_candidate_limits(self):
        result = self.solve()
        self.assertEqual(result["recommended"], "kelvin")
        cases = result["installed"]["cases"]
        self.assertAlmostEqual(cases["hot"]["pickup_uv"], 240)
        self.assertAlmostEqual(cases["hot"]["worst_error_ma"], 221.0763334)
        self.assertAlmostEqual(cases["reverse"]["pickup_uv"], -240)
        self.assertLess(cases["reverse"]["error_ma"][1], 0)
        self.assertEqual(result["candidates"]["small"]["cases"]["zero"]["failed"], ["error_ma"])
        hot = result["candidates"]["large"]["cases"]["hot"]
        self.assertIsNone(hot["worst_error_ma"])
        self.assertEqual(set(hot["failed"]), {"loss_mw", "drop_mv", "amplifier_v"})
        self.cfg["installed"] = "kelvin"
        self.assertTrue(self.solve(0)["installed"]["passed"])

    def test_zero_independent_bounds(self):
        zero = self.solve()["installed"]["cases"]["zero"]
        expected = ((20e-6*50*1.001)+.3e-3+.1e-3+3.3/32768)/(.002*50)*1000
        self.assertAlmostEqual(zero["error_ma"][0], -expected)
        self.assertAlmostEqual(zero["error_ma"][1], expected)
        self.assertEqual(zero["max_loss_mw"], 0)

    def test_cm_and_amplifier_temperature(self):
        self.cfg["cases"]["hot"]["amplifier_c"] = 25
        row = self.solve()["installed"]["cases"]["hot"]
        self.assertAlmostEqual(row["total_offset_bound_uv"], 20+12*10**(-110/20)*1e6)
        self.assertEqual(row["gain_bound_pct"], .1)
        self.assertGreater(row["nominal"]["shunt_c"], 75)

    def test_no_feasible_solution(self):
        self.cfg["cases"]["light"]["common_v"] = 41
        result = self.solve()
        self.assertIsNone(result["recommended"])
        self.assertEqual(result["feasible"], 0)
        self.assertIn("common_v", result["installed"]["cases"]["light"]["failed"])

    def test_adc_clip_and_input_range(self):
        self.cfg["adc"]["input_v"] = [0, 2]
        self.cfg["amplifier"]["differential_mv"] = [-12, 12]
        hot = self.solve()["installed"]["cases"]["hot"]
        self.assertFalse(hot["linear"])
        self.assertEqual(set(hot["failed"]), {"adc_v", "differential_mv"})

    def test_thermal_limit_is_local(self):
        self.cfg["candidates"]["shared"]["shunt"] = {"theta_c_w": 1e6}
        result = self.solve()
        self.assertEqual(result["recommended"], "kelvin")
        self.assertIsNone(result["installed"]["peak_loss_mw"])
        self.assertEqual(result["installed"]["cases"]["hot"]["failed"], ["thermal"])

    def test_invalid_specs(self):
        for key, value in (("gain", 0), ("reference_error_mv", -1), ("output_v", [3, 1])):
            old = self.cfg["amplifier"][key]
            self.cfg["amplifier"][key] = value
            self.solve(2)
            self.cfg["amplifier"][key] = old
