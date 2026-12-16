import csv
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parent


class PWMTriggerTests(unittest.TestCase):
    def execute(self, code, events, *, validated=True):
        with tempfile.TemporaryDirectory() as tmp:
            table = Path(tmp)/"table.json"
            trace = Path(tmp)/"events.csv"
            table.write_text(json.dumps({
                "validated_table": [111, 296] if validated else None,
                "rows": [{"start": 150, "stop": 300}, {"start": 300, "stop": 501}],
            }))
            with trace.open("w", newline="") as out:
                writer = csv.writer(out)
                writer.writerow(["cycle", "command_ticks", "trigger_tick"])
                writer.writerows(events)
            proc = subprocess.run([sys.executable, ROOT/"scripts/pwm_trigger.py", table,
                                   trace, "--tolerance-ticks", "0.5"],
                                  cwd=tmp, text=True, capture_output=True)
        self.assertEqual(proc.returncode, code, proc.stderr or proc.stdout[:300])
        self.assertNotIn("Traceback", proc.stderr)
        if code != 2:
            return json.loads(proc.stdout)

    def test_tolerance_endpoints_both_directions(self):
        data = self.execute(0, [(7, 299, 110.5), (8, 300, 296.5), (9, 299, 111)])
        self.assertEqual(data["sampled_status"], "within")
        self.assertEqual(data["required_directions"], 2)
        self.assertEqual(data["covered_directions"], 2)
        self.assertEqual(data["failed_count"], 0)
        self.assertFalse(data["incomplete"])

    def test_previous_match_distinct_from_other_timing_errors(self):
        data = self.execute(1, [(1, 299, 111), (2, 300, 111.25), (3, 299, 296),
                                (4, 299, 111.5001)])
        self.assertEqual(data["sampled_status"], "over")
        self.assertEqual(data["failed_count"], 3)
        self.assertEqual(data["previous_match_count"], 2)

    def test_crossing_far_from_edge_does_not_cover_reverse(self):
        data = self.execute(3, [(1, 299, 111), (2, 300, 296), (3, 298, 111)])
        self.assertEqual(data["covered_directions"], 1)
        self.assertTrue(data["incomplete"])

    def test_no_inference_across_gap(self):
        data = self.execute(3, [(1, 299, 111), (3, 300, 296), (4, 299, 111)])
        self.assertEqual(data["covered_directions"], 1)
        self.assertTrue(data["incomplete"])
        wrong = self.execute(1, [(1, 299, 111), (3, 300, 111), (4, 299, 111)])
        self.assertEqual(wrong["previous_match_count"], 0)
        self.assertTrue(wrong["incomplete"])

    def test_missing_measurement_or_table(self):
        events = [(0, 299, 111), (1, 300, 296), (2, 299, 111)]
        missing = self.execute(3, events + [(3, 299, "")])
        self.assertTrue(missing["incomplete"])
        self.assertEqual(missing["failed_count"], 0)
        self.assertTrue(self.execute(3, events, validated=False)["incomplete"])

    def test_invalid_event(self):
        for event in [(1, 299, 111), (2, 300.5, 296), (2, 501, 296),
                      (2, 300, -1), (2, 300, "nan")]:
            with self.subTest(event=event):
                self.execute(2, [(1, 299, 111), event])
