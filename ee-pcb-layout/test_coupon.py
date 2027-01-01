import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent
ASSETS = ROOT / "assets"


class Coupons(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.cfg = json.loads((ASSETS/"coupon.json").read_text())
        self.cfg["stack"] = str(ASSETS/"stack.json")
        self.csv = self.folder/"coupon.csv"
        self.csv.write_bytes((ASSETS/"coupon.csv").read_bytes())
        self.row = self.cfg["coupons"][0]

    def run_plan(self, code):
        path = self.folder/"plan.json"
        path.write_text(json.dumps(self.cfg))
        proc = subprocess.run([sys.executable, ROOT/"scripts/coupon.py", path],
                              text=True, capture_output=True)
        self.assertEqual(proc.returncode, code, proc.stderr)
        if code == 2:
            self.assertNotIn("Traceback", proc.stderr)
            self.assertFalse(proc.stdout)
            return
        return json.loads(proc.stdout)

    def test_nonuniform_and_rules(self):
        self.cfg["coupons"].append(dict(self.row, id="avg", rule="mean"))
        report = self.run_plan(1)
        self.assertEqual(report["counts"], {"within": 1, "over": 1})
        self.assertEqual(report["worst_id"], "P01-A")
        avg = report["coupons"]["avg"]
        self.assertEqual(avg["samples"], 4)
        self.assertAlmostEqual(avg["mean_ohm"], 50.875)
        self.assertAlmostEqual(avg["margin_ohm"], 4.125)
        self.assertEqual(avg["envelope_margin_ohm"], -1)
        self.assertEqual(avg["maximum"], {"ohm": 56, "ns": .7})

    def test_gate_edges_and_inclusive_limit(self):
        self.csv.write_text("time_ns,apparent_ohm\n0.2,60\n0.4,50\n0.6,50\n0.8,50\n1,40\n")
        row = self.run_plan(0)["coupons"]["P01-A"]
        self.assertEqual(row["maximum"], {"ohm": 55, "ns": .3})
        self.assertEqual(row["minimum"], {"ohm": 45, "ns": .9})
        self.assertEqual(row["margin_ohm"], 0)
        self.csv.write_text("time_ns,apparent_ohm\n.3,55\n.5,55\n.7,55\n.9,55\n")
        self.row["rule"] = "mean"
        self.assertEqual(self.run_plan(0)["minimum_margin_ohm"], 0)

    def test_missing_and_mixed(self):
        for gate, step, reason in (([-1, .9], .2, "uncovered_gate"),
                                   ([.3, .9], .15, "sampling_gap"),
                                   ([.3, .5], .2, "too_few_samples")):
            self.row.update(gate_ns=gate, max_step_ns=step)
            report = self.run_plan(3)
            self.assertEqual(report["coupons"]["P01-A"]["reason"], reason)
            self.assertIsNone(report["minimum_margin_ohm"])
        self.cfg["coupons"].append(dict(self.row, id="bad", gate_ns=[.3, .9]))
        report = self.run_plan(1)
        self.assertTrue(report["incomplete"])
        self.assertEqual(report["worst_id"], "bad")

    def test_uncertainty_at_both_limits(self):
        self.row["uncertainty_ohm"] = .1
        for value, code in [(45.1, 0), (54.9, 0), (55.1, 3), (44.9, 3),
                            (54.95, 3), (45.05, 3), (55.11, 1), (44.89, 1)]:
            with self.subTest(value=value):
                self.csv.write_text("time_ns,apparent_ohm\n" +
                                    "".join(f"{t},{value}\n" for t in [.3, .5, .7, .9]))
                result = self.run_plan(code)["coupons"]["P01-A"]
                self.assertAlmostEqual(result["guarded_margin_ohm"], 4.9-abs(value-50))
                if code == 3:
                    self.assertEqual(result["reason"], "uncertainty_overlap")
        for invalid in (-1, True, float("nan")):
            self.row["uncertainty_ohm"] = invalid
            self.run_plan(2)

    def test_guarded_ranking(self):
        self.cfg["coupons"].append(dict(self.row, id="avg", rule="mean", uncertainty_ohm=6))
        report = self.run_plan(1)
        self.assertEqual(report["worst_id"], "P01-A")
        self.assertEqual(report["guarded_worst_id"], "avg")
        self.assertAlmostEqual(report["minimum_guarded_margin_ohm"], -1.875)
        self.assertTrue(report["incomplete"])

    def test_input_errors(self):
        self.cfg["coupons"].append(self.row)
        self.run_plan(2)
        self.cfg["coupons"].pop()
        for data in ("0,50\n0,51", "0,50\n1,nan", "0,50\n1,-1", "0,50\n1,50,2"):
            self.csv.write_text("time_ns,apparent_ohm\n"+data)
            self.run_plan(2)

    def test_vna_export(self):
        rf = ROOT.parent/"ee-rf"
        self.csv.unlink()
        proc = subprocess.run(["uv", "run", rf/"scripts/tdr.py", rf/"assets/step.s1p",
                               "--start-ns", "0", "--stop-ns", "4", "--csv", self.csv],
                              text=True, capture_output=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.row.update(gate_ns=[1.2, 1.8], max_step_ns=.05)
        report = self.run_plan(1)
        self.assertAlmostEqual(report["coupons"]["P01-A"]["mean_ohm"], 75, delta=.2)
