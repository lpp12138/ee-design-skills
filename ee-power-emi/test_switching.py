import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent


class SwitchingTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name)
        self.plan = json.loads((ROOT/"assets/switching.json").read_text())
        self.csv = self.base/"switching.csv"
        self.csv.write_bytes((ROOT/"assets/switching.csv").read_bytes())

    def solve(self, code=0):
        path = self.base/"plan.json"
        path.write_text(json.dumps(self.plan))
        result = subprocess.run([sys.executable, ROOT/"scripts/switching.py", path],
                                cwd=self.base, text=True, capture_output=True)
        self.assertEqual(result.returncode, code, result.stderr or result.stdout[:180])
        self.assertNotIn("Traceback", result.stderr)
        if code != 2:
            return json.loads(result.stdout)

    def test_simulation_and_deskew(self):
        data = self.solve(1)
        self.assertFalse(data["incomplete"])
        self.assertEqual(data["failed"], ["slow"])
        output = subprocess.check_output(["ngspice", "-n", "-b", ROOT/"assets/switching.cir"],
                                         cwd=self.base, text=True)
        measures = dict(re.findall(r"^((?:slow|fast)_(?:on|off))\s*=\s*(\S+)", output, re.M))
        for key, edge in (("fast", 1.5), ("slow", 4)):
            case = data["cases"][key]
            for name in ("on", "off"):
                event = case["nominal"]["turn_"+name]
                self.assertAlmostEqual(event["net_nj"], 12*2*edge/6)
                self.assertAlmostEqual(event["net_nj"], 1e9*float(measures[key+"_"+name]), delta=.001)
                self.assertAlmostEqual(event["peak_w"], 6)
            self.assertEqual(len(case["sweeps"]), 5)
            for row in case["sweeps"]:
                d = abs(row["residual_ns"])
                self.assertAlmostEqual(row["switching_mw"], 24*(edge/3+d*d/edge-d**3/(3*edge**2)))
        self.assertEqual(data["cases"]["slow"]["nominal"]["status"], "within")
        self.assertAlmostEqual(data["cases"]["slow"]["worst"]["switching_mw"], 33.4375)

    def test_zero_crossing_and_interior_peak(self):
        self.csv.write_text("time_s,vds_v,id_a\n0,1,-1\n2e-9,1,1\n3e-9,0,2\n4e-9,2,0\n")
        self.plan.update(cases={"one": {"file": "switching.csv"}}, residual_ns=[], current_lag_ns=0,
                         max_gap_ns=2, turn_on_s=[.5e-9, 1.5e-9], turn_off_s=[3e-9, 4e-9])
        row = self.solve()["cases"]["one"]["nominal"]
        self.assertAlmostEqual(row["turn_on"]["positive_nj"], .125)
        self.assertAlmostEqual(row["turn_on"]["returned_nj"], .125)
        self.assertAlmostEqual(row["turn_on"]["net_nj"], 0)
        self.assertAlmostEqual(row["turn_off"]["peak_w"], 1)
        self.assertAlmostEqual(row["turn_off"]["peak_at_s"]*1e9, 3.5)
        self.assertAlmostEqual(row["turn_off"]["net_nj"], 2/3)

    def test_missing_data_and_budget_precedence(self):
        self.plan["residual_ns"] = [2]
        data = self.solve(3)
        self.assertEqual(data["cases"]["fast"]["sweeps"][1]["turn_off"]["reason"], "outside_trace")
        self.plan["max_switching_mw"] = 14
        data = self.solve(1)
        self.assertTrue(data["incomplete"])
        self.assertEqual(data["failed"], ["slow"])
        self.plan["max_gap_ns"] = .11
        data = self.solve(3)
        self.assertIsNone(data["cases"]["slow"]["worst"])
        self.assertEqual(data["cases"]["slow"]["nominal"]["turn_on"]["reason"], "sampling_gap")

    def test_negative_net_and_invalid_config(self):
        self.csv.write_text("time_s,vds_v,id_a\n0,1,-1\n4e-9,1,-1\n")
        self.plan.update(cases={"one": {"file": "switching.csv"}}, residual_ns=[], current_lag_ns=0,
                         max_gap_ns=4, turn_on_s=[0, 1e-9], turn_off_s=[2e-9, 4e-9])
        self.assertAlmostEqual(self.solve(3)["cases"]["one"]["nominal"]["switching_mw"], -3)
        self.plan["turn_on_s"] = [0, 3e-9]
        self.solve(2)
        self.plan["turn_on_s"] = [0, 1e-9]
        self.csv.write_text("time_s,vds_v,id_a\n0,1,1\n0,1,1\n")
        self.solve(2)

    def test_fixture_correction_and_extra_residuals(self):
        self.plan.pop("current_lag_ns")
        self.plan["calibration"] = str(ROOT/"assets/probe_delay.json")
        self.plan["residual_ns"] = []
        case = self.solve()["cases"]["slow"]
        self.assertEqual(case["nominal"]["applied_ns"], .6)
        self.assertEqual(len(case["sweeps"]), 3)
        self.assertAlmostEqual(case["worst"]["switching_mw"], 32.5265)
        self.plan["residual_ns"] = [.3, -.5]
        case = self.solve(1)["cases"]["slow"]
        self.assertEqual(len(case["sweeps"]), 4)
        self.assertAlmostEqual(case["worst"]["switching_mw"], 33.4375)

    def test_uncertain_fixture_does_not_rate_dut(self):
        self.plan["calibration"] = "fixture.json"
        path = self.base/"fixture.json"
        cfg = json.loads((ROOT/"assets/probe_delay.json").read_text())
        cfg.update(file=str(ROOT/"assets/probe_delay.csv"), max_residual_ns=.1)
        path.write_text(json.dumps(cfg))
        self.solve(2)
        self.plan.pop("current_lag_ns")
        case = self.solve(3)["cases"]["slow"]
        self.assertEqual(case["calibration"]["sampled_status"], "over")
        self.assertIsNone(case["nominal"])
        self.assertFalse(case["sweeps"])
        cfg.update(file="switching.csv")
        path.write_text(json.dumps(cfg))
        self.solve(2)

    def prepare_zero(self, samples):
        self.csv.write_text("time_s,vds_v,id_a\n0,2,3\n4e-9,2,3\n")
        self.plan.update(cases={"one": {"file": "switching.csv"}}, residual_ns=[], current_lag_ns=0,
                         max_gap_ns=4, turn_on_s=[0, 1e-9], turn_off_s=[3e-9, 4e-9],
                         zero={"file": "zero.csv", "min_samples": 1})
        (self.base/"zero.csv").write_text("stage,vds_v,id_a\n"+samples)

    def test_zero_corners_and_cross_term(self):
        self.prepare_zero("before,0.1,-0.3\nafter,0.3,-0.1\n")
        self.plan["zero"].update(extra_v=.05, extra_a=.02)
        case = self.solve()["cases"]["one"]
        self.assertEqual(len(case["sweeps"]), 5)
        self.assertAlmostEqual(case["nominal"]["switching_mw"], 2*1.8*3.2)
        self.assertAlmostEqual(case["worst"]["switching_mw"], 2*1.95*3.32)
        self.assertAlmostEqual(case["lowest"]["switching_mw"], 2*1.65*3.08)
        self.assertAlmostEqual(case["zero"]["id_a"]["drift"], .2)

    def test_zero_deduplication_and_missing_stage(self):
        self.prepare_zero("before,0,0\nafter,0,0\n")
        self.assertEqual(len(self.solve()["cases"]["one"]["sweeps"]), 1)
        self.prepare_zero("before,0,0\n")
        case = self.solve(3)["cases"]["one"]
        self.assertTrue(case["zero"]["incomplete"])
        self.assertIsNone(case["worst"])
        self.assertIsNone(case["nominal"])

    def test_bad_zero_record(self):
        self.prepare_zero("before,0,0\nafter,0,0\n")
        self.plan["zero"]["extra_a"] = -.01
        self.solve(2)
        self.prepare_zero("before,0,nan\nafter,0,0\n")
        self.solve(2)
        self.plan["zero"]["file"] = "switching.csv"
        self.solve(2)

    def test_calibrated_zero_corners(self):
        self.plan = json.loads((ROOT/"assets/switching_zero.json").read_text())
        self.plan["calibration"] = str(ROOT/"assets/probe_delay.json")
        self.plan["zero"]["file"] = str(ROOT/"assets/switching_zero.csv")
        case = self.solve(1)["cases"]["slow"]
        self.assertEqual(len(case["sweeps"]), 15)
        self.assertAlmostEqual(case["nominal"]["switching_mw"], 32)
        self.assertAlmostEqual(case["worst"]["switching_mw"], 33.504164)
