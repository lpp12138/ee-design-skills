import csv
import json
import math
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parent


class PWMSenseSpiceTests(unittest.TestCase):
    def test_rc_recovery_window(self):
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run(["ngspice", "-n", "-b", ROOT/"assets/pwm_sense.cir"],
                           cwd=tmp, check=True, capture_output=True)
            rows = [tuple(map(float, line.split())) for line in
                    Path(tmp, "pwm_sense.dat").read_text().splitlines()]
            self.assertAlmostEqual(max(v for _, _, v, _ in rows), 1.95, delta=.0002)
            self.assertAlmostEqual(min(v for _, _, v, _ in rows), 1.75, delta=.0002)
            with Path(tmp, "trace.csv").open("w", newline="") as f:
                writer = csv.writer(f)
                writer.writerow(["time_s", "pwm_v", "output_v", "reference_a"])
                writer.writerows(rows)
            cfg = dict(threshold_v=1.65, active="high", zero_v=1.65, v_per_a=.1,
                       output_range_v=[.1, 3.2], max_error_ma=50, acquisition_ns=200,
                       jitter_ns=20, tick_ns=10, installed_tick=100, max_gap_ns=20,
                       min_pulses=2)
            Path(tmp, "config.json").write_text(json.dumps(cfg))
            result = subprocess.run([sys.executable, ROOT/"scripts/pwm_sense.py",
                                     "trace.csv", "config.json"], cwd=tmp, text=True, capture_output=True)
            self.assertEqual(result.returncode, 1, result.stderr)
            # Error budget 50 mA * 0.1 V/A = 5 mV. A 1 ns ramp changes the
            # ideal step settling time by less than the slack to either tick.
            first = math.ceil((400*math.log(100/5)+20)/10)
            last = math.floor((5001-200-20)/10)
            self.assertEqual(json.loads(result.stdout)["common_ticks"], [[first, last]])
