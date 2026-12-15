import json
import math
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent
MODEL = ROOT/"assets/skew.s4p"


class SkewTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)

    def solve(self, path=MODEL, ports="1234", bound=100, limit=-20, args=(), code=1):
        cmd = ["uv","run",ROOT/"scripts/skew.py",path,"--ports",*ports,
               "--bound-ps",str(bound),"--max-scd-db",str(limit),"--trace",*args]
        run = subprocess.run(cmd,cwd=self.tmp,capture_output=True,text=True)
        self.assertEqual(run.returncode,code,run.stderr or run.stdout[:200])
        self.assertNotIn("Traceback",run.stderr)
        if code != 2:
            return json.loads(run.stdout)

    def test_signed_delay_and_amplitude_floor(self):
        for ports, sign in [("1234",1),("2143",-1)]:
            d = self.solve(ports=ports,args=["--trim-ps","24","--trim-ps","-24"])
            self.assertAlmostEqual(d["min_skew_ps"],-24*sign)
            self.assertAlmostEqual(d["max_skew_ps"],-24*sign)
            self.assertEqual(d["best"]["trim_ps"],24*sign)
            self.assertAlmostEqual(d["best"]["max_scd_db"],20*math.log10(.05))
            self.assertAlmostEqual(d["amplitude_bound_db"],d["best"]["max_scd_db"])
            self.assertAlmostEqual(d["amplitude_power"],.05**2)
            self.assertEqual(d["worst_hz"],5e9)
            self.assertEqual(d["sampled_status"],"over")
            for row in d["points"]:
                self.assertAlmostEqual(row["amplitude_power"]+row["phase_power"],10**(row["scd21_db"]/10))

    def test_cross_terms_against_mixed_mode(self):
        path = ROOT/"assets/pair.s4p"
        d = self.solve(path,limit=-19,code=0)
        for name in ("SDD21","SCD21","SDD11","SDD22"):
            other = json.loads(subprocess.check_output(["uv","run",ROOT/"scripts/check.py","rf",path,
                   "--ports","1","2","3","4","--parameter",name,"--complex-trace"],cwd=self.tmp))
            for actual,ref in zip(d["points"],other["trace"],strict=True):
                self.assertAlmostEqual(actual[name.lower()+"_db"],ref["db"],places=6)

    def test_ngspice(self):
        subprocess.check_output(["ngspice","-n","-b",ROOT/"assets/skew.cir"],cwd=self.tmp)
        rows = (self.tmp/"skew.dat").read_text().splitlines()
        for line,point in zip(rows,self.solve()["points"],strict=True):
            f,dr,di,cr,ci = map(float,line.split())
            self.assertAlmostEqual(f,point["hz"],delta=.01)
            self.assertAlmostEqual(20*math.log10(abs(complex(dr,di))),point["sdd21_db"])
            self.assertAlmostEqual(20*math.log10(abs(complex(cr,ci))),point["scd21_db"])

    def test_missing_phase_evidence(self):
        for bound,opts,reason in [(1000,[],"ambiguous_phase"),(20,[],"exceeds_assumption"),
                                  (100,["--floor-db","-1"],"weak_leg")]:
            d = self.solve(bound=bound,args=opts,limit=0,code=3)
            self.assertIsNone(d["max_skew_ps"])
            self.assertTrue(all(x["reason"]==reason for x in d["intervals"]))
        self.assertTrue(self.solve(bound=1000)["incomplete"])

    def test_band_and_input_errors(self):
        d = self.solve(args=["--hi","1e9"],code=0)
        self.assertEqual(d["samples"],3)
        self.assertAlmostEqual(d["max_skew_ps"],-24)
        self.solve(ports="1124",code=2)
        self.solve(args=["--lo","4.9e9"],code=2)
        self.solve(bound=0,code=2)
        self.solve(args=["--trim-ps","nan"],code=2)
