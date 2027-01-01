import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from scripts.harmonic_readback import read_sweeps, review
from scripts.harmonic_receiver import Receiver, mismatch, profile
from scripts.harmonics import screen

ROOT = Path(__file__).resolve().parent
ASSETS = ROOT/"assets"
PROFILE = ASSETS/"harmonics-receiver.json"
OBS = ASSETS/"harmonics-retest.csv"
SETTINGS = ["peak", "300", "3dB", "10", "LISN-L", "OK"]


class ReceiverTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)/"draft.csv"

    def test_cli(self):
        cmd = [sys.executable, ROOT/"scripts/harmonic_readback.py", OBS, ASSETS/"harmonics-receiver.csv",
               "--max-order", "10", "--mix-order", "3", "--retest-padding-hz", "1000",
               "--max-step-hz", "250", "--threshold-dbuv", "35", "--error-hz", "500",
               "--receiver", PROFILE, "--draft", self.path]
        proc = subprocess.run(cmd, capture_output=True, text=True)
        self.assertEqual(proc.returncode, 1, proc.stderr)
        result = json.loads(proc.stdout)
        self.assertEqual(result["receiver"]["checked"], {"on": 52})
        self.assertEqual(result["receiver"]["mismatch_rows"], 2)
        self.assertEqual(result["windows"][0]["receiver_mismatches"][0]["fields"], ["dwell_ms"])
        self.assertEqual(result["windows"][2]["receiver_mismatches"][0]["fields"], ["filter", "status"])
        self.assertEqual([p["issues"] for p in result["proposals"]], [["receiver_on"], ["receiver_on"], []])
        self.assertEqual([t["id"] for t in screen(self.path, 10)["tracks"] if not t["missing_states"]], ["Sum"])

    def test_exact_decimal_settings(self):
        expected = profile(PROFILE)
        self.assertEqual(mismatch(expected, SETTINGS), [])
        self.assertEqual(mismatch(expected, ["peak", "3e2", "3dB", "11", "LISN-L", "OK"]), [])
        for invalid in ("", "NaN", "inf", "abc", "9.999999999999999999"):
            self.assertEqual(mismatch(expected, ["avg", "300.0000000000000001", "3dB", invalid, "N", "OK"]),
                             ["detector", "rbw_hz", "dwell_ms", "plane"])

    def test_background_roles_and_scope(self):
        receiver = Receiver(PROFILE)
        sweeps = read_sweeps(ASSETS/"harmonics-sweep.csv", ["C"])
        off = read_sweeps(ASSETS/"harmonics-off.csv", ["C"])
        for role, hz in (("before", 489500), ("after", 1530500), ("after", 490750)):
            receiver.record(role, "C", off["C"][0].index(hz), hz, SETTINGS[:-1]+["overload"], 20)
        plan = screen(OBS, 10, mix_order=3, padding=1000)
        result = review(plan, sweeps, 250, 35, 500, off, 500, 6, off, 3, receiver=receiver)
        self.assertEqual([p["issues"] for p in result["proposals"]],
                         [["receiver_before"], ["background_overlap"], ["receiver_after"]])
        self.assertEqual(result["windows"][2]["peaks"][0]["receiver_mismatches"][0]["hz"], 489500)

    def test_bracketing_neighbors(self):
        receiver = Receiver(PROFILE)
        sweep = ([10, 20, 30, 40], [1, 2, 3, 4])
        for i in (0, 3):
            receiver.record("on", "B", i, sweep[0][i], SETTINGS[:-1]+["bad"], i+2)
        self.assertEqual(len(receiver.inspect("on", "B", sweep, [20, 30], 10)), 2)
        self.assertFalse(receiver.inspect("on", "B", sweep, [20, 30], 9))
        self.assertFalse(receiver.inspect("on", "A", sweep, [20, 30], 10))

    def test_invalid_profiles_and_headers(self):
        for change in (dict(detector=""), dict(rbw_hz=True), dict(min_dwell_ms=0),
                       dict(status=None), dict(extra=3)):
            self.path.write_text(json.dumps(dict(json.loads(PROFILE.read_text()), **change)))
            with self.assertRaises(ValueError):
                profile(self.path)
        with self.assertRaises(ValueError):
            read_sweeps(ASSETS/"harmonics-sweep.csv", ["C"], receiver=Receiver(PROFILE))
        with self.assertRaises(ValueError):
            read_sweeps(ASSETS/"harmonics-receiver.csv", ["C"])
