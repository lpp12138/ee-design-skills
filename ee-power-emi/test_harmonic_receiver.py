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

    def test_band_cli(self):
        cmd = [sys.executable, ROOT/"scripts/harmonic_readback.py", OBS, ASSETS/"harmonics-bands.csv",
               "--max-order", "10", "--mix-order", "3", "--retest-padding-hz", "1000",
               "--max-step-hz", "250", "--threshold-dbuv", "35", "--error-hz", "500",
               "--receiver", ASSETS/"harmonics-bands.json", "--draft", self.path]
        proc = subprocess.run(cmd, capture_output=True, text=True)
        self.assertEqual(proc.returncode, 1, proc.stderr)
        result = json.loads(proc.stdout)
        bands = result["receiver"]["expected"]["bands"]
        self.assertEqual([b["checked"]["on"] for b in bands], [26, 26])
        self.assertEqual(result["receiver"]["mismatch_rows"], 1)
        issue = result["windows"][2]["receiver_mismatches"][0]
        self.assertEqual(issue["band"], 1)
        self.assertEqual(issue["fields"], ["rbw_hz", "filter", "dwell_ms"])
        self.assertEqual([t["id"] for t in screen(self.path, 10)["tracks"] if t["missing_states"]], ["Beat"])

    def test_band_endpoints_and_switch(self):
        from fractions import Fraction
        receiver = Receiver(ASSETS/"harmonics-bands.json")
        self.assertEqual(receiver.band_index(10000), 0)
        self.assertEqual(receiver.band_index(Fraction("99999.9999999999999999")), 0)
        self.assertEqual(receiver.band_index(100000), 1)
        self.assertIsNone(receiver.band_index(2000000))
        sweep = ([99999, 100000, 100001], [10, 20, 10])
        for i, f in enumerate(sweep[0]):
            settings = SETTINGS if not i else ["peak", "1000", "6dB", "20", "LISN-L", "OK"]
            receiver.record("on", "C", i, f, settings, i+2)
        self.assertEqual(receiver.summary()["mismatch_rows"], 0)
        errors = receiver.inspect("on", "C", sweep, (100000, 100000), 1)
        self.assertEqual(errors[0]["fields"], ["band_transition"])
        self.assertFalse(receiver.inspect("before", "C", sweep, (100000, 100000), 1))
        self.assertEqual(receiver.inspect("after", "C", sweep, (99999, 100000), 1)[0]["bands"], [0, 1])

    def test_band_gap(self):
        config = json.loads((ASSETS/"harmonics-bands.json").read_text())
        config["bands"][0]["stop_hz"] = 90000
        self.path.write_text(json.dumps(config))
        receiver = Receiver(self.path)
        receiver.record("before", "C", 0, 95000, SETTINGS, 2)
        self.assertEqual(receiver.failed["before", "C"][0]["fields"], ["outside_bands"])
        self.assertIsNone(receiver.band_index(90000))

    def test_invalid_bands(self):
        config = json.loads((ASSETS/"harmonics-bands.json").read_text())
        a, b = config["bands"]
        for bands in ([], [b, a], [a, a], [dict(a, start_hz=-1)], [dict(a, stop_hz=True)],
                      [dict(a, stop_hz=10000)], [dict(a, settings={})], [dict(b, other=1)],
                      [a, dict(b, start_hz=99999)], [dict(a, stop_hz=float("inf"))]):
            self.path.write_text(json.dumps({"bands": bands}))
            with self.subTest(bands=bands), self.assertRaises(ValueError):
                profile(self.path)
