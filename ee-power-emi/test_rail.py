import json
from pathlib import Path
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parent


class RailTests(unittest.TestCase):
    def rail(self, extra, code=0):
        cmd = [sys.executable, ROOT / "scripts/rail.py", ROOT / "assets/rail.csv",
               "--target-v", "3.3", "--start-s", "0"]
        p = subprocess.run(cmd+extra.split(), capture_output=True, text=True)
        self.assertEqual(p.returncode, code, p.stderr)
        if code != 2:
            return json.loads(p.stdout)

    def test_reentry(self):
        r = self.rail("--band-mv 20 --hold-s 4e-6 --max-settle-s 3e-6")
        self.assertEqual(r["settling_s"], 3e-6)
        self.assertEqual(r["undershoot_mv"], 80)
        self.assertEqual(r["overshoot_mv"], 40)
        self.assertEqual(r["max_at_s"], 2e-6)
        self.assertEqual(r["checks"]["settling_s"]["margin"], 0)

    def test_ripple(self):
        r = self.rail("--start-s 4e-6 --max-pkpk-mv 10")
        self.assertEqual(r["mean_v"], 3.3)
        self.assertEqual(r["pkpk_mv"], 10)
        self.assertEqual(r["ac_rms_mv"], 5)
        self.assertEqual(self.rail("--max-pkpk-mv 100", 1)["sampled_status"], "over")

    def test_short_record(self):
        r = self.rail("--end-s 4e-6 --band-mv 20 --hold-s 2e-6 --max-settle-s 5e-6", 3)
        self.assertIsNone(r["settling_s"])
        self.assertEqual(r["sampled_status"], "unconfirmed")

    def test_outside_at_deadline(self):
        r = self.rail("--end-s 2e-6 --band-mv 20 --hold-s 2e-6 --max-settle-s 2e-6", 1)
        self.assertIsNone(r["settling_s"])
        self.assertTrue(r["checks"]["settling_s"]["outside_at_or_after_deadline"])

    def test_invalid(self):
        for args in ("--band-mv 2", "--hold-s 0", "--end-s 1", "--target-v nan",
                     "--time-col missing", "--max-pkpk-mv -1"):
            self.rail(args, 2)
