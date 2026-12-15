import csv
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent


class TerminationTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.cfg = json.loads((ROOT/"assets/termination.json").read_text())
        self.cfg.update(bits="0100",tolerance_pct=0,warmup_patterns=0,candidates_ohm=[],reference_delay_ps=320)
        self.line = self.cfg["corners"]["nominal"]
        self.cfg["corners"] = {"line":self.line}

    def run_case(self,code=1):
        path = self.folder/"input.json"
        path.write_text(json.dumps(self.cfg))
        proc = subprocess.run([sys.executable,ROOT/"scripts/termination.py",path,"--export",self.folder],
                              text=True,capture_output=True,cwd=self.folder)
        self.assertEqual(proc.returncode,code,proc.stderr)
        self.assertNotIn("Traceback",proc.stderr)
        if code!=2:
            return json.loads(proc.stdout)

    def test_open_receiver_bounce(self):
        self.line.update(load_pf=0)
        result = self.run_case()["installed"]["cases"]["line"]
        self.assertAlmostEqual(result["reflection"],-32/68)
        with (self.folder/"r0_c0/wave.csv").open() as f:
            data = list(csv.DictReader(f))
        def voltage(ps,key="voltage_v"):
            return float(min(data,key=lambda x:abs(float(x["time_s"])*1e12-ps))[key])
        initial = 1.2*50/68
        self.assertAlmostEqual(voltage(1200,"tx_v"),initial,delta=.001)
        self.assertAlmostEqual(voltage(1200),0,delta=.001)
        self.assertAlmostEqual(voltage(1600),2*initial,delta=.001)
        self.assertAlmostEqual(voltage(2150),2*initial*(1-32/68),delta=.001)

    def test_match_and_replay(self):
        self.line.update(load_pf=0)
        self.cfg.update(installed_ohm=32)
        result = self.run_case(0)["installed"]["cases"]["line"]
        self.assertEqual(result["reflection"],0)
        self.assertAlmostEqual(result["max_rx_v"],1.2,delta=.001)
        export = self.folder/"r0_c0"
        self.assertTrue((export/"eye.svg").exists())
        self.assertIn("Tline",(export/"line.cir").read_text())
        eye = json.loads(subprocess.check_output([sys.executable,ROOT/"scripts/eye.py",export/"eye.json"]))
        self.assertEqual(eye["aperture_margin_v"],result["aperture_margin_v"])

    def test_shifted_reference(self):
        self.cfg.update(installed_ohm=32,reference_delay_ps=0)
        data = self.run_case()
        self.assertIsNone(data["recommended"])
        self.assertEqual(data["installed"]["cases"]["line"]["failed"],["aperture"])

    def test_voltage_and_aperture_independent(self):
        self.cfg.update(installed_ohm=15)
        self.cfg["corners"]["line"].update(driver_ohm=12,z0_ohm=55,edge_ps=70,load_pf=1.5)
        result = self.run_case()["installed"]
        self.assertGreater(result["aperture_margin_v"],0)
        self.assertLess(result["margin_v"],0)
        self.assertGreater(result["max_rx_v"],1.36)

    def test_matched_rc_ramp(self):
        self.cfg.update(installed_ohm=32)
        self.run_case(0)
        import math
        with (self.folder/"r0_c0/wave.csv").open() as f:
            samples = list(csv.DictReader(f))
        # At matched source, the line drives C through Z0 after a pure delay.
        for row in samples:
            t = float(row["time_s"])*1e12-1320
            if 100<=t<=900:
                expected = 1.2*(1-(1-math.exp(-1))*math.exp(-(t-100)/100))
                self.assertAlmostEqual(float(row["voltage_v"]),expected,delta=.002)

    def test_tolerance_extremes(self):
        self.cfg.update(tolerance_pct=5,installed_ohm=32)
        data = self.run_case(0)["installed"]
        self.assertEqual(set(data["cases"]),{"line_lo","line_hi"})
        self.assertAlmostEqual(data["cases"]["line_lo"]["actual_ohm"],30.4)
        self.assertAlmostEqual(data["cases"]["line_hi"]["actual_ohm"],33.6)
        self.assertEqual(data["margin_v"],min(x["margin_v"] for x in data["cases"].values()))

    def test_invalid(self):
        for key,value in (("step_ps",0),("candidates_ohm",[-10]),("bits","011X"),("corners",{})):
            old = self.cfg[key]
            self.cfg[key] = value
            self.run_case(2)
            self.cfg[key] = old
