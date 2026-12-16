import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent
ASSETS = ROOT/"assets"


class PWMTests(unittest.TestCase):
    def setUp(self):
        self.cfg = json.loads((ASSETS/"pwm_sense.json").read_text())
        self.trace = (ASSETS/"pwm_sense.csv").read_text()

    def execute(self, code):
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "wave.csv").write_text(self.trace)
            Path(tmp, "model.json").write_text(json.dumps(self.cfg))
            result = subprocess.run([sys.executable, ROOT/"scripts/pwm_sense.py", "wave.csv", "model.json"],
                                    cwd=tmp, text=True, capture_output=True)
            self.assertEqual(result.returncode, code, result.stderr or result.stdout[:200])
            self.assertNotIn("Traceback", result.stderr)
            if code != 2:
                return json.loads(result.stdout)

    def test_split_and_replay(self):
        result = self.execute(1)
        self.assertEqual(result["common_ticks"], [[128, 165], [205, 308]])
        self.assertEqual(result["tick_count"], 142)
        self.assertEqual(result["failed_pulses"], [1, 2, 3])
        self.cfg["installed_tick"] = result["recommended_tick"]
        self.assertEqual(self.execute(0)["installed_delay_ns"], 2560)
        self.cfg["installed_tick"] = 185
        self.assertEqual(self.execute(1)["failed_pulses"], [2])

    def test_latency(self):
        self.cfg.update(installed_tick=120, trigger_latency_ns=100)
        data = self.execute(0)
        self.assertEqual(data["common_ticks"], [[118, 155], [195, 298]])
        self.assertEqual(data["installed_acquisition_ns"], 1300)
        self.cfg["trigger_latency_ns"] = 4000
        self.assertIsNone(self.execute(1)["recommended_tick"])

    def test_low_active_and_truncated_ends(self):
        self.cfg.update(active="low", min_pulses=2, installed_tick=200)
        data = self.execute(0)
        self.assertTrue(data["leading_partial"])
        self.assertTrue(data["trailing_partial"])
        self.assertEqual(data["pulse_count"], 2)

    def test_capture_gap(self):
        self.trace = "\n".join(line for line in self.trace.splitlines() if not line.startswith("12900e-9,"))
        self.cfg.update(installed_tick=256, min_pulses=2)
        data = self.execute(3)
        self.assertEqual(data["discarded_pulses"], 1)
        self.assertEqual(data["gap_count"], 1)
        self.assertIsNone(data["recommended_tick"])
        self.cfg.update(installed_tick=100)
        self.assertTrue(self.execute(1)["incomplete"])

    def test_output_rail_and_no_window(self):
        self.cfg["output_range_v"] = [0, .8]
        data = self.execute(1)
        self.assertEqual(data["tick_count"], 0)
        self.assertIsNone(data["recommended_tick"])

    def test_decimal_epoch_boundaries(self):
        self.trace = "time_s,pwm_v,output_v,reference_a\n" + "".join(
            f"1700000000.{t:09d},{v},1.65,0\n" for t, v in [(0,0),(100,3.3),(200,3.3),(300,3.3),(400,0)])
        self.cfg.update(min_pulses=1, installed_tick=2)
        data = self.execute(0)
        self.assertEqual(data["common_ticks"], [[2, 8]])
        self.cfg["installed_tick"] = 8
        self.execute(0)
        self.cfg["installed_tick"] = 9
        self.execute(1)

    def test_missing_evidence_and_bad_inputs(self):
        self.cfg["threshold_v"] = 4
        self.assertEqual(self.execute(3)["pulse_count"], 0)
        self.cfg["tick_ns"] = 0
        self.execute(2)
        self.cfg["tick_ns"] = 10
        self.trace = self.trace.replace("100e-9,", "0e-9,", 1)
        self.execute(2)
