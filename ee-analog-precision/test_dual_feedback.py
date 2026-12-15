import json
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent


class DualFeedbackTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.cfg = json.loads((ROOT/"assets/dual_feedback.json").read_text())

    def simulate(self, code=1):
        (self.tmp/"input.json").write_text(json.dumps(self.cfg))
        proc = subprocess.run(["uv", "run", ROOT/"scripts/dual_feedback.py", "input.json"],
                              cwd=self.tmp, text=True, capture_output=True)
        self.assertEqual(proc.returncode, code, proc.stderr or proc.stdout[-150:])
        self.assertNotIn("Traceback", proc.stderr)
        if code != 2:
            return json.loads(proc.stdout)

    def test_sweep(self):
        d = self.simulate()
        self.assertEqual(d["recommended"]["cf_pf"], 68)
        self.assertAlmostEqual(d["recommended"]["worst_settle_ns"], 3040, delta=3)
        self.assertAlmostEqual(d["installed"]["dc_error_pct"], .00100969, places=7)
        self.assertGreater(d["installed"]["worst_phase"]["phase_deg"], 66)
        self.assertIn("overshoot", d["installed"]["cases"][-1]["failed"])
        self.assertIn("settling", d["candidates"][-1]["cases"][-1]["failed"])
        self.cfg.update(installed_cf_pf=68, candidates_cf_pf=[], step_ns=.5)
        refined = self.simulate(0)["installed"]
        self.assertAlmostEqual(refined["worst_settle_ns"], d["recommended"]["worst_settle_ns"], delta=1)

    def test_ac_crossings(self):
        net = (ROOT/"assets/dual_feedback.cir").read_text()
        for iso, pf, cf, count in [(47,470,10,1), (500,5000,2,3)]:
            self.cfg.update(iso_ohm=iso, loads_pf=[pf], installed_cf_pf=cf, candidates_cf_pf=[])
            case = self.simulate()["installed"]["cases"][0]
            self.assertEqual(len(case["crossings"]), count)
            self.assertTrue(case["stable"])
            (self.tmp/"loop.cir").write_text(net.replace("load 47",f"load {iso}")
                .replace("470p",f"{pf}p").replace("10p",f"{cf}p"))
            subprocess.run(["ngspice","-n","-b","loop.cir"],cwd=self.tmp, capture_output=True,check=True)
            rows = [list(map(float,r.split())) for r in (self.tmp/"dual.dat").read_text().splitlines()]
            observed = [(a,b) for a,b in zip(rows,rows[1:]) if (a[1]<0) != (b[1]<0)]
            self.assertEqual(len(observed),count)
            for cross,(a,b) in zip(case["crossings"],observed):
                k = a[1]/(a[1]-b[1])
                self.assertAlmostEqual(cross["crossover_hz"],a[0]+k*(b[0]-a[0]),delta=20)
                self.assertAlmostEqual(cross["phase_deg"],a[2]+k*(b[2]-a[2]),delta=.001)

    def test_unstable_and_bad_values(self):
        self.cfg.update(second_pole_hz=2e6, installed_cf_pf=.01, candidates_cf_pf=[], loads_pf=[1500])
        d = self.simulate()
        self.assertIsNone(d["recommended"])
        self.assertIsNone(d["installed"]["worst_settle_ns"])
        self.assertIn("unstable", d["installed"]["cases"][0]["failed"])
        self.cfg["rf_ohm"] = 0
        self.simulate(2)
        self.cfg.update(rf_ohm=10000, candidates_cf_pf=[-1])
        self.simulate(2)
