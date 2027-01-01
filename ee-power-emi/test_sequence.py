import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent


class SequenceTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.cfg = json.loads((ROOT/"assets/sequence.json").read_text())
        self.rows = (ROOT/"assets/sequence.csv").read_text().splitlines()

    def solve(self, code):
        (self.base/"sequence.csv").write_text("\n".join(self.rows)+"\n")
        plan = self.base/"example.json"
        plan.write_text(json.dumps(self.cfg))
        run = subprocess.run([sys.executable, ROOT/"scripts/sequence.py",plan], text=True,
                             capture_output=True, cwd=ROOT)
        self.assertEqual(run.returncode, code, run.stderr or run.stdout)
        self.assertNotIn("Traceback", run.stderr)
        if code != 2:
            return json.loads(run.stdout)

    def relax_shutdown(self):
        self.cfg["delays"][1]["limits_s"] = [.0004,.0012]

    def test_reverse_shutdown(self):
        r = self.solve(1)
        self.assertEqual(r["delays"][0]["delay_s"], [.00059,.00081])
        self.assertEqual(r["delays"][1]["delay_s"], [.00049,.00071])
        self.assertEqual(r["violations"], 1)
        self.assertFalse(r["incomplete"])

    def test_inclusive_margin(self):
        self.relax_shutdown()
        self.cfg["delays"][0]["limits_s"] = [.00059,.00081]
        self.assertEqual(self.solve(0)["delays"][0]["margin_s"], 0)
        self.cfg["delays"][0]["limits_s"] = [.0006,.00081]
        self.assertTrue(self.solve(3)["incomplete"])

    def test_voltage_uncertainty(self):
        self.relax_shutdown()
        self.cfg["events"]["core_rise"]["error_v"] = .16
        r = self.solve(3)
        self.assertIsNone(r["delays"][0]["delay_s"])
        self.assertEqual(r["events"]["core_rise"]["reasons"], ["no_confirmed_crossing"])

    def test_gap_and_missing_end(self):
        self.relax_shutdown()
        self.rows.pop(7)
        self.assertIn("sample_gap", self.solve(3)["events"]["core_rise"]["reasons"])
        self.rows.pop()
        self.assertIn("missing_window_edge", self.solve(3)["events"]["core_fall"]["reasons"])

    def test_recrossed_and_uncertain_hold(self):
        self.relax_shutdown()
        self.rows[8] = "7e-4,0.8,0"
        self.assertEqual(self.solve(1)["events"]["core_rise"]["reasons"], ["recrossed"])
        self.rows[8] = "7e-4,0.9,0"
        self.assertEqual(self.solve(3)["events"]["core_rise"]["reasons"], ["hold_uncertain"])

    def test_negative_delay(self):
        self.relax_shutdown()
        self.cfg["delays"][0] = {"from":"io_rise","to":"core_rise","limits_s":[-.001,0]}
        self.assertEqual(self.solve(0)["delays"][0]["delay_s"], [-.00081,-.00059])

    def test_malformed(self):
        self.rows[1] = self.rows[2]
        self.solve(2)
        self.rows[1] = "0,NaN,0"
        self.solve(2)
        self.rows[1] = "0,0,0"
        self.cfg["events"]["core_rise"]["error_v"] = -1
        self.solve(2)

    def test_ngspice_rc_ramps(self):
        subprocess.run(["ngspice","-n","-b",ROOT/"assets/sequence.cir"],cwd=self.base,
                       check=True,capture_output=True)
        self.rows = self.rows[:1]
        for i, line in enumerate((self.base/"rails.dat").read_text().splitlines()):
            t, core, io = map(float, line.split())
            self.assertAlmostEqual(t, i*1e-5, places=12)
            self.rows.append(f"{i}e-5,{core},{io}")
        self.assertEqual(len(self.rows), 302)
        self.cfg["max_gap_s"] = 1e-5
        r = self.solve(1)
        for row, expected in zip(r["delays"], [.0007,.0006], strict=True):
            self.assertLessEqual(row["delay_s"][0], expected)
            self.assertGreaterEqual(row["delay_s"][1], expected)
            self.assertLess(row["delay_s"][1]-row["delay_s"][0], .00009)

    def track(self):
        self.cfg = json.loads((ROOT/"assets/sequence-tracking.json").read_text())
        return self.cfg["tracking"][0]

    def test_tracking_threshold_and_channel_errors(self):
        rule = self.track()
        t = self.solve(1)["tracking"][0]
        self.assertEqual(t["effective_errors_v"], [.0225,.0325])
        self.assertEqual(t["violations"], 7)
        self.assertEqual(t["first_violation_s"], .0006)
        self.assertEqual(t["range_v"], [-1.205,1.405])
        rule["limits_v"] = [-1.205,1.405]
        self.assertEqual(self.solve(0)["tracking"][0]["margin_v"], 0)
        rule["limits_v"] = [-1.205,1.404]
        self.assertIn("possible_violation", self.solve(3)["tracking"][0]["reasons"])

    def test_signed_tracking(self):
        rule = self.track()
        rule["positive"], rule["negative"] = rule["negative"], rule["positive"]
        rule["limits_v"] = [-.9,1.3]
        t = self.solve(1)["tracking"][0]
        self.assertEqual(t["range_v"], [-1.405,1.205])
        self.assertEqual(t["violations"], 7)

    def test_intersample_peak_away_from_midpoint(self):
        rule = self.track()
        self.rows = [self.rows[0], "0,0,0", "0.0001,0.2,0"]
        rule["window_s"] = [0,.0001]
        for key, slew in [("positive",4000),("negative",0)]:
            rule[key].update(error_v=0,timing_error_s=0,max_slew_v_s=slew)
        # A possible 0.3 V peak at 75 us is missed by endpoints and midpoint.
        rule["limits_v"] = [-.2,.25]
        t = self.solve(3)["tracking"][0]
        self.assertEqual(t["range_v"], [-.1,.3])
        self.assertEqual(t["violations"], 0)

    def test_inconsistent_slew_across_many_samples(self):
        rule = self.track()
        rule["positive"].update(error_v=.15,timing_error_s=0,max_slew_v_s=0)
        t = self.solve(3)["tracking"][0]
        self.assertIn("inconsistent_slew:core_v", t["reasons"])
        self.assertIsNone(t["range_v"])

    def test_tracking_missing_evidence_and_failure(self):
        self.track()
        self.rows.pop(3)
        self.rows.pop()
        r = self.solve(1)
        self.assertTrue(r["incomplete"])
        self.assertEqual(r["tracking"][0]["reasons"], ["missing_window_edge","sample_gap"])

    def test_tracking_and_order(self):
        rule = json.loads((ROOT/"assets/sequence-tracking.json").read_text())["tracking"][0]
        self.cfg["tracking"] = [rule]
        self.relax_shutdown()
        r = self.solve(1)
        self.assertTrue(all(t["status"] == "within" for t in r["delays"]))
        self.assertEqual(r["tracking"][0]["status"], "over")

    def test_tracking_bad_channels(self):
        rule = self.track()
        rule["positive"]["column"] = "io_v"
        self.solve(2)
        rule["positive"].update(column="core_v",max_slew_v_s=-1)
        self.solve(2)
        rule["positive"].update(max_slew_v_s=1,error_v=None)
        self.solve(2)

    def test_sparse_capture_bounds_dense_ngspice(self):
        self.track()
        self.cfg["tracking"][0]["limits_v"] = [-5,5]
        for key, slew in [("positive",10000), ("negative",18000)]:
            self.cfg["tracking"][0][key].update(max_slew_v_s=slew,error_v=0,timing_error_s=0)
        subprocess.run(["ngspice","-n","-b",ROOT/"assets/sequence.cir"],cwd=self.base,
                       check=True,capture_output=True)
        self.rows = self.rows[:1]
        values = []
        for i,line in enumerate((self.base/"rails.dat").read_text().splitlines()):
            t,core,io = map(float,line.split())
            values.append(core-io)
            if i % 10 == 0:
                self.rows.append(f"{i}e-5,{core},{io}")
        low,high = self.solve(0)["tracking"][0]["range_v"]
        self.assertEqual(len(values),301)
        self.assertLessEqual(low,min(values))
        self.assertGreaterEqual(high,max(values))
