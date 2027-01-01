import csv
from decimal import Decimal
from fractions import Fraction
import json
from math import comb
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent
VERIFY = ROOT.parent/"ee-sim-verify"
sys.path.insert(0, str(ROOT/"scripts"))
from staircase_plan import analyze, candidates
from staircase import vote_threshold
sys.path.pop(0)


class PlanTests(unittest.TestCase):
    def setUp(self):
        self.config = json.loads((ROOT/"assets/staircase-plan.json").read_text())
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)

    def test_recurrence_against_direct_sum(self):
        for alpha in [Fraction(1,8), Fraction(1,8160), Fraction(1,2**16)]:
            for p in (Decimal(".52"), Decimal(".8"), Decimal(1)):
                for n,k,power,tail in candidates(alpha,p,65):
                    self.assertEqual(k, vote_threshold(n,alpha))
                    self.assertEqual(tail, sum(comb(n,j) for j in range(k,n+1))/2**n)
                    q = Fraction(p)
                    exact = sum(comb(n,j)*q**j*(1-q)**(n-j) for j in range(k,n+1))
                    self.assertAlmostEqual(float(power),float(exact),places=14)

    def test_nonmonotonic_and_bounds(self):
        r = analyze(self.config)
        self.assertEqual(r["min_unanimous_samples"],13)
        self.assertEqual(r["selected"]["samples_per_step"],34)
        self.assertEqual(r["selected"]["required_votes"],28)
        self.assertAlmostEqual(r["selected"]["detection_power"],.9518556733708753)
        self.assertEqual(r["selected"]["total_samples"],2312)
        self.assertAlmostEqual(r["selected"]["duration_s"],.3672)
        self.config.update(min_samples=35,max_samples=36)
        r = analyze(self.config)
        self.assertIsNone(r["selected"])
        self.assertEqual(r["best_tested"]["samples_per_step"],35)
        self.config.update(min_samples=3,max_samples=12)
        self.assertIsNone(analyze(self.config)["best_tested"])
        self.config.update(max_samples=13,side_probability=1)
        self.assertEqual(analyze(self.config)["selected"]["detection_power"],1)

    def test_schedule(self):
        path = self.folder/"config.json"
        out = self.folder/"schedule.csv"
        cmd = [sys.executable, ROOT/"scripts/staircase_plan.py",path,"--csv",out]
        for maximum,code in [(33,1),(34,0),(34,2)]:
            path.write_text(json.dumps(dict(self.config,max_samples=maximum)))
            p = subprocess.run(cmd,capture_output=True,text=True)
            self.assertEqual(p.returncode,code,p.stderr)
            if code == 1:
                self.assertFalse(out.exists())
        with out.open() as stream:
            rows = list(csv.DictReader(stream))
        self.assertEqual(len(rows),68)
        self.assertEqual([float(row["setpoint_v"]) for row in rows],
                         self.config["levels_v"]+self.config["levels_v"][::-1])
        self.assertEqual({r["samples"] for r in rows},{"34"})
        self.assertEqual([r["direction"] for r in rows],["up"]*34+["down"]*34)

    def test_invalid(self):
        for values in (dict(bits=33),dict(signed=0),dict(levels_v=[.1,.1]),dict(confidence=1),
                       dict(side_probability=.5),dict(target_power=0),dict(settle_s=-1),
                       dict(conversion_rate_hz=0),dict(transitions=[0,2]),dict(max_samples=2)):
            with self.subTest(values=values), self.assertRaises(ValueError):
                analyze(dict(self.config,**values))

    def test_project_time_limit(self):
        plan = dict(checks=[dict(id="ADC",tool="staircase_plan",args=[str(ROOT/"assets/staircase-plan.json")],
                                 metrics=[dict(path="selected.duration_s",max=.3,unit="s")])])
        path = self.folder/"project.json"
        path.write_text(json.dumps(plan))
        p = subprocess.run([sys.executable,VERIFY/"scripts/project.py",path,"--out","report"],
                           cwd=self.folder,capture_output=True,text=True)
        self.assertEqual(p.returncode,1,p.stderr)
        self.assertEqual(json.loads(p.stdout),{"outside":1})
