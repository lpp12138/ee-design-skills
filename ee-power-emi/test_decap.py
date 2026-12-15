import csv
import json
import math
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent
SPEC = ROOT/"assets/decap.json"


class DecapTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.spec = json.loads(SPEC.read_text())

    def solve(self,*args,code=0):
        path = self.tmp/"banks.json"
        path.write_text(json.dumps(self.spec))
        result = subprocess.run([sys.executable,ROOT/"scripts/decap.py",path,*args],cwd=self.tmp,
                                text=True,capture_output=True)
        self.assertEqual(result.returncode,code,result.stderr or result.stdout[:250])
        self.assertNotIn("Traceback",result.stderr)
        if code != 2:
            return json.loads(result.stdout)

    def test_layout_and_fixed_population(self):
        baseline = self.solve(code=1)
        self.assertEqual(baseline["evaluated"],65)
        self.assertEqual(baseline["feasible"],0)
        self.assertAlmostEqual(baseline["best"]["peak_mohm"],54.784783)
        data = self.solve("--shared-scale",".5","--all")
        self.assertEqual(data["feasible"],3)
        best = data["best"]
        self.assertEqual(best["counts"],dict(bulk=2,mid=4,local=0))
        self.assertEqual(best["cost"],18)
        self.assertAlmostEqual(best["peak_mohm"],48.613247827)
        mid = best["cases"]["low_c"]["branches"]["mid"]
        self.assertAlmostEqual(mid["l_nh"],.198)
        self.assertAlmostEqual(mid["c_uf"],4.032)
        extra = next(x for x in data["candidates"] if x["counts"]==dict(bulk=2,mid=4,local=1))
        self.assertAlmostEqual(extra["peak_mohm"],52.126412097)
        self.assertAlmostEqual(extra["cases"]["low_c"]["peak_hz"],26.508e6,delta=500)

    def test_export_and_independent_spice(self):
        path = self.tmp/"branches.csv"
        data = self.solve("--shared-scale",".5","--export",path)
        subprocess.check_output(["ngspice","-n","-b",ROOT/"assets/decap.cir"],cwd=self.tmp)
        with path.open() as stream:
            rows = [r for r in csv.DictReader(stream) if r["case"]=="low_c"]
        self.assertEqual(len(rows),3)
        trace = (self.tmp/"decap.dat").read_text().splitlines()
        self.assertEqual(len(trace),5000)
        for row in trace:
            hz,z = map(float,row.split())
            s = 2j*math.pi*hz
            y = 0j
            for b in rows:
                self.assertEqual(b["count"],"1")
                cap = 1/(s*float(b["c_uf"])*1e-6) if b["c_uf"] else 0
                y += 1/(float(b["r_mohm"])*1e-3+s*float(b["l_nh"])*1e-9+cap)
            self.assertAlmostEqual(abs(1/y),z,delta=1e-9)
        report = json.loads(subprocess.check_output([sys.executable,ROOT/"scripts/pdn.py",path,
            "--step-a","1","--droop-mv","50","--lo","1e4","--hi","5e7"]))
        self.assertAlmostEqual(report["cases"]["low_c"]["peak_ohm"]*1000,data["best"]["peak_mohm"])

    def test_narrow_resonance(self):
        self.spec.update(lo_hz=1e5,hi_hz=1e7,feed=dict(r_mohm=.001,l_nh=5))
        bank = self.spec["banks"]["bulk"]
        bank.update(counts=[1],esr_mohm=.001,esl_nh=1,mount_nh=0,shared_nh=0,
                    bias_curve_v_uf=[[0,1],[4,1]])
        self.spec["banks"] = {"cap":bank}
        self.spec["cases"].pop("low_c")
        d = self.solve("--ppd","1",code=1)["best"]
        self.assertAlmostEqual(d["cases"]["typical"]["peak_hz"],1/(2*math.pi*math.sqrt(6e-15)),delta=1)
        self.assertGreater(d["peak_mohm"],2e6)

    def test_empty_population(self):
        self.spec["banks"]["bulk"]["counts"] = [0]
        self.spec["max_parts"] = 0
        d = self.solve(code=1)
        self.assertEqual(d["evaluated"],1)
        self.assertEqual(d["best"]["parts"],0)

    def test_invalid_inputs(self):
        self.solve("--shared-scale","-1",code=2)
        self.spec["cases"]["low_c"]["bias_v"] = 4.01
        self.solve(code=2)
        self.spec["cases"]["low_c"]["bias_v"] = 3.6
        self.spec["banks"]["mid"]["counts"] = [1.5]
        self.solve(code=2)
