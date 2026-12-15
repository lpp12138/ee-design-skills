import csv
import json
import math
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent
HEADER = "case,branch,count,r_mohm,l_nh,c_uf\n"


class PulseTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)

    def simulate(self, rows=None, code=0, **options):
        source = ROOT / "assets/pdn.csv"
        if rows:
            source = self.base / "input.csv"
            source.write_text(HEADER + rows)
        args = dict(rail_v=3.3, step_a=0.1, rise_ns=10, hold_us=1, fall_ns=10,
                    observe_us=2, droop_mv=50, overshoot_mv=50, max_step_ns=1)
        args.update(options)
        cmd = [sys.executable, ROOT / "scripts/pulse.py", source]
        for key, value in args.items():
            cmd.extend(["--" + key.replace("_", "-"), str(value)])
        proc = subprocess.run(cmd, cwd=self.base, capture_output=True, text=True)
        self.assertEqual(proc.returncode, code, proc.stderr or proc.stdout)
        return json.loads(proc.stdout) if code != 2 else proc.stderr

    def test_feed_analytic(self):
        # For two identical parallel feeds, dv = -(R*i + L*di/dt)/2.
        row = self.simulate("rl,feed,2,20,1,\n")["cases"]["rl"]
        offset = 0.1 * 20 / 4
        swing = math.hypot(offset, 1000 * 0.1 * math.pi / (4 * 10))
        self.assertAlmostEqual(row["droop_mv"], offset + swing, delta=0.01)
        self.assertAlmostEqual(row["overshoot_mv"], swing - offset, delta=0.01)
        self.assertAlmostEqual(row["peak_current_a"], 0.1)
        self.assertEqual(list(self.base.iterdir()), [self.base / "input.csv"])

    def test_independent_limits(self):
        droop = self.simulate(code=1, droop_mv=9)
        self.assertEqual(droop["cases"]["nominal"]["status"], "within")
        biased = droop["cases"]["biased"]
        self.assertEqual(biased["status"], "over")
        self.assertLess(biased["droop_at_s"], droop["release_s"])
        self.assertGreater(biased["overshoot_at_s"], droop["release_s"])
        self.assertAlmostEqual(biased["margin_mv"], 9 - biased["droop_mv"])
        peak = self.simulate(code=1, overshoot_mv=8)["cases"]["biased"]
        self.assertAlmostEqual(peak["margin_mv"], 8 - peak["overshoot_mv"])

    def test_parallel_capacitors(self):
        report = self.simulate("pair,feed,1,10,1,\npair,cap,2,50,0,1\n"
                               "single,feed,1,10,1,\nsingle,cap,1,25,0,2\n")
        for key in ("droop_mv", "overshoot_mv"):
            self.assertAlmostEqual(report["cases"]["pair"][key],
                                   report["cases"]["single"][key], delta=0.001)

    def test_missing_feed_and_unresolved(self):
        missing = "open,cap,1,30,1,22\n"
        self.assertTrue(self.simulate(missing, 3)["incomplete"])
        combined = self.simulate(missing+"short,feed,1,100,0,\n", 1, droop_mv=5)
        self.assertTrue(combined["incomplete"])
        self.assertEqual(combined["cases"]["short"]["status"], "over")
        self.assertTrue(self.simulate(code=3, tolerance_mv=1e-12)["incomplete"])

    def test_export_and_scope_comparison(self):
        report = self.simulate(export_dir="traces")
        sample = report["cases"]["biased"]
        prefix = self.base / sample["export_prefix"]
        self.assertIn("Vsense", prefix.with_suffix(".cir").read_text())
        with prefix.with_suffix(".csv").open() as stream:
            data = list(csv.DictReader(stream))
        self.assertEqual(len(data), sample["samples"])
        self.assertAlmostEqual(max(float(r["delta_current_a"]) for r in data), 0.1)
        scope = json.loads(subprocess.check_output([
            sys.executable, ROOT / "scripts/rail.py", prefix.with_suffix(".csv"), "--target-v", "3.3"]))
        self.assertAlmostEqual(scope["undershoot_mv"], sample["loading"]["droop_mv"])
        self.assertAlmostEqual(scope["overshoot_mv"], sample["unloading"]["overshoot_mv"])
