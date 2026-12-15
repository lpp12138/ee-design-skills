import csv
import json
import math
from pathlib import Path
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parent
CONFIG = ROOT / "assets/weave.json"
PITCH = dict(zip("xy", json.loads(CONFIG.read_text())["cases"]["nominal"]["pitch_mm"]))
# Amplitude, phase, and fixture offset differ by axis and from the design assumptions.
PARAMETERS = {"x": (.043, 1.24, -.72), "y": (.095, -2.13, .31)}


def coupons(check_error=0., degenerate=None):
    for axis, (amplitude, phase, offset) in PARAMETERS.items():
        pitch = PITCH[axis]
        for i in range(12):
            split = "fit" if i < 8 else "check"
            length = 40 + 5*(i % 3)
            p = (i * .131 - .25) * pitch
            n = p + (.42 if i % 2 else .31) * pitch
            if split == "fit" and axis == "x":
                if degenerate == "same_position":
                    p, n = 0., pitch/2
                elif degenerate == "full_period":
                    n = p + pitch
            skew = offset + length * amplitude * (math.cos(math.tau*n/pitch + phase)
                                                  - math.cos(math.tau*p/pitch + phase))
            if axis == "y" and i == 10:
                skew -= check_error
            yield axis, split, length, p, n, skew


class WeaveFitTests(unittest.TestCase):
    def execute(self, rows, code):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, "measurements.csv")
            with path.open("w", newline="") as stream:
                writer = csv.writer(stream)
                writer.writerow(["axis", "split", "length_mm", "p_mm", "n_mm", "skew_ps"])
                writer.writerows(rows)
            proc = subprocess.run(["uv", "run", ROOT / "scripts/weave_fit.py", CONFIG, path,
                                   "--case", "nominal", "--max-error-ps", "0.1"],
                                  cwd=tmp, capture_output=True, text=True)
            self.assertEqual(proc.returncode, code, proc.stderr or proc.stdout[:500])
            return json.loads(proc.stdout)

    def assert_fit(self, data, error):
        for axis, (amplitude, _, offset) in PARAMETERS.items():
            fit = data["axes"][axis]
            self.assertAlmostEqual(fit["amplitude_ps_mm"], amplitude)
            self.assertAlmostEqual(fit["offset_ps"], offset)
            self.assertAlmostEqual(fit["max_check_error_ps"], error if axis == "y" else 0.)

    def test_recover_both_axes(self):
        data = self.execute(coupons(check_error=.03), 0)
        self.assertEqual(data["sampled_status"], "within")
        self.assert_fit(data, .03)

    def test_held_out_error_does_not_move_fit(self):
        data = self.execute(coupons(check_error=1.8), 1)
        self.assertEqual(data["sampled_status"], "over")
        self.assert_fit(data, 1.8)

    def test_repeated_positions_do_not_identify_phase(self):
        data = self.execute(coupons(degenerate="same_position"), 3)
        self.assertEqual(data["sampled_status"], "unconfirmed")

    def test_full_period_spacing_cancels_weave(self):
        data = self.execute(coupons(degenerate="full_period"), 3)
        self.assertEqual(data["sampled_status"], "unconfirmed")

    def test_projection_transfers_only_amplitude(self):
        data = self.execute(coupons(), 0)
        self.assertAlmostEqual(data["prediction"]["installed"]["worst_abs_ps"], .8+120*.095)
        self.assertEqual(data["prediction"]["sampled_status"], "over")
        self.assertIsNone(self.execute(coupons(check_error=.25), 1)["prediction"])

    def test_unchecked_axis(self):
        fit_only = [r for r in coupons() if r[:2] != ("y", "check")]
        data = self.execute(fit_only, 3)
        self.assertIsNone(data["prediction"])
        self.assertAlmostEqual(data["axes"]["y"]["amplitude_ps_mm"], .095)

    def test_holdout_cannot_see_modulation(self):
        rows = list(coupons())
        for k, (axis, split, length, p, n, skew) in enumerate(rows):
            if axis == "y" and split == "check":
                rows[k] = (axis, split, length, p, p+PITCH[axis], PARAMETERS[axis][2])
        data = self.execute(rows, 3)
        self.assertEqual(data["axes"]["y"]["sensitive_checks"], 0)
        self.assertIsNone(data["prediction"])

    def test_one_axis_missing_other_axis_fails(self):
        data = self.execute([r for r in coupons(check_error=.5) if r[0] == "y"], 1)
        self.assertTrue(data["incomplete"])
        self.assertEqual(data["sampled_status"], "over")
