import csv
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent
EXAMPLE = ROOT/"assets/pwm_sense.csv"
CONFIG = ROOT/"assets/pwm_sense.json"


class PWMValidationTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)

    def waveform(self, name, *, spike=False, gap=False, short=False):
        path = self.folder/name
        with EXAMPLE.open(newline="") as source, path.open("w", newline="") as target:
            reader = csv.reader(source)
            writer = csv.writer(target)
            writer.writerow(next(reader))
            for stamp, pwm, output, current in reader:
                ns = round(float(stamp)*1e9)
                if gap and ns == 13500:
                    continue
                # Different load and a small DC offset on the independent capture.
                reference = float(current)+.5
                measured = float(output)+.0501
                if short:
                    # A valid early window ending before the example's first allowed tick.
                    pwm = 3.3 if 1000 <= ns % 10000 < 1900 else 0
                    measured = 1.65+.1*reference
                writer.writerow([stamp, pwm, measured, reference])
                if spike and ns == 3500:
                    # First rising edge at 950 ns. The spike at +2600 ns lies inside
                    # the locked aperture even though the trigger itself is earlier.
                    writer.writerow(["3550e-9", pwm, measured+.03, reference])
        return path

    def execute(self, code, checks, selections=(EXAMPLE,)):
        args = [sys.executable, ROOT/"scripts/pwm_validate.py", CONFIG]
        for path in selections:
            args.extend(["--select", path])
        for path in checks:
            args.extend(["--check", path])
        proc = subprocess.run(args, cwd=self.folder, text=True, capture_output=True)
        self.assertEqual(proc.returncode, code, proc.stderr or proc.stdout[:300])
        self.assertNotIn("Traceback", proc.stderr)
        if code != 2:
            return json.loads(proc.stdout)

    def test_validates_locked_tick(self):
        data = self.execute(0, [self.waveform("good.csv")])
        self.assertEqual(data["locked_tick"], 256)
        self.assertEqual(data["validated_tick"], 256)
        self.assertEqual(data["failed_count"], 0)
        self.assertFalse(data["incomplete"])
        self.assertEqual(data["sampled_status"], "within")

    def test_failed_check_does_not_retune(self):
        good = self.waveform("good.csv")
        spike = self.waveform("spike.csv", spike=True)
        for order in ([good, spike], [spike, good]):
            data = self.execute(1, order)
            self.assertEqual(data["locked_tick"], 256)
            self.assertIsNone(data["validated_tick"])
            self.assertEqual(data["failed_count"], 1)
            self.assertEqual(data["sampled_status"], "over")

    def test_missing_check_samples(self):
        data = self.execute(3, [self.waveform("gap.csv", gap=True)])
        self.assertEqual(data["locked_tick"], 256)
        self.assertIsNone(data["validated_tick"])
        self.assertTrue(data["incomplete"])
        self.assertEqual(data["sampled_status"], "unconfirmed")

    def test_gap_and_known_violation(self):
        data = self.execute(1, [self.waveform("both.csv", spike=True, gap=True)])
        self.assertEqual(data["failed_count"], 1)
        self.assertTrue(data["incomplete"])
        self.assertIsNone(data["validated_tick"])

    def test_disjoint_selection(self):
        early = self.waveform("early.csv", short=True)
        data = self.execute(1, [self.waveform("check.csv")], [EXAMPLE, early])
        self.assertIsNone(data["locked_tick"])
        self.assertIsNone(data["validated_tick"])
        self.assertEqual(data["sampled_status"], "over")

    def test_reused_capture(self):
        self.execute(2, [EXAMPLE])

    def test_short_holdout(self):
        data = self.execute(1, [ROOT/"assets/pwm_holdout.csv"])
        self.assertEqual(data["checked_pulses"], 3)
        self.assertEqual(data["worst"]["pulse"], 2)
        self.assertEqual(data["min_margin_ns"], -80)
        self.assertIsNone(data["validated_tick"])

    def test_shared_tick_across_selections(self):
        data = self.execute(0, [self.waveform("check.csv")], [EXAMPLE, ROOT/"assets/pwm_holdout.csv"])
        self.assertEqual(data["selection_ticks"], [[128, 165], [205, 248]])
        self.assertEqual(data["validated_tick"], 226)

    def test_incomplete_selection(self):
        gap = self.waveform("gap.csv", gap=True)
        check = self.waveform("check.csv")
        data = self.execute(3, [check], [EXAMPLE, gap])
        self.assertIsNone(data["locked_tick"])
        self.assertEqual(data["checked_pulses"], 0)
        conflict = self.execute(1, [check], [EXAMPLE, gap, self.waveform("short.csv", short=True)])
        self.assertTrue(conflict["incomplete"])

    def test_no_in_band_interval(self):
        path = self.waveform("outside.csv")
        with path.open() as source:
            rows = list(csv.reader(source))
        for row in rows[1:]:
            row[2] = "5"
        with path.open("w", newline="") as out:
            csv.writer(out).writerows(rows)
        data = self.execute(1, [path])
        self.assertIsNone(data["min_margin_ns"])
        self.assertEqual(data["failed_count"], 3)
