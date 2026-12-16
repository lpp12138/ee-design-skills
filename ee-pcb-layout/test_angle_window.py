import json
import math
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parent


def straight_pair(degrees):
    # A half-pitch transverse shift between two 30 mm horizontal tracks.
    theta = math.radians(degrees - .35)
    turns = math.pi * 30 * math.sin(theta) / .5
    spread = abs(math.sin(turns) / turns) if turns else 1.
    separation = abs(math.sin(math.pi * .25 * math.cos(theta) / .5))
    return .2 + 2 * 30 * .08 * spread * separation


class AngleWindowTests(unittest.TestCase):
    def setUp(self):
        self.cfg = dict(positive_mm=[[0, 0], [30, 0]],
                        negative_mm=[[0, .25], [30, .25]],
                        installed_deg=0, fixed_n_minus_p_ps=-.2, limit_ps=4.8,
                        reserve_ps=.1, angle_tolerance_deg=1,
                        angle_precision_ps=.001, angle_max_samples=2049,
                        cases={"fabric": dict(axis_deg=.35, base_ps_mm=6, pitch_mm=[1, .5],
                                              amplitude_ps_mm=[0, .08])})

    def execute(self, code):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, "case.json")
            path.write_text(json.dumps(self.cfg))
            result = subprocess.run([sys.executable, ROOT/"scripts/weave.py", path],
                                    cwd=tmp, text=True, capture_output=True)
            self.assertEqual(result.returncode, code, result.stderr or result.stdout[:300])
            self.assertNotIn("Traceback", result.stderr)
            if code != 2:
                return json.loads(result.stdout)

    def test_interior_peak(self):
        # Nominal and both ends clear the budget. The true peak is near +0.35°.
        self.assertLess(max(map(straight_pair, (-1, 0, 1))), 4.7)
        peak = max(straight_pair(i/10000) for i in range(-10000, 10001))
        row = self.execute(1)["installed"]
        window = row["window"]
        self.assertLessEqual(window["lower_ps"], peak+1e-10)
        self.assertGreaterEqual(window["upper_ps"], peak-1e-10)
        self.assertAlmostEqual(window["gap_ps"], window["upper_ps"]-window["lower_ps"])
        self.assertLessEqual(window["gap_ps"], self.cfg["angle_precision_ps"])
        self.assertAlmostEqual(window["witness_deg"], .35, delta=.02)
        self.assertAlmostEqual(window["lower_ps"], straight_pair(window["witness_deg"]))
        self.assertAlmostEqual(row["margin_ps"], 4.7-window["upper_ps"])

    def test_coarse_search_cannot_claim_pass(self):
        self.cfg["angle_max_samples"] = 3
        data = self.execute(3)
        self.assertEqual(data["sampled_status"], "unconfirmed")
        window = data["installed"]["window"]
        self.assertEqual(window["samples"], 3)
        self.assertLess(window["lower_ps"], 4.7)
        self.assertGreater(window["upper_ps"], 4.7)
        self.assertEqual(data["feasible"], 0)

    def test_candidate_windows(self):
        self.cfg.update(installed_deg=9, candidate_deg=[0, 15])
        data = self.execute(0)
        self.assertEqual(data["feasible"], 2)
        for row in data["candidates"]:
            center = row["angle_deg"]
            window = row["window"]
            self.assertLessEqual(abs(window["witness_deg"]-center), 1)
            peak = max(straight_pair(center+i/5000) for i in range(-5000, 5001))
            self.assertGreaterEqual(window["upper_ps"]+1e-10, peak)
            self.assertAlmostEqual(straight_pair(window["witness_deg"]), window["lower_ps"])

    def test_invalid_options(self):
        for key, value in (("angle_tolerance_deg", -.1), ("angle_precision_ps", 0),
                           ("angle_max_samples", 2), ("angle_max_samples", 4.5)):
            with self.subTest(key=key):
                saved = self.cfg[key]
                self.cfg[key] = value
                self.execute(2)
                self.cfg[key] = saved

    def test_unconfirmed_has_margin_bounds_only(self):
        self.cfg["angle_max_samples"] = 3
        data = self.execute(3)["installed"]
        self.assertIsNone(data["margin_ps"])
        self.assertLess(data["window"]["margin_lower_ps"], 0)
        self.assertGreater(data["window"]["margin_upper_ps"], 0)

    def test_zero_amplitude_has_exact_bound(self):
        self.cfg["cases"]["fabric"]["amplitude_ps_mm"] = [0, 0]
        data = self.execute(0)["installed"]
        self.assertEqual(data["window"]["samples"], 3)
        self.assertEqual(data["window"]["gap_ps"], 0)
