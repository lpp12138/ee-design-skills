import csv
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent
ASSETS = ROOT/"assets"


class ChannelTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.cfg = json.loads((ASSETS/"channel.json").read_text())
        self.network = self.tmp/"channel.s2p"
        self.lines = (ASSETS/"channel.s2p").read_text().splitlines()
        self.network.write_text("\n".join(self.lines)+"\n")

    def run_case(self,code=1):
        path = self.tmp/"input.json"
        path.write_text(json.dumps(self.cfg))
        proc = subprocess.run(["uv","run",ROOT/"scripts/channel.py",path,"--export",self.tmp],
                              cwd=self.tmp,capture_output=True,text=True)
        self.assertEqual(proc.returncode,code,proc.stderr)
        self.assertNotIn("Traceback",proc.stderr)
        if code!=2:
            return json.loads(proc.stdout)

    def test_replay_and_timing(self):
        r = self.run_case()
        self.assertEqual(len(r["windows_ui"]),2)
        self.assertEqual(r["worst"]["bit_index"],4)
        self.assertGreater(r["sample_margin_v"],0)
        self.assertLess(r["hold_margin_ps"],-39)
        self.assertLess(r["reduced_band_delta_mv"],.05)
        p = subprocess.run([sys.executable,ROOT/"scripts/eye.py",self.tmp/"eye.json"],capture_output=True)
        self.assertEqual(p.returncode,1)
        self.assertAlmostEqual(json.loads(p.stdout)["aperture_margin_v"],r["aperture_margin_v"])
        self.cfg["sample_ui"] = r["best_sample_ui"]
        self.assertGreater(self.run_case(0)["aperture_margin_v"],0)

    def test_spice(self):
        self.run_case()
        subprocess.run(["ngspice","-n","-b",ASSETS/"channel.cir"],cwd=self.tmp,check=True,capture_output=True)
        raw = [tuple(map(float,line.split())) for line in (self.tmp/"channel.dat").read_text().splitlines()]
        errors = []
        i = 0
        with (self.tmp/"wave.csv").open() as f:
            for row in csv.DictReader(f):
                t = 16.32e-9+float(row["time_s"])
                while raw[i+1][0]<t:
                    i+=1
                (a,x),(b,y) = raw[i:i+2]
                errors.append(abs(float(row["voltage_v"])-(x+(y-x)*(t-a)/(b-a))))
        self.assertEqual(len(errors),2049)
        self.assertLess(max(errors),.003)

    def test_mismatched_through(self):
        self.network.write_text("# Hz S RI R 50\n0 0 0 1 0 1 0 0 0\n20000000000 0 0 1 0 1 0 0 0\n")
        self.cfg.update(source_ohm=20,load_ohm=80,load_pf=0,reference_delay_ps=0)
        r = self.run_case(0)
        self.assertAlmostEqual(r["dc_gain"],.8)
        self.assertAlmostEqual(r["high_min_v"],.96,delta=.002)
        self.assertEqual(r["interpolated"],159)
        self.cfg.update(source_ohm=50,load_ohm=50)
        self.assertAlmostEqual(self.run_case()["dc_gain"],.5)

    def test_explicit_dc(self):
        r = self.run_case()
        self.network.write_text("\n".join(self.lines[:2]+self.lines[3:])+"\n")
        self.run_case(2)
        self.cfg["dc_s"] = [[1/21,20/21],[20/21,1/21]]
        replacement = self.run_case()
        self.assertEqual(replacement["dc_source"],"specified")
        self.assertAlmostEqual(replacement["eye_height_v"],r["eye_height_v"])

    def test_spectral_bounds(self):
        for key,value in [("stop_hz",21e9),("samples_per_ui",40),("edge_ps",1000),("bits","000")]:
            old = self.cfg[key]
            self.cfg[key] = value
            self.run_case(2)
            self.cfg[key] = old
