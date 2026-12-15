import csv
import json
import math
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent
TRACE = ROOT / "assets/modes.csv"


class ModesTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)

    def trace(self, name, func, n=128, fs=12.8e6):
        path = self.base / name
        with path.open("w", newline="") as stream:
            writer = csv.writer(stream)
            writer.writerow(["time_s", "v1_v", "v2_v"])
            for i in range(n):
                writer.writerow([i/fs, *func(i)])
        return path

    def measure(self, *args, capture=TRACE, lo=150000, hi=5000000, code=0):
        cmd = ["uv", "run", ROOT / "scripts/modes.py", capture,
               "--lo", str(lo), "--hi", str(hi), *args]
        run = subprocess.run(cmd, cwd=self.base, text=True, capture_output=True)
        self.assertEqual(run.returncode, code, run.stderr or run.stdout)
        if code == 2:
            self.assertNotIn("Traceback", run.stderr)
            return run.stderr
        return json.loads(run.stdout)

    def test_rms_amplitude_and_window_bandwidth(self):
        for window, bins in (("rect", 1), ("hann", 1.5)):
            r = self.measure("--window", window, "--max-cm-dbuv", "55", "--max-dm-dbuv", "50", code=1)
            self.assertAlmostEqual(r["cm"]["hz"], 2.4e6)
            self.assertAlmostEqual(r["dm"]["hz"], .8e6)
            self.assertAlmostEqual(r["cm"]["peak_dbuv"], 60)
            self.assertAlmostEqual(r["dm"]["peak_dbuv"], 20*math.log10(200))
            self.assertAlmostEqual(r["cm"]["margin_db"], -5)
            self.assertAlmostEqual(r["enbw_hz"], bins*1e5)

    def test_same_frequency_quadrature_and_dc(self):
        def signal(i):
            angle = 2*math.pi*i*8/127
            cm, dm = .003*math.cos(angle), .004*math.sin(angle)
            return 1+cm+dm, 2+cm-dm
        capture = self.trace("odd.csv", signal, n=127, fs=12.7e6)
        r = self.measure(capture=capture, lo=8e5, hi=8e5)
        self.assertEqual(r["sampled_status"], "unrated")
        for key, mv in (("cm", 3), ("dm", 4)):
            self.assertAlmostEqual(r[key]["peak_dbuv"], 20*math.log10(mv*1000/math.sqrt(2)))
            self.assertAlmostEqual(r[key]["v1_dbuv"], r[key]["v2_dbuv"])

    def test_complex_correction(self):
        def drive(i):
            return .001*math.cos(2*math.pi*i/16)
        capture = self.trace("skew.csv", lambda i: (drive(i), 2*drive(i-2)))
        cal = self.trace("cal.csv", lambda i: (float(i == 0), 2*float(i == 2)))
        before = self.measure("--window", "rect", capture=capture)
        self.assertGreater(before["dm"]["peak_dbuv"], 40)
        r = self.measure("--window", "rect", "--calibration", cal, "--cal-min-dbuv", "40",
                         "--max-dm-dbuv", "10", capture=capture)
        self.assertAlmostEqual(r["cm"]["correction_db"], -20*math.log10(2))
        self.assertAlmostEqual(r["cm"]["correction_deg"], 45)
        self.assertAlmostEqual(r["cm"]["peak_dbuv"], 20*math.log10(1000/math.sqrt(2)))
        self.assertLess(r["dm"]["peak_dbuv"], -150)

    def test_partial_coverage_and_uncovered_bins(self):
        cal = self.trace("narrow.csv", lambda i: (.001*math.cos(2*math.pi*i/16),)*2)
        opts = ["--window", "rect", "--calibration", cal, "--cal-min-dbuv", "40"]
        r = self.measure(*opts, "--csv", "out.csv", code=3)
        self.assertTrue(r["incomplete"])
        self.assertEqual(r["analyzed_bins"], 1)
        with (self.base/"out.csv").open() as f:
            rows = list(csv.DictReader(f))
        self.assertEqual(len(rows), r["skipped_bins"]+1)
        self.assertEqual(rows[0]["status"], "uncalibrated")
        self.assertEqual(rows[0]["cm_dbuv"], "")
        self.assertTrue(self.measure(*opts, "--max-dm-dbuv", "40", code=1)["incomplete"])
        empty = self.measure(*opts, lo=1e6, code=3)
        self.assertIsNone(empty["cm"])
        self.assertIsNone(empty["dm"])

    def test_invalid_inputs(self):
        short = self.trace("short.csv", lambda i: (0, 0), n=32)
        self.assertIn("match", self.measure("--calibration", short, "--cal-min-dbuv", "10", code=2))
        broken = self.trace("broken.csv", lambda i: (0, 0))
        broken.write_text(broken.read_text().replace("0.0,0,0", "1,0,0", 1))
        self.assertIn("uniform", self.measure(capture=broken, code=2))
        self.assertIn("Nyquist", self.measure(hi=7e6, code=2))
        self.assertIn("separate", self.measure("--csv", TRACE, code=2))
