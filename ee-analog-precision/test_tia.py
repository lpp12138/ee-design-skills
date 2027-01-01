import json
import math
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent


class TIATests(unittest.TestCase):
    def setUp(self):
        self.cfg = json.loads((ROOT/"assets/tia.json").read_text())

    def run_case(self, code=1):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"cfg.json"
            path.write_text(json.dumps(self.cfg))
            p = subprocess.run([sys.executable,ROOT/"scripts/tia.py",path],cwd=tmp,
                               text=True,capture_output=True)
            self.assertEqual(p.returncode, code, p.stderr)
            if code!=2:
                return json.loads(p.stdout)
            self.assertNotIn("Traceback",p.stderr)

    def test_selection_and_distinct_corners(self):
        data = self.run_case()
        self.assertEqual(data["installed"]["failed"],["phase_deg","peak_db"])
        self.assertEqual(data["recommended"]["cap_pf"],2.2)
        self.cfg["installed_pf"] = 2.2
        installed = self.run_case(0)["installed"]
        self.assertEqual(len(installed["cases"]),6)
        self.assertEqual(installed["worst"]["phase_deg"]["case_index"],4)
        self.assertEqual(installed["worst"]["bandwidth_hz"]["case_index"],1)
        self.cfg["max_noise_uv"] = 40
        self.assertIsNone(self.run_case()["recommended"])

    def test_independent_spice(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = subprocess.check_output(["ngspice","-n","-b",ROOT/"assets/tia.cir"],cwd=tmp,text=True)
            rows = [list(map(float,r.split())) for r in Path(tmp,"ac.dat").read_text().splitlines()]
        case = self.run_case()["recommended"]["cases"][4]
        a,b = next((a,b) for a,b in zip(rows,rows[1:]) if a[2]>=0>b[2])
        k = a[2]/(a[2]-b[2])
        self.assertAlmostEqual(case["phase_deg"],a[3]+k*(b[3]-a[3]),delta=.001)
        self.assertAlmostEqual(case["crossover_hz"],a[0]+k*(b[0]-a[0]),delta=3)
        dc = 100000*100000/100001
        a,b = next((a,b) for a,b in zip(rows,rows[1:]) if a[1]>=dc/math.sqrt(2)>b[1])
        self.assertAlmostEqual(case["bandwidth_hz"],a[0]+(b[0]-a[0])*(a[1]-dc/math.sqrt(2))/(a[1]-b[1]),delta=3)
        peak = 20*math.log10(max(r[1] for r in rows)/dc)
        self.assertAlmostEqual(case["peak_db"],peak,delta=.00001)
        measured = float(re.search(r"onoise_total\s*=\s*(\S+)",out)[1])*1e6
        self.assertAlmostEqual(case["noise_uv"],measured,delta=.01)

    def test_shot_noise_scales_as_sqrt_current(self):
        self.cfg.update(dark_na=0,photo_ua=1)
        a = self.run_case()["installed"]["cases"][0]["contributions_uv"]
        self.cfg["photo_ua"] = 4
        b = self.run_case()["installed"]["cases"][0]["contributions_uv"]
        self.assertAlmostEqual(b.pop("shot"),2*a.pop("shot"))
        self.assertEqual(a,b)

    def test_high_q_full_band_thermal(self):
        self.cfg.update(installed_pf=0,feedback_stray_pf=[0,0],candidates_pf=[],diode_pf=[40],
                        photo_ua=0,dark_na=0,en_nv_sqrt_hz=0,in_pa_sqrt_hz=0,band_hz=[1e-6,1e14])
        case = self.run_case()["installed"]["cases"][0]
        # Integral of a unit DC gain second-order low pass over all Hz is 1/(4*b).
        b = (1e5/(2*math.pi*20e6)+1e5*45e-12)/100001
        rms = 1e6*(1e5/100001)*math.sqrt(4*1.380649e-23*300*1e5/(4*b))
        self.assertAlmostEqual(case["noise_uv"],rms,delta=.0001)

    def test_low_band_density(self):
        self.cfg.update(band_hz=[1,2],photo_ua=0,dark_na=0)
        r = self.run_case()["installed"]["cases"][0]
        self.assertAlmostEqual(r["contributions_uv"]["voltage"],.005*1e5/100001,delta=1e-9)
        self.assertEqual(r["contributions_uv"]["shot"],0)

    def test_bounds(self):
        for key,value in [("band_hz",[10,1]),("feedback_stray_pf",[2,1]),("tolerance_pct",100),
                          ("diode_pf",[]),("dc_gain",1)]:
            orig = self.cfg[key]
            self.cfg[key] = value
            self.run_case(2)
            self.cfg[key] = orig

    def test_paired_shunt_spice(self):
        self.cfg = json.loads((ROOT/"assets/tia-shunt.json").read_text())
        installed = self.run_case(0)["installed"]
        self.assertEqual(len(installed["cases"]),4)
        self.assertEqual(installed["worst"]["bandwidth_hz"]["sensor"],"high_bias")
        self.assertEqual(installed["worst"]["noise_uv"]["sensor"],"low_bias")
        case = installed["cases"][0]
        with tempfile.TemporaryDirectory() as tmp:
            out = subprocess.check_output(["ngspice","-n","-b",ROOT/"assets/tia-shunt.cir"],cwd=tmp,text=True)
            rows = [list(map(float,r.split())) for r in Path(tmp,"ac.dat").read_text().splitlines()]
        a,b = next((a,b) for a,b in zip(rows,rows[1:]) if a[2]>=0>b[2])
        k = a[2]/(a[2]-b[2])
        self.assertAlmostEqual(case["phase_deg"],a[3]+k*(b[3]-a[3]),delta=.001)
        self.assertAlmostEqual(case["crossover_hz"],a[0]+k*(b[0]-a[0]),delta=3)
        dc = 1e10/100002
        half = dc/math.sqrt(2)
        a,b = next((a,b) for a,b in zip(rows,rows[1:]) if a[1]>=half>b[1])
        self.assertAlmostEqual(case["bandwidth_hz"],a[0]+(b[0]-a[0])*(a[1]-half)/(a[1]-b[1]),delta=3)
        self.assertAlmostEqual(case["peak_db"],20*math.log10(max(r[1] for r in rows)/dc),delta=.00001)
        measured = float(re.search(r"onoise_total\s*=\s*(\S+)",out)[1])*1e6
        self.assertAlmostEqual(case["noise_uv"],measured,delta=.01)

    def test_shunt_and_voltage_noise(self):
        self.cfg = json.loads((ROOT/"assets/tia-shunt.json").read_text())
        self.cfg["band_hz"] = [1,2]
        for row in self.run_case(0)["installed"]["cases"]:
            shunt = row["sensor"]["shunt_ohm"]
            gain = 1+1e5/shunt
            self.assertAlmostEqual(row["dc_noise_gain"],gain)
            contrib = row["contributions_uv"]
            self.assertAlmostEqual(contrib["shunt"]/contrib["feedback"], math.sqrt(1e5/shunt))
            self.assertAlmostEqual(contrib["voltage"],.005*gain*1e5/(1e5+gain),delta=1e-9)

    def test_shunt_limits_and_invalid_models(self):
        self.cfg = json.loads((ROOT/"assets/tia-shunt.json").read_text())
        self.cfg["max_noise_uv"] = 65
        self.assertIn("noise_uv", self.run_case()["installed"]["failed"])
        for key,value in (("dark_na",1),("diode_pf",[1]),("shunt_ohm",1e6)):
            self.cfg[key] = value
            self.run_case(2)
            del self.cfg[key]
        for bad in (0,False,1):
            self.cfg["diode_cases"]["low_bias"]["shunt_ohm"] = bad
            self.run_case(2)

    def test_shunt_project(self):
        verify = ROOT.parent/"ee-sim-verify"
        with tempfile.TemporaryDirectory() as tmp:
            p = subprocess.run([sys.executable,verify/"scripts/project.py",verify/"assets/tia-shunt.json",
                                "--out","check"],cwd=tmp,capture_output=True,text=True)
            self.assertEqual(p.returncode,0,p.stderr or p.stdout)
            text = Path(tmp,"check.md").read_text()
            self.assertIn("最高噪声工况 low_bias",text)
            self.assertIn("最小带宽工况 high_bias",text)
