import csv
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent
ASSETS = ROOT/"assets"


class DifferentialTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.cfg = json.loads((ASSETS/"differential.json").read_text())
        self.cfg["network"] = str(ASSETS/"differential.s4p")
        self.pair = self.cfg["differential"]

    def run_case(self,code=1):
        path = self.tmp/"input.json"
        path.write_text(json.dumps(self.cfg))
        r = subprocess.run(["uv","run",ROOT/"scripts/channel.py",path,"--export",self.tmp],
                           cwd=self.tmp,capture_output=True,text=True)
        self.assertEqual(r.returncode,code,r.stderr)
        self.assertNotIn("Traceback",r.stderr)
        if code!=2:
            return json.loads(r.stdout)

    def test_common_excursion_only(self):
        r = self.run_case()
        self.assertEqual(r["differential_status"],"within")
        self.assertLess(r["common"]["margin_v"],-.1)
        eye = json.loads(subprocess.check_output([sys.executable,ROOT/"scripts/eye.py",self.tmp/"eye.json"]))
        self.assertAlmostEqual(eye["aperture_margin_v"],r["aperture_margin_v"])
        self.pair["negative_skew_ps"] = -60
        self.assertGreater(self.run_case(0)["common"]["margin_v"],0)

    def test_pin_limit_only(self):
        self.pair.update(min_common_v=0,max_common_v=2,pin_range_v=[1.05,1.6])
        r = self.run_case()
        self.assertGreater(r["common"]["margin_v"],0)
        self.assertEqual(r["differential_status"],"within")
        self.assertLess(r["pins"]["margin_v"],0)
        del self.pair["pin_range_v"]
        self.assertIsNone(self.run_case(0)["pins"]["margin_v"])

    def test_port_polarity(self):
        self.pair.update(ports=[1,3,4,2],min_common_v=0,max_common_v=2)
        r = self.run_case()
        self.assertEqual(r["differential_status"],"over")
        self.assertLess(r["eye_height_v"],0)
        self.assertGreater(r["common"]["margin_v"],0)

    def test_balanced_coupled_line(self):
        self.cfg.update(network=str(ROOT.parent/"ee-rf/assets/modal.s4p"),
                        stop_hz=5e9,reference_delay_ps=76)
        self.pair.update(source_ohm=[45,45],load_pf=[0,0],bridge_ohm=90,negative_skew_ps=0)
        r = self.run_case(0)
        self.assertAlmostEqual(r["common"]["peak_to_peak_v"],0)
        self.assertAlmostEqual(r["common"]["min_v"],1.2)
        self.assertAlmostEqual(r["eye_height_v"],.8,delta=.02)

    def test_unbalanced_dc(self):
        self.cfg["bits"]="0001"
        self.run_case()
        with (self.tmp/"wave.csv").open() as stream:
            rows = list(csv.DictReader(stream))[:-1]
        def mean(key):
            return sum(float(row[key]) for row in rows)/len(rows)
        # Open-circuit means are 1.0 and 1.4 V, giving 2 mA from N to P.
        self.assertAlmostEqual(mean("plus_v"),1+.002*45)
        self.assertAlmostEqual(mean("minus_v"),1.4-.002*55)
        self.assertAlmostEqual(mean("common_v"),1.19)

    def test_spice_load_bridge(self):
        self.run_case()
        subprocess.run(["ngspice","-n","-b",ASSETS/"differential.cir"],cwd=self.tmp,
                       capture_output=True,check=True)
        samples = [tuple(map(float,s.split())) for s in (self.tmp/"pair.dat").read_text().splitlines()]
        i = 0
        with (self.tmp/"wave.csv").open() as f:
            rows = list(csv.DictReader(f))
        self.assertEqual(len(rows),1025)
        for row in rows:
            t = 12.3e-9+float(row["time_s"])
            while samples[i+1][0]<t:
                i+=1
            (a,x,y),(b,u,v) = samples[i:i+2]
            p,n = x+(u-x)*(t-a)/(b-a),y+(v-y)*(t-a)/(b-a)
            for key,expected in (("plus_v",p),("minus_v",n),("voltage_v",p-n),("common_v",(p+n)/2)):
                self.assertAlmostEqual(float(row[key]),expected,delta=.003)

    def test_bad_inputs(self):
        for key,value in (("ports",[1,1,2,3]),("bridge_ohm",0),("load_pf",[-1,0]),("min_common_v",2)):
            old = self.pair[key]
            self.pair[key] = value
            self.run_case(2)
            self.pair[key] = old
