import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent
VERIFY = ROOT.parent/"ee-sim-verify"


class AuditTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.tmp = Path(folder.name)
        self.config = dict(bits=2, signed=False, transitions=[1,1], levels_v=[0,1,2],
                           confidence=.95, side_probability=1, target_power=.95,
                           min_samples=1, max_samples=20, settle_s=.1, conversion_rate_hz=1000)
        self.steps = [(name, i, 8, min(i,1)) for name, values in
                      [("up",[0,1,2]),("down",[2,1,0])] for i in values]

    def save(self):
        (self.tmp/"plan.json").write_text(json.dumps(self.config))
        (self.tmp/"trace.csv").write_text("direction,input_v,code\n"+"".join(
            f"{direction},{v},{code}\n"*n for direction,v,n,code in self.steps))

    def run_scan(self, code=0, extra=()):
        self.save()
        cmd = [sys.executable,ROOT/"scripts/staircase.py","trace.csv","--plan","plan.json",
               "--setpoint-tolerance-v",".1","--input-error-v","0","--max-step-v","1.2",
               "--max-hysteresis-v","1.2",*extra]
        proc = subprocess.run(cmd,cwd=self.tmp,capture_output=True,text=True)
        self.assertEqual(proc.returncode,code,proc.stderr)
        if code == 2:
            self.assertNotIn("Traceback",proc.stderr)
            return
        return json.loads(proc.stdout)

    def test_preserve_measured_voltage(self):
        self.steps[0] = ("up",.1,8,0)
        r = self.run_scan()
        self.assertEqual(r["plan_audit"]["issues"],[])
        self.assertEqual(r["plan_audit"]["required_votes"],8)
        self.assertEqual(r["transitions"]["1"]["up"]["below_v"],.1)

    def test_missing_does_not_relax_statistics(self):
        self.steps = [self.steps[i] for i in (0,1,4,5)]
        r = self.run_scan(3)
        self.assertEqual(r["statistics"]["comparisons"],12)
        self.assertEqual(r["plan_audit"]["accepted_steps"],{"up":2,"down":2})
        self.assertEqual([p["reason"] for p in r["plan_audit"]["issues"]],["missing","missing"])
        self.assertEqual(r["unconfirmed"],[])
        self.assertTrue(r["incomplete"])

    def test_wrong_counts_and_extra_voltage(self):
        for n in (7,9):
            self.steps[0] = ("up",0,n,0)
            r = self.run_scan(3)
            self.assertEqual(r["plan_audit"]["issues"][0]["reason"],"sample_count")
            self.assertIsNone(r["max_abs_v"])
        self.steps[0] = ("up",.11,8,0)
        r = self.run_scan(3)
        self.assertEqual([s["reason"] for s in r["plan_audit"]["issues"]],["unexpected_voltage","missing"])
        self.steps[0:1] = [("up",-.05,8,0),("up",.05,8,0)]
        self.assertEqual(self.run_scan(3)["plan_audit"]["issues"][0]["reason"],"ambiguous")

    def test_preserve_violation_with_partial_coverage(self):
        self.config["levels_v"] = [0,1,2,3,4]
        self.steps = [("up",i,9,int(i>=4)) for i in range(1,5)]
        self.steps += [("down",i,9,int(i>=1)) for i in range(4,-1,-1)]
        r = self.run_scan(1)
        self.assertTrue(r["incomplete"])
        self.assertEqual(r["failed"], [1])
        self.assertEqual(r["plan_audit"]["issues"][0]["reason"], "missing")

    def test_reject_overrides_and_order(self):
        for option in (["--confidence","0.8"],["--bits","2"],["--setpoint-tolerance-v",".5"]):
            self.run_scan(2,option)
        self.steps = self.steps[3:]+self.steps[:3]
        self.run_scan(2)

    def test_project_chain(self):
        plan = json.loads((VERIFY/"assets/staircase-audit.json").read_text())
        source, reader = plan["checks"]
        source["args"][0] = "plan.json"
        reader["args"] = ["trace.csv","--setpoint-tolerance-v",".1","--input-error-v","0",
                          "--max-step-v","1","--max-hysteresis-v","1"]
        (self.tmp/"project.json").write_text(json.dumps(plan))
        for cap, code in [(8,0),(7,1)]:
            self.config["max_samples"] = cap
            self.save()
            p = subprocess.run([sys.executable,VERIFY/"scripts/project.py","project.json","--only",
                                "ADC-READ","--out","result"],cwd=self.tmp,capture_output=True,text=True)
            self.assertEqual(p.returncode,code,p.stderr)
            if cap == 8:
                self.assertEqual(json.loads(p.stdout),{"within":2})
                self.assertIn("符合计划 6/6 阶",(self.tmp/"result.md").read_text())
            else:
                self.assertEqual(json.loads(p.stdout),{"outside":1,"incomplete":1})
