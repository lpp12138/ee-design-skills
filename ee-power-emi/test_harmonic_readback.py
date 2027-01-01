import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from scripts.harmonics import screen
from scripts.harmonic_readback import read_sweeps, review

ROOT = Path(__file__).resolve().parent
OBS = ROOT/"assets/harmonics-retest.csv"
SWEEP = ROOT/"assets/harmonics-sweep.csv"


class ReadbackTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)/"draft.csv"
        self.report = screen(OBS, 10, mix_order=3, padding=1000)
        self.sweep = read_sweeps(SWEEP, self.report["states"])

    def check(self):
        result = review(self.report, self.sweep, 250, 35, 500)
        return {p["track"]: p for p in result["proposals"]}

    def test_roundtrip(self):
        cmd = [sys.executable, ROOT/"scripts/harmonic_readback.py", OBS, SWEEP,
               "--max-order", "10", "--mix-order", "3", "--retest-padding-hz", "1000",
               "--max-step-hz", "250", "--threshold-dbuv", "35", "--error-hz", "500",
               "--draft", self.path]
        proc = subprocess.run(cmd, capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(len(json.loads(proc.stdout)["windows"]), 4)
        keys = ["Sum", "Beat", "IM3"]
        fitted = screen(self.path, 10, mix_order=3, joint_mix=keys, padding=1000)
        self.assertEqual(fitted["joint"]["status"], "unique")
        self.assertEqual(fitted["retest"]["windows"], [])
        reference = screen(ROOT/"assets/harmonics-mix.csv", 10, mix_order=3)
        self.assertEqual(fitted["tracks"], reference["tracks"])
        saved = self.path.read_bytes()
        self.assertEqual(subprocess.run(cmd, capture_output=True).returncode, 2)
        self.assertEqual(saved, self.path.read_bytes())

    def test_missing_alternate_span_blocks_proposal(self):
        f, y = self.sweep["C"]
        self.sweep["C"] = (f[13:], y[13:])
        p = self.check()["IM3"]
        self.assertEqual(p["status"], "review")
        self.assertIn("missing_span", p["issues"])
        self.assertEqual(len(p["matches"]), 1)

    def test_gap(self):
        f, y = self.sweep["C"]
        idx = f.index(29750)
        f.pop(idx)
        y.pop(idx)
        self.assertIn("coarse_step", self.check()["IM3"]["issues"])

    def test_multiple_and_flat(self):
        f, y = self.sweep["C"]
        y[f.index(20000)] = 35
        self.assertIn("multiple_peaks", self.check()["IM3"]["issues"])
        y[f.index(20250)] = 35
        self.assertIn("flat_peak", self.check()["IM3"]["issues"])

    def test_shared_peak_and_unresolved(self):
        targets = self.report["retest"]["windows"][1]["targets"]
        targets.append(dict(targets[0], track="other"))
        self.report["retest"]["unresolved"].append(dict(track="unknown", state="C"))
        p = self.check()
        self.assertEqual(p["other"]["issues"], ["shared_peak"])
        self.assertEqual(p["IM3"]["issues"], ["shared_peak"])
        self.assertEqual(p["unknown"]["issues"], ["no_candidate"])

    def test_edges_and_missing(self):
        f, y = self.sweep["C"]
        y[f.index(18500)] = 36
        self.assertIn("unbracketed", self.check()["IM3"]["issues"])
        y[f.index(18500)] = 20
        for i in range(len(y)):
            y[i] = 20
        self.assertEqual(self.check()["IM3"]["issues"], ["no_peak"])

    def test_invalid_sweeps(self):
        for rows in ("", "D,1,2", "C,2,3\nC,2,4", "C,2,3\nC,1,4", "C,-1,4", "C,1,inf"):
            self.path.write_text("state,hz,level_dbuv\n"+rows)
            with self.assertRaises(ValueError):
                read_sweeps(self.path, ["C"])
