import cmath
import json
import math
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent
ASSETS = ROOT/"assets"


class FeedTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.measured = ASSETS/"fed.s1p"
        self.fixture = ASSETS/"feed.s2p"

    def solve(self,code,*args,limit=10,error=.01):
        p = subprocess.run(["uv","run",ROOT/"scripts/feed.py",self.measured,self.fixture,
                            "--min-rl-db",str(limit),"--error",str(error),*args],
                           cwd=self.tmp,capture_output=True,text=True)
        self.assertEqual(p.returncode,code,p.stderr or p.stdout[-300:])
        self.assertNotIn("Traceback",p.stderr)
        if code!=2:
            return json.loads(p.stdout)

    def test_roundtrip_to_match(self):
        r = self.solve(1,"--export","load.s1p")
        self.assertEqual(len(r["failed_hz"]),3)
        self.assertGreater(r["worst_input_db"],11)
        self.assertLess(r["max_residual"],1e-14)
        self.assertAlmostEqual(r["worst_nominal_db"],5.76754126)
        out = subprocess.check_output(["uv","run",ROOT/"scripts/match.py","load.s1p",
                                       "--candidate","SL:2"],cwd=self.tmp)
        self.assertAlmostEqual(json.loads(out)["baseline"]["worst_db"],-r["worst_nominal_db"])
        for row,line in zip(r["points"],(ASSETS/"load.s1p").read_text().splitlines()[2:]):
            _,re,im=map(float,line.split())
            self.assertAlmostEqual(row["gamma"]["real"],re)
            self.assertAlmostEqual(row["gamma"]["imag"],im)
        self.assertEqual(self.solve(3,limit=5.7)["unconfirmed_hz"],[2.4e9])
        self.assertFalse(self.solve(0,limit=5)["incomplete"])

    def synthetic(self,fixture,gamma):
        self.measured = self.tmp/"port.s1p"
        self.fixture = self.tmp/"device.s2p"
        for path,s in [(self.measured,[gamma]),(self.fixture,fixture)]:
            path.write_text("# Hz S RI R 50\n1e9 "+" ".join(str(v) for z in s for v in (z.real,z.imag))+"\n")

    def test_complex_disk_and_flip(self):
        a,rev,fwd,b=.1+.05j,.55-.1j,.65+.15j,-.2+.08j
        load=.34-.17j
        m=a+rev*fwd*load/(1-b*load)
        self.synthetic([b,rev,fwd,a],m)
        r=self.solve(3,"--flip",limit=8.4,error=.025)["points"][0]
        self.assertAlmostEqual(r["gamma"]["real"],load.real)
        self.assertAlmostEqual(r["gamma"]["imag"],load.imag)
        # Numerically invert the measurement circle independently.
        values=[]
        for i in range(16384):
            x=m+.025*cmath.exp(1j*math.tau*i/16384)-a
            values.append(-20*math.log10(abs(1/(b+rev*fwd/x))))
        self.assertAlmostEqual(r["min_rl_db"],min(values),places=6)
        self.assertAlmostEqual(r["max_rl_db"],max(values),places=6)

    def test_singular_and_nonpassive(self):
        for fixture,m in [([0,0,.5,0],.1),([0,.1,.1,.5],-.019),([0,.2,.2,0],.08)]:
            self.synthetic(fixture,m)
            r=self.solve(3,"--export","bad.s1p")
            self.assertIsNone(r["exported"])
            self.assertFalse((self.tmp/"bad.s1p").exists())
            self.assertEqual(r["frequency_hz"],[])

    def test_matched_cable(self):
        self.synthetic([0,.5j,.5j,0],-.125)
        d=self.solve(1,error=0)
        self.assertAlmostEqual(d["max_noise_gain"],4)
        self.assertAlmostEqual(d["worst_input_db"]-d["worst_nominal_db"],-40*math.log10(.5))
        self.assertAlmostEqual(d["worst_lower_db"],d["worst_nominal_db"])

    def test_interpolation_and_invalid_inputs(self):
        self.solve(2,error=-1)
        self.solve(2,"--export",self.measured)
        self.fixture=self.tmp/"sparse.s2p"
        lines=(ASSETS/"feed.s2p").read_text().splitlines()
        self.fixture.write_text("\n".join(lines[:3]+lines[-1:])+"\n")
        self.solve(2)
        d=self.solve(1,"--interpolate")
        self.assertEqual(d["inputs"]["fixture"]["interpolated_hz"],[2.45e9])
