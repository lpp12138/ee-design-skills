import csv
import json
import math
from pathlib import Path
import random
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent


class RingingTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.plan = json.loads((ROOT/"assets/ringing.json").read_text())

    def run_plan(self, code=0):
        path = self.base/"plan.json"
        path.write_text(json.dumps(self.plan))
        proc = subprocess.run(["uv", "run", ROOT/"scripts/ringing.py", path, "--export", "out.cir"],
                              cwd=self.base, text=True, capture_output=True)
        self.assertEqual(proc.returncode, code, proc.stderr or proc.stdout[:500])
        self.assertNotIn("Traceback", proc.stderr)
        self.assertEqual((self.base/"out.cir").exists(), code in (0, 1))
        if code != 2:
            return json.loads(proc.stdout)

    def synthetic(self, second=False, different=False):
        rng = random.Random(517)
        with (self.base/"ringing.csv").open("w", newline="") as stream:
            writer = csv.writer(stream)
            writer.writerow(["time_s", "base_v", "plus100_v", "plus300_v"])
            for i in range(221):
                t = (i*.5+rng.uniform(-.04, .04))*1e-9
                row = [t]
                for cap in (100, 200, 400):
                    alpha = 3e7 if different and cap == 200 else 2e7
                    omega = math.sqrt(1/(25e-9*cap*1e-12)-alpha**2)
                    v = 3-1.8*math.exp(-alpha*t)*math.sin(omega*t+.3)+rng.gauss(0, .002)
                    if second and cap == 100:
                        v += .3*math.sin(2*math.pi*80e6*t)
                    row.append(v)
                writer.writerow(row)

    def test_saved_trace_against_fresh_ngspice(self):
        subprocess.run(["ngspice", "-n", "-b", ROOT/"assets/ringing.cir"], cwd=self.base,
                       check=True, capture_output=True)
        data = (self.base/"ringing.dat").read_text().splitlines()
        with (ROOT/"assets/ringing.csv").open() as f:
            saved = list(csv.reader(f))[1:]
        self.assertEqual(len(data), len(saved))
        for a, b in zip(data, saved):
            fields = a.split()
            self.assertAlmostEqual(float(fields[0]), float(b[0]), delta=1e-15)
            for x, y in zip(fields[1:], b[1:]):
                self.assertAlmostEqual(float(x), float(y), delta=.003)
        (self.base/"ringing.csv").write_bytes((ROOT/"assets/ringing.csv").read_bytes())
        result = self.run_plan()
        self.assertAlmostEqual(result["model"]["loop_nh"], 25.33, delta=.005)
        self.assertAlmostEqual(result["model"]["node_pf"], 90, delta=.01)
        self.assertAlmostEqual(result["inferred_loop_ohm"], 1, delta=.001)
        self.assertEqual(result["feasible"], 2)
        self.assertEqual(result["selected"]["r_ohm"], 12)

    def test_noisy_nonuniform_capture(self):
        self.synthetic()
        r = self.run_plan()
        self.assertAlmostEqual(r["model"]["loop_nh"], 25, delta=.03)
        self.assertAlmostEqual(r["inferred_loop_ohm"], 1, delta=.01)
        for row in r["captures"]:
            self.assertGreater(row["ring_mhz"], row["damped_mhz"])
            self.assertAlmostEqual(row["offset_v"], 3, delta=.005)

    def test_beating_and_inconsistent_loss(self):
        self.synthetic(second=True)
        r = self.run_plan(3)
        self.assertIn("poor_single_mode_fit", r["captures"][0]["reasons"])
        self.assertIsNone(r["selected"])
        self.synthetic(different=True)
        self.assertIn("inconsistent_decay", self.run_plan(3)["reasons"])

    def test_window_and_headers(self):
        self.synthetic()
        self.plan["measurements"][2]["end_s"] = 40e-9
        self.assertIn("short_window", self.run_plan(3)["captures"][2]["reasons"])
        self.plan["measurements"][2]["end_s"] = 500e-9
        self.run_plan(2)
        self.plan["measurements"][0]["column"] = "missing"
        self.run_plan(2)
