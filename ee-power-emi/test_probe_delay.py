import csv
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent


class ProbeDelayTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name)
        self.cfg = dict(file="trace.csv", max_gap_ns=.26, max_residual_ns=.15,
                        edges=[[(start+x)*1e-9 for x in (1, 5, 19, 22)] for start in (0, 24)])

    def solve(self, code=0, *, delays=(.625, .625, .625), width=5, invert=False,
              gap=False, ringing=False):
        with (self.base/"trace.csv").open("w", newline="") as stream:
            writer = csv.writer(stream)
            writer.writerow(["time_s", "vds_v", "id_a"])
            for j in range(289):
                t = j/4
                if gap and t == 12:
                    continue
                # 24 ns per edge, alternating directions. Clipping preserves linear
                # interpolation at 20, 50 and 80 percent even at fractional delays.
                edge = min(2, int(t//24))
                offset = t-24*edge-12
                v = max(0, min(1, .5+offset/5))
                i = max(0, min(1, .5+(offset-delays[edge])/width))
                if ringing and t == 13.25:
                    i = .25
                if edge == 1:
                    v, i = 1-v, 1-i
                writer.writerow([f"{t}e-9", 1+8*v, .2+(-2 if invert else 2)*i])
        config = self.base/"config.json"
        config.write_text(json.dumps(self.cfg))
        proc = subprocess.run([sys.executable, ROOT/"scripts/probe_delay.py", config],
                              cwd=self.base, text=True, capture_output=True)
        self.assertEqual(proc.returncode, code, proc.stderr or proc.stdout[:300])
        self.assertNotIn("Traceback", proc.stderr)
        if code != 2:
            return json.loads(proc.stdout)

    def test_fixture_and_reversed_current_probe(self):
        self.cfg["fixture_lag_ns"] = .25
        data = self.solve(invert=True)
        self.assertAlmostEqual(data["current_lag_ns"], .375)
        self.assertAlmostEqual(data["max_abs_residual_ns"], 0)
        self.assertFalse(data["incomplete"])
        self.assertEqual(data["sampled_status"], "within")

    def test_leading_current_and_asymmetric_delays(self):
        data = self.solve(delays=(-.75, -.5, -.75))
        self.assertAlmostEqual(data["current_lag_ns"], -.625)
        self.assertAlmostEqual(data["max_abs_residual_ns"], .125)

    def test_median_over_individual_edges(self):
        self.cfg["edges"].append([49e-9, 53e-9, 67e-9, 70e-9])
        self.cfg["max_residual_ns"] = .6
        data = self.solve(delays=(.5, 1, .625))
        self.assertAlmostEqual(data["current_lag_ns"], .625)
        self.assertAlmostEqual(data["max_abs_residual_ns"], .375)

    def test_same_midpoint_but_different_slew(self):
        # A 2 ns wider ramp changes both outer crossings by 0.3 * 2 ns.
        data = self.solve(1, width=7)
        self.assertAlmostEqual(data["max_abs_residual_ns"], .6)
        self.assertEqual(data["sampled_status"], "over")

    def test_only_rising_edges(self):
        self.cfg["edges"][1] = [49e-9, 53e-9, 67e-9, 70e-9]
        data = self.solve(3)
        self.assertTrue(data["incomplete"])
        self.assertIsNone(data["current_lag_ns"])

    def test_gap_or_repeated_crossing(self):
        for condition in ("gap", "ringing"):
            with self.subTest(condition=condition):
                data = self.solve(3, **{condition: True})
                self.assertTrue(data["incomplete"])
                self.assertIsNone(data["current_lag_ns"])

    def test_unordered_windows(self):
        self.cfg["edges"][0] = [1e-9, 19e-9, 5e-9, 22e-9]
        self.solve(2)
