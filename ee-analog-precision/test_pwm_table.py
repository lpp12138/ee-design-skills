import csv
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parent


class PWMTableTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.config = self.folder/"config.json"
        cfg = json.loads((ROOT/"assets/pwm_sense.json").read_text())
        cfg.update(command_edges_ticks=[100, 300, 600], min_per_bin=1, min_pulses=1)
        self.config.write_text(json.dumps(cfg))
        self.train = self.trace("train.csv", [(299, 310), (300, 280)])

    def trace(self, name, pulses, *, change=False):
        path = self.folder/name
        with path.open("w", newline="") as out:
            writer = csv.writer(out)
            writer.writerow(["time_s", "pwm_v", "output_v", "reference_a", "command_ticks"])
            for i, (command, width) in enumerate(pulses):
                # The reference and CSA output agree over the entire pulse.
                # Inactive rows carry a zero command that must not set the bin.
                for tick in range(0, 700, 10):
                    high = 20 <= tick < 20+width
                    value = command if high else 0
                    if change and tick == 30:
                        value += 1
                    writer.writerow([f"{(700*i+tick)*10}e-9", 3.3 if high else 0, 1.75, 1, value])
        return path

    def execute(self, code, checks, selections=None):
        args = [sys.executable, ROOT/"scripts/pwm_table.py", self.config]
        for path in selections or [self.train]:
            args.extend(["--select", path])
        for path in checks:
            args.extend(["--check", path])
        proc = subprocess.run(args, cwd=self.folder, text=True, capture_output=True)
        self.assertEqual(proc.returncode, code, proc.stderr or proc.stdout[:300])
        self.assertNotIn("Traceback", proc.stderr)
        if code != 2:
            return json.loads(proc.stdout)

    def test_command_not_measured_width_selects_bin(self):
        # Both measured widths cross the 300-tick boundary in the opposite
        # direction. A width W permits ticks [2, W-22], midpoint W/2-10.
        data = self.execute(0, [self.trace("check.csv", [(300, 310), (299, 280)])])
        self.assertEqual(data["validated_table"], [145, 130])
        self.assertEqual(data["rows"][0]["select_commands"], [299])
        self.assertEqual(data["rows"][1]["check_commands"], [300])
        self.assertEqual([r["min_margin_ns"] for r in data["rows"]], [1130, 1280])

    def test_pool_records_and_include_lower_edge(self):
        extra = self.trace("extra.csv", [(100, 100), (599, 500)])
        a = self.trace("a.csv", [(150, 150)])
        b = self.trace("b.csv", [(400, 400)])
        data = self.execute(0, [a, b], [extra, self.train])
        self.assertEqual(data["validated_table"], [40, 130])
        for row in data["rows"]:
            self.assertEqual(row["selected_pulses"], 2)
            self.assertEqual(row["checked_pulses"], 1)

    def test_failure_does_not_retune(self):
        data = self.execute(1, [self.trace("short.csv", [(299, 160), (300, 300)])])
        first, second = data["rows"]
        self.assertIsNone(data["validated_table"])
        self.assertEqual(first["locked_tick"], 145)
        self.assertIsNone(first["validated_tick"])
        self.assertEqual(first["failed_count"], 1)
        self.assertEqual(first["min_margin_ns"], -70)
        self.assertEqual(second["validated_tick"], 130)

    def test_missing_holdout_bin(self):
        data = self.execute(3, [self.trace("one.csv", [(250, 250), (200, 200)])])
        self.assertIsNone(data["validated_table"])
        self.assertEqual(data["rows"][1]["checked_pulses"], 0)
        self.assertEqual(data["rows"][1]["sampled_status"], "unconfirmed")

    def test_missing_selection_bin(self):
        train = self.trace("one.csv", [(300, 300)])
        data = self.execute(3, [self.train], [train])
        self.assertIsNone(data["validated_table"])
        self.assertIsNone(data["rows"][0]["locked_tick"])

    def test_outside_command_range(self):
        for command in (99, 600, 299.5):
            with self.subTest(command=command):
                self.execute(2, [self.trace("invalid.csv", [(command, 300)])])

    def test_command_change_inside_bin(self):
        self.execute(2, [self.trace("change.csv", [(200, 200), (300, 300)], change=True)])
