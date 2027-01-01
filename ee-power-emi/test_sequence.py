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
