import cmath
import json
import math
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT=Path(__file__).resolve().parent
ASSETS=ROOT/"assets"
sys.path.insert(0,str(ROOT/"scripts"))
import match_bounds
sys.path.pop(0)


class MatchBoundsTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp=Path(tmp.name)
        self.cfg=json.loads((ASSETS/"match-loss.json").read_text())

    def run_match(self,code,radius=.01):
        source=subprocess.run(["uv","run",ROOT/"scripts/feed.py",ASSETS/"fed.s1p",ASSETS/"feed.s2p",
                               "--error",str(radius),"--min-rl-db","10"],capture_output=True,text=True)
        self.assertEqual(source.returncode,1,source.stderr)
        (self.tmp/"feed.json").write_text(source.stdout)
        (self.tmp/"input.json").write_text(json.dumps(self.cfg))
        proc=subprocess.run(["uv","run",ROOT/"scripts/match_loss.py","input.json","--feed-report","feed.json"],
                            cwd=self.tmp,capture_output=True,text=True)
        self.assertEqual(proc.returncode,code,proc.stderr or proc.stdout[-200:])
        return json.loads(proc.stdout)

    def test_power_and_return_bounds_from_raw_measurement(self):
        self.cfg["installed"]="two_parts"
        d=self.run_match(3)
        self.assertTrue(d["incomplete"])
        self.assertEqual(d["recommended"],"alternate")
        point=d["installed"]["return_bound"]
        self.assertIn("return_loss",point["uncertain"])
        # Direct impedances and real load power, sampled on the original VNA error circle.
        w=math.tau*point["hz"]
        l,c=point["values"]
        measured=next(complex(*map(float,line.split()[1:])) for line in
            (ASSETS/"fed.s1p").read_text().splitlines()[2:] if float(line.split()[0])==point["hz"])
        rls,powers=[],[]
        for i in range(16384):
            offset=measured+.01*cmath.exp(1j*math.tau*i/16384)-.05
            g=offset/(.64+.3*offset)
            load_y=(1-g)/(1+g)/50
            parallel=1/(load_y+1/(.8+1j*w*l*1e-9)+1j*w*.08e-12)
            series=.12+1j*w*.15e-9+1/(1j*w*c*1e-12)
            zin=series+parallel
            rls.append(-20*math.log10(abs((zin-50)/(zin+50))))
            powers.append(100*4*50*abs(parallel/(zin+50))**2*load_y.real)
        for field,samples in [("rl_db",rls),("delivered_pct",powers)]:
            self.assertAlmostEqual(point["min_"+field],min(samples),places=6)
            self.assertAlmostEqual(point["max_"+field],max(samples),places=6)

    def test_zero_radius_and_known_excess(self):
        p=self.run_match(1,0)["installed"]["delivery_bound"]
        self.assertEqual(p["min_delivered_pct"],p["delivered_pct"])
        self.cfg["installed"]="alternate"
        d=self.run_match(0)
        self.assertAlmostEqual(d["installed"]["delivery_bound"]["min_delivered_pct"],96.388583237)

    def test_interior_optimum_and_passive_boundary(self):
        # Matched 6.02 dB attenuator, maximum power occurs at g=0 inside the disk.
        d=match_bounds.bounds(2,0,0,.5,.05j,.2)
        self.assertAlmostEqual(d["max_delivered_pct"],25)
        self.assertAlmostEqual(d["min_delivered_pct"],25*(1-.25**2))
        self.assertAlmostEqual(d["max_rl_db"],300)
        edge=match_bounds.bounds(1,0,0,1,.95,.1)
        self.assertTrue(edge["conservative"])
        self.assertEqual(edge["min_delivered_pct"],0)
        self.assertAlmostEqual(edge["max_delivered_pct"],100*(1-.85**2))

    def test_inconsistent_disk(self):
        item=dict(hz=1e9,gamma=dict(real=.2,imag=0),center=dict(real=.5,imag=0),radius=.1)
        with self.assertRaises(ValueError):
            match_bounds.samples(dict(z0_ohm=50,points=[item]))
