import cmath
import json
import math
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent


class PsrrTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.cfg = json.loads((ROOT/"assets/psrr.json").read_text())

    def solve(self,code=0,args=()):
        (self.tmp/"input.json").write_text(json.dumps(self.cfg))
        p = subprocess.run([sys.executable,ROOT/"scripts/psrr.py","input.json",*args],
                           cwd=self.tmp,text=True,capture_output=True)
        self.assertEqual(p.returncode,code,p.stderr or p.stdout)
        self.assertNotIn("Traceback",p.stderr)
        if code!=2:
            return json.loads(p.stdout)

    def test_spice_and_sampled_dft(self):
        data = self.solve(1)
        subprocess.check_output(["ngspice","-n","-b",ROOT/"assets/psrr.cir"],cwd=self.tmp)
        samples = []
        with (self.tmp/"error.dat").open() as stream:
            left,x = map(float,next(stream).split())
            for line in stream:
                t,y = map(float,line.split())
                target = len(samples)*1e-6
                if left<=target<=t:
                    samples.append(1e6*(x+(y-x)*(target-left)/(t-left)))
                if len(samples)==100:
                    break
                left,x = t,y
        self.assertEqual(len(samples),100)
        self.assertEqual(len(data["bins"]),2)
        for row in data["bins"]:
            f = row["hz"]
            v = sum(x*cmath.exp(-2j*math.pi*i*f/1e6) for i,x in enumerate(samples))/100
            v *= 1 if row["edge"] else 2
            self.assertAlmostEqual(v.real,row["real_uv"],delta=.001)
            self.assertAlmostEqual(v.imag,row["imag_uv"],delta=.001)
        self.assertAlmostEqual(data["upper_rms_lsb"],.45960313)
        self.assertFalse(data["tones"][-1]["in_band"])

    def test_unknown_phase_and_reversal(self):
        tones = self.cfg["tones"][:2]
        self.cfg["tones"] = tones
        del tones[1]["response_deg"]
        d = self.solve(3)
        self.assertLess(d["lower_spur_uv"],.2)
        self.assertGreater(d["upper_spur_uv"],40)
        tones[1]["response_deg"] = 140
        self.assertLess(self.solve()["upper_spur_uv"],.2)
        self.cfg["tones"] = [tones[0]]
        del tones[0]["response_deg"]
        d = self.solve()
        self.assertEqual(d["lower_spur_uv"],d["upper_spur_uv"])

    def test_nyquist_and_dc(self):
        self.cfg["band_hz"] = [0,500000]
        tone = dict(name="rail",hz=1500000,rail_mv_peak=2,rejection_db=40,rail_deg=60,response_deg=0)
        self.cfg["tones"] = [tone]
        self.assertAlmostEqual(self.solve()["upper_rms_uv"],10)
        tone["hz"] = 1000000
        del tone["rail_deg"]
        d = self.solve()
        self.assertEqual(d["lower_spur_uv"],0)
        self.assertEqual(d["upper_rms_uv"],20)

    def test_signed_modulation_products(self):
        base = dict(hz=980000,rail_mv_peak=5,rail_deg=35,carrier_hz=120000,
                    carrier_deg=10,response_deg=0,rejection_db=60)
        self.cfg["tones"] = [dict(base,name=s,sideband=s) for s in ("lower","upper")]
        d = self.solve()
        self.assertEqual([x["hz"] for x in d["bins"]],[100000,140000])
        self.assertEqual([x["folded_deg"] for x in d["tones"]],[-25,45])
        self.assertAlmostEqual(d["upper_rms_uv"],5)

    def test_pdn_input(self):
        self.cfg = json.loads((ROOT/"assets/psrr-pdn.json").read_text())
        trace = {"points":[{"hz":1200000,"voltage_mv":{"adc":{"real":3,"imag":4}}}]}
        (self.tmp/"trace.json").write_text(json.dumps(trace))
        d = self.solve(args=["--pdn","trace.json"])
        self.assertAlmostEqual(d["upper_spur_uv"],19.905358528)
        self.assertEqual(d["worst_alias_hz"],200000)
        self.cfg["tones"][0]["hz"] = 1200001
        self.solve(2,args=["--pdn","trace.json"])

    def test_bad_config(self):
        self.cfg["band_hz"] = [0,500001]
        self.solve(2)
        self.cfg["band_hz"] = [0,1000]
        self.cfg["tones"][0]["rail_mv_peak"] = -1
        self.solve(2)
