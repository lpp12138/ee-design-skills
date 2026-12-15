import json
import math
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent


class InductorTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.cfg = json.loads((ROOT/"assets/inductor.json").read_text())
        self.part = self.cfg["parts"]["compact"]
        self.hot = self.cfg["cases"][1]

    def run_tool(self, code):
        (self.tmp/"cfg.json").write_text(json.dumps(self.cfg))
        p = subprocess.run([sys.executable,ROOT/"scripts/inductor.py","cfg.json"],
                           cwd=self.tmp,capture_output=True,text=True)
        self.assertEqual(p.returncode, code, p.stderr or p.stdout[:180])
        self.assertNotIn("Traceback", p.stderr)
        if code != 2:
            return json.loads(p.stdout)

    def test_nonlinear_spice(self):
        d = self.run_tool(1)
        self.assertEqual(d["recommended"]["name"],"wide")
        row = d["installed"]["cases"][1]
        self.assertEqual(row["failed"],["saturation","ripple","temperature"])
        self.assertGreater(row["rms_margin_a"],0)
        subprocess.run(["ngspice","-n","-b",ROOT/"assets/inductor.cir"],cwd=self.tmp,
                       check=True,capture_output=True)
        samples = [list(map(float,l.split())) for l in (self.tmp/"inductor.dat").read_text().splitlines()]
        t,i,rise = zip(*samples)
        self.assertAlmostEqual(t[-1]-t[0],1.25e-6,delta=1e-11)
        self.assertAlmostEqual(max(i),row["peak_a"],delta=.0001)
        self.assertAlmostEqual(min(i),row["valley_a"],delta=.0001)
        self.assertAlmostEqual(rise[-1],row["rise_c"],delta=.0001)
        for order,key in [(1,"mean_a"),(2,"rms_a")]:
            integral = sum((b[0]-a[0])*(a[1]**order+b[1]**order)/2 for a,b in zip(samples,samples[1:]))
            self.assertAlmostEqual((integral/(t[-1]-t[0]))**(1/order),row[key],delta=.0001)
        self.cfg["installed"] = "wide"
        self.assertEqual(self.run_tool(0)["installed"]["status"],"within")

    def test_constant_inductance(self):
        self.part.update(incremental_uh=[[0,2.2],[3,2.2],[6,2.2]],alpha_per_c=0)
        row = self.run_tool(0)["installed"]["cases"][1]
        ripple = 3.3*(1-3.3/12)/(.8*2.2)
        self.assertAlmostEqual(row["ripple_a"],ripple)
        self.assertAlmostEqual(row["peak_a"],3+ripple/2)
        self.assertAlmostEqual(row["rms_a"],math.sqrt(9+ripple*ripple/12))
        self.assertAlmostEqual(row["temp_c"],75+65*(.095+.042*(9+ripple*ripple/12)))

    def test_incomplete_coverage(self):
        self.cfg["installed"]="wide"
        for load, reason in [(.05,"outside_positive_ccm"),(4.99,"current_above_curve")]:
            self.hot["load_a"]=load
            self.assertIn(reason,self.run_tool(3)["installed"]["cases"][1]["missing"])
        self.hot.update(load_a=3,frequency_hz=100000)
        self.assertEqual(self.run_tool(3)["installed"]["cases"][1]["missing"],["insufficient_flux_range"])
        self.hot.update(frequency_hz=800000)
        wide = self.cfg["parts"]["wide"]
        wide["additional_mw"].pop("hot")
        self.assertIsNone(self.run_tool(3)["recommended"])
        wide["additional_mw"]["hot"]=80
        wide["theta_c_per_w"]=100000
        self.assertIn("no_thermal_equilibrium",self.run_tool(3)["installed"]["cases"][1]["missing"])

    def test_incomplete_and_known_excess(self):
        self.part.pop("additional_mw")
        self.hot["peak_limit_a"]=3.5
        d = self.run_tool(1)
        self.assertTrue(d["incomplete"])
        self.assertIsNone(d["installed"]["hottest"])
        self.assertIn("switch",d["installed"]["cases"][1]["failed"])

    def test_bad_inputs(self):
        for curve in ([[1,2],[3,2]],[[0,1],[0,2]],[[0,2],[4,0]]):
            self.part["incremental_uh"]=curve
            self.run_tool(2)
        self.part["incremental_uh"]=[[0,2],[5,2]]
        self.hot["vin_v"]=3.3
        self.run_tool(2)
