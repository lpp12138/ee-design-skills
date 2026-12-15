import cmath
import json
import math
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent
S2P = ROOT/"assets/shunt.s2p"
MODEL = ROOT/"assets/shunt.csv"


class ShuntTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)

    def solve(self,path=S2P,limit=50,radius=2e-5,args=(),code=0):
        before = path.read_bytes()
        cmd = ["uv","run",ROOT/"scripts/shunt.py",path,"--target-mohm",str(limit),
               "--s-error",str(radius),"--max-residual",".001","--trace",*args]
        run = subprocess.run(cmd,cwd=self.tmp,text=True,capture_output=True)
        self.assertEqual(run.returncode,code,run.stderr or run.stdout[:300])
        self.assertEqual(before,path.read_bytes())
        self.assertNotIn("Traceback",run.stderr)
        if code != 2:
            return json.loads(run.stdout)

    def fixture(self,s,reference=50,reverse_error=0):
        path = self.tmp/"input.s2p"
        row = " ".join(f"{x.real} {x.imag}" for x in [s-1,s,s+reverse_error,s-1])
        path.write_text(f"# MHz S RI R {reference}\n1 {row}\n")
        return path

    def test_spice_and_complex_residual(self):
        path = self.tmp/"spice.s2p"
        path.write_bytes(subprocess.check_output([sys.executable,ROOT/"scripts/shunt_fixture.py"],cwd=self.tmp))
        for source in (path,S2P):
            d = self.solve(source,args=["--model",MODEL,"--case","low_c"],code=1)
            self.assertEqual(d["samples"],100)
            self.assertEqual(d["violations"],11)
            self.assertEqual([x["hz"] for x in d["unconfirmed"]],[44e6,44.5e6])
            self.assertAlmostEqual(d["peak"]["mohm"],56.464095538)
            self.assertAlmostEqual(d["worst_error"]["model_mohm"],48.613247827)
            for row in d["points"]:
                self.assertAlmostEqual(row["delta_r_mohm"],0,delta=1e-8)
                self.assertAlmostEqual(row["delta_l_ph"],25,delta=1e-6)

    def test_disk_extrema(self):
        s = .2+.35j
        r = .05
        d = self.solve(self.fixture(s,75),limit=50000,radius=r)["peak"]
        sweep = [s+r*cmath.exp(2j*math.pi*i/20000) for i in range(20000)]
        z = [abs(37500*x/(1-x)) for x in sweep]
        self.assertAlmostEqual(d["lower_mohm"],min(z),delta=.0001)
        self.assertAlmostEqual(d["upper_mohm"],max(z),delta=.0001)

    def test_singular_and_incompatible(self):
        for s,err,reason in [(1,0,"pole"),(.99999,0,"pole"),(.001,.01,"topology")]:
            d = self.solve(self.fixture(s,reverse_error=err),code=3)
            self.assertIsNone(d["peak"])
            self.assertEqual(d["unconfirmed"][0]["reason"],reason)
        self.assertIsNone(self.solve(self.fixture(0))["peak"]["phase_deg"])

    def test_limit_and_coverage(self):
        path = self.fixture(50/25050)
        self.solve(path,radius=0)
        self.solve(path,code=3)
        self.solve(path,limit=49,code=1)
        self.solve(path,limit=51)
        self.solve(args=["--lo","44e6","--hi","44.5e6"],code=3)
        self.solve(args=["--hi","43e6"])

    def test_bad_input(self):
        self.solve(radius=-1,code=2)
        self.solve(args=["--lo","0"],code=2)
        self.solve(args=["--model",MODEL],code=2)
        self.solve(args=["--model",MODEL,"--case","absent"],code=2)
