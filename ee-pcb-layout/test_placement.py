import csv
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent


class PlacementTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.cfg = json.loads((ROOT/"assets/placement.json").read_text())
        self.line = json.loads((ROOT/"assets/placement-line.json").read_text())
        self.cfg.update(termination="line.json",installed_mm=15,candidates_mm=[])
        self.line.update(bits="0100",warmup_patterns=0,tolerance_pct=0,candidates_ohm=[],installed_ohm=32)
        self.corner = self.line["corners"]["nominal"]
        self.corner["load_pf"]=0
        self.line["corners"] = {"test":self.corner}

    def run_case(self,code=1):
        (self.folder/"cfg.json").write_text(json.dumps(self.cfg))
        (self.folder/"line.json").write_text(json.dumps(self.line))
        p = subprocess.run([sys.executable,ROOT/"scripts/placement.py","cfg.json","--export","results"],
                           cwd=self.folder,capture_output=True,text=True)
        self.assertEqual(p.returncode,code,p.stderr or p.stdout[-200:])
        self.assertNotIn("Traceback",p.stderr)
        if code!=2:
            return json.loads(p.stdout)

    def test_two_line_first_wave(self):
        case = self.run_case()["installed"]["cases"]["test"]
        self.assertAlmostEqual(case["lead_ps"],96)
        self.assertAlmostEqual(case["post_ps"],224)
        self.assertAlmostEqual(case["reflection"],-32/68)
        root = self.folder/"results"/case["directory"]
        with (root/"wave.csv").open() as f:
            wave = list(csv.DictReader(f))
        def v(t,name):
            return float(min(wave,key=lambda p:abs(float(p["time_s"])*1e12-t))[name])
        first = 1.2*50/68
        second = first*100/132
        self.assertAlmostEqual(v(1140,"pin_v"),first,delta=.001)
        self.assertAlmostEqual(v(1240,"before_v"),first*(1+32/132),delta=.001)
        self.assertAlmostEqual(v(1240,"tx_v"),second,delta=.001)
        self.assertAlmostEqual(v(1460,"voltage_v"),2*second,delta=.001)
        replay = subprocess.run([sys.executable,ROOT/"scripts/eye.py",root/"eye.json"],
                                capture_output=True,text=True)
        self.assertEqual(json.loads(replay.stdout)["aperture_margin_v"],case["aperture_margin_v"])

    def test_position_endpoints(self):
        self.cfg.update(installed_mm=0,candidates_mm=[50])
        d = self.run_case(0)
        self.assertAlmostEqual(d["installed"]["max_rx_v"],1.2,delta=.001)
        self.assertAlmostEqual(d["candidates"][1]["max_rx_v"],1.2*100/68,delta=.001)
        self.assertEqual(d["farthest_tested_mm"],0)

    def test_zero_ohms(self):
        self.cfg.update(candidates_mm=[0,50])
        self.line.update(installed_ohm=0)
        d = self.run_case()
        self.assertIsNone(d["recommended"])
        for r in d["candidates"]:
            self.assertAlmostEqual(r["max_rx_v"],d["installed"]["max_rx_v"],delta=.001)

    def test_joint_selection_and_step(self):
        self.cfg.update(installed_mm=2,candidates_mm=[1])
        self.line.update(installed_ohm=33,candidates_ohm=[36],bits="00101110",warmup_patterns=1)
        self.corner.update(driver_ohm=12,z0_ohm=55,flight_ps=290,edge_ps=70,load_pf=1.5)
        self.line.update(tolerance_pct=1)
        d = self.run_case()
        self.assertEqual(d["recommended"]["series_ohm"],36)
        self.assertEqual(d["best_same_ohm"]["lead_mm"],1)
        self.assertEqual(d["farthest_tested_mm"],1)
        self.line.update(step_ps=.7,candidates_ohm=[])
        refined = self.run_case()
        self.assertAlmostEqual(refined["installed"]["margin_v"],d["installed"]["margin_v"],delta=.002)
        self.assertEqual(refined["farthest_tested_mm"],1)

    def test_invalid(self):
        for bad in [-1,51]:
            self.cfg["installed_mm"]=bad
            self.run_case(2)
