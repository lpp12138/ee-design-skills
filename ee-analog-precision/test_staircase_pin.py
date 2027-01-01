import csv
import json
import math
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent
ASSETS = ROOT/"assets"
VERIFY = ROOT.parent/"ee-sim-verify"


class PinTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.tmp = Path(folder.name)
        self.pin = self.tmp/"pin.dat"
        self.opts = [str(ASSETS/"staircase-pin.csv"),"--period-tolerance-s",".000005",
                     "--setpoint-tolerance-v",".00005","--max-step-v",".0005",
                     "--max-hysteresis-v",".0005","--input-error-v",".00001",
                     "--pin-waveform",str(self.pin),"--pin-window-s",".00005",
                     "--settling-band-v",".00004","--pin-max-gap-s",".000006"]

    def run_scan(self, code, extra=()):
        proc = subprocess.run([sys.executable,ROOT/"scripts/staircase.py",*self.opts,
                               "--plan",ASSETS/"staircase-clock.json",*extra],
                              cwd=self.tmp,capture_output=True,text=True)
        self.assertEqual(proc.returncode,code,proc.stderr)
        if code==2:
            self.assertFalse(proc.stdout)
            self.assertNotIn("Traceback",proc.stderr)
            return
        return json.loads(proc.stdout)

    def simulate(self, capacitance="100n", step="5u"):
        netlist = (ASSETS/"staircase-pin.cir").read_text()
        (self.tmp/"model.cir").write_text(netlist.replace("100n",capacitance).replace("5u",step))
        p = subprocess.run(["ngspice","-b","model.cir"],cwd=self.tmp,capture_output=True,text=True)
        self.assertEqual(p.returncode,0,p.stderr)

    def test_rc_solution_and_refinement(self):
        expected = .0004*math.exp(-1.95)
        for step in ("5u","1u"):
            self.simulate(step=step)
            result = self.run_scan(1)
            pin = result["plan_audit"]["pin"]
            self.assertEqual(pin["outside_windows"],8)
            self.assertEqual(pin["incomplete_windows"],0)
            self.assertAlmostEqual(pin["worst"]["error_v"], expected, delta=2e-9)
            self.assertTrue(result["incomplete"])
            self.assertFalse(result["failed"])
        self.simulate("47n")
        result = self.run_scan(0)
        self.assertEqual(result["criteria"]["error_bound_v"],.00005)
        self.assertEqual(result["max_abs_v"],.0005)
        self.assertLess(result["plan_audit"]["pin"]["worst"]["error_v"],.000007)

    def trace(self, gap=False, excursion=False):
        lines = ["time_s,pin_v"]
        with (ASSETS/"staircase-pin.csv").open() as stream:
            for i,row in enumerate(csv.DictReader(stream)):
                t = round(float(row["sample_s"])*1e6)
                for j in range(-50,1,5):
                    if i==0 and gap and j==-15:
                        continue
                    v = "1.64975" if i==0 and excursion and j==-30 else row["input_v"]
                    lines.append(f"{(t+j)/1e6:.6f},{v}")
        self.pin.write_text("\n".join(lines))

    def test_interior_spike_and_gap(self):
        self.trace()
        self.assertEqual(self.run_scan(0)["plan_audit"]["pin"]["windows"],32)
        self.trace(gap=True)
        result = self.run_scan(3)
        self.assertEqual(result["plan_audit"]["issues"][0]["gaps"],["sampling_gap"])
        self.trace(gap=True,excursion=True)
        result = self.run_scan(1)
        pin = result["plan_audit"]["pin"]
        self.assertEqual((pin["outside_windows"], pin["incomplete_windows"]),(1,1))
        self.assertEqual(pin["worst"]["at_s"],.00197)
        self.assertEqual(pin["worst"]["margin_v"],-.00001)

    def test_bad_trace_and_bounds(self):
        self.pin.write_text("time_s,pin_v\n0,1\n0,2")
        self.run_scan(2)
        self.trace()
        self.run_scan(2,["--pin-window-s","0"])
        self.run_scan(2,["--pin-max-gap-s","nan"])
        r = self.run_scan(3,["--pin-window-s",".003"])
        self.assertEqual(r["plan_audit"]["issues"][0]["gaps"],["before_step"])
        self.pin.write_text("time_s,pin_v\n0,1\n0.000001,2")
        r = self.run_scan(3)
        self.assertEqual(r["plan_audit"]["pin"]["incomplete_windows"],32)
        self.assertIsNone(r["plan_audit"]["pin"]["worst"])

    def test_project(self):
        self.simulate()
        plan = json.loads((VERIFY/"assets/staircase-clock.json").read_text())
        plan["checks"][0]["args"]=[str(ASSETS/"staircase-clock.json")]
        plan["checks"][1]["args"]=self.opts
        (self.tmp/"project.json").write_text(json.dumps(plan))
        p = subprocess.run([sys.executable,VERIFY/"scripts/project.py","project.json","--out","review"],
                           cwd=self.tmp,capture_output=True,text=True)
        self.assertEqual(p.returncode,1,p.stderr)
        self.assertIn("引脚窗口 32 个，越界 8 个，覆盖不足 0 个",(self.tmp/"review.md").read_text())
