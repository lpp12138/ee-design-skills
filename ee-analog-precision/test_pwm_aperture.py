import csv
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parent


class PWMApertureTests(unittest.TestCase):
    def setUp(self):
        self.cfg = json.loads((ROOT/"assets/pwm_sense.json").read_text())
        self.cfg.update(trigger_threshold_v=1.65, min_pulses=1)

    def execute(self, code, pulses, *, gap=None, spike=None):
        # Each active interval spans 150..1150 ns. A one-sample marker
        # crosses at the interpolated time between its baseline and peak.
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "config.json").write_text(json.dumps(self.cfg))
            with Path(tmp, "wave.csv").open("w", newline="") as stream:
                writer = csv.writer(stream)
                writer.writerow(["time_s", "pwm_v", "output_v", "reference_a", "trigger_v"])
                for i, markers in enumerate(pulses):
                    for offset in range(0, 1500, 100):
                        t = i*1500 + offset
                        if t == gap:
                            continue
                        high = (200 <= offset < 1200) == (self.cfg["active"] == "high")
                        writer.writerow([f"{t}e-9", 3.3 if high else 0, 1.77 if t == spike else 1.75,
                                         1, markers.get(offset, 0)])
            proc = subprocess.run([sys.executable, ROOT/"scripts/pwm_aperture.py", "wave.csv", "config.json"],
                                  cwd=tmp, text=True, capture_output=True)
        self.assertEqual(proc.returncode, code, proc.stderr or proc.stdout[:300])
        self.assertNotIn("Traceback", proc.stderr)
        if code != 2:
            return json.loads(proc.stdout)

    def test_subtick_trigger_on_low_active_pwm(self):
        self.cfg["active"] = "low"
        # 1.65 / 2.2 = 0.75. Trigger at 475 ns, earliest acquisition 455 ns.
        data = self.execute(0, [{500: 2.2}])
        self.assertEqual(data["min_margin_ns"], 305)
        self.assertEqual(data["sampled_status"], "within")

    def test_latency_and_jitter_at_exact_end(self):
        self.cfg["trigger_latency_ns"] = 80
        self.assertEqual(self.execute(0, [{900: 3.3}])["min_margin_ns"], 0)
        self.cfg["trigger_latency_ns"] = 81
        data = self.execute(1, [{900: 3.3}])
        self.assertEqual(data["min_margin_ns"], -1)
        self.assertEqual(data["failed_count"], 1)

    def test_missing_and_multiple_do_not_cancel(self):
        data = self.execute(1, [{}, {400: 3.3, 800: 3.3}, {500: 3.3}])
        self.assertEqual(data["pulse_count"], 3)
        self.assertEqual(data["missing_count"], 1)
        self.assertEqual(data["multiple_count"], 1)
        self.assertEqual(data["failed_count"], 0)
        self.assertFalse(data["incomplete"])

    def test_every_trigger_checked_for_analog_error(self):
        # The second trigger at 650 ns sees a 200 mA spike at 800 ns.
        data = self.execute(1, [{400: 3.3, 700: 3.3}], spike=800)
        self.assertEqual(data["multiple_count"], 1)
        self.assertEqual(data["failed_count"], 1)
        self.assertEqual(data["min_margin_ns"], -145)

    def test_gap_cannot_prove_missing_trigger(self):
        data = self.execute(3, [{500: 3.3}, {500: 3.3}], gap=500)
        self.assertTrue(data["incomplete"])
        self.assertEqual(data["missing_count"], 0)
        self.assertEqual(data["pulse_count"], 1)
        self.assertEqual(data["sampled_status"], "unconfirmed")

    def test_invalid_trigger_sample(self):
        self.execute(2, [{500: "nan"}])

    def test_marker_at_deassertion_is_outside(self):
        data = self.execute(1, [{500: 3.3, 1200: 3.3}])
        self.assertEqual(data["outside_ns"], [1150])
        self.assertEqual(data["multiple_count"], 0)
        self.assertEqual(data["failed_count"], 0)

    def test_marker_at_assertion_included(self):
        self.cfg["trigger_latency_ns"] = 20
        data = self.execute(0, [{200: 3.3}])
        self.assertEqual(data["min_margin_ns"], 0)
        self.assertEqual(data["trigger_count"], 1)
