import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent


class IsolationTests(unittest.TestCase):
    def setUp(self):
        self.cfg = json.loads((ROOT/"assets/isolation.json").read_text())
        self.cfg.update(installed_ohm=47,candidates_ohm=[],loads_pf=[470])

    def run_case(self, code=0):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"input.json"
            path.write_text(json.dumps(self.cfg))
            result = subprocess.run([sys.executable,ROOT/"scripts/isolation.py",path], cwd=tmp,
                                    text=True,capture_output=True)
            self.assertEqual(result.returncode,code,result.stderr)
            if code != 2:
                return json.loads(result.stdout)
            self.assertNotIn("Traceback",result.stderr)

    def test_feedback_against_open_loop_spice(self):
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run(["ngspice","-n","-b",ROOT/"assets/isolation.cir"],cwd=tmp,
                           check=True,capture_output=True)
            rows = [list(map(float,row.split())) for row in Path(tmp,"loop.dat").read_text().splitlines()]
        for mode,index,code in [("pin",1,0),("load",3,1)]:
            self.cfg["feedback"] = mode
            case = self.run_case(code)["installed"]["worst_phase"]
            a,b = next((x,y) for x,y in zip(rows,rows[1:]) if x[index]>=0>y[index])
            k = a[index]/(a[index]-b[index])
            self.assertAlmostEqual(case["crossover_hz"],a[0]+k*(b[0]-a[0]),delta=10)
            self.assertAlmostEqual(case["phase_deg"],a[index+1]+k*(b[index+1]-a[index+1]),delta=.001)

    def test_full_sweep(self):
        self.cfg = json.loads((ROOT/"assets/isolation.json").read_text())
        result = self.run_case(1)
        self.assertEqual(result["recommended"]["iso_ohm"],47)
        self.assertEqual(result["candidates"][3]["cases"][0]["failed"],["overshoot"])
        self.assertEqual(result["candidates"][5]["cases"][0]["failed"],["dc"])
        self.assertIsNone(result["installed"]["cases"][-1]["settle_ns"])

    def test_step_refinement_and_nodes(self):
        before = self.run_case()["installed"]["worst_phase"]
        self.cfg["step_ns"] /= 4
        after = self.run_case()["installed"]["worst_phase"]
        self.assertAlmostEqual(before["overshoot_pct"],after["overshoot_pct"],delta=.01)
        self.assertAlmostEqual(before["settle_ns"],after["settle_ns"],delta=.6)
        self.assertGreater(after["pin_overshoot_pct"],11)
        self.assertLess(after["overshoot_pct"],6.1)

    def test_zero_series_feedback_equivalence(self):
        self.cfg["installed_ohm"] = 0
        pin = self.run_case(1)["installed"]
        self.cfg["feedback"] = "load"
        self.assertEqual(pin,self.run_case(1)["installed"])

    def test_unstable(self):
        self.cfg.update(second_pole_hz=2e6,feedback="load",loads_pf=[1500])
        data = self.run_case(1)
        self.assertIsNone(data["recommended"])
        case = data["installed"]["worst_phase"]
        self.assertIn("unstable",case["failed"])
        self.assertIsNone(case["overshoot_pct"])
        self.assertLess(case["phase_deg"],0)

    def test_bad_setup(self):
        for k,v in [("loads_pf",[]),("feedback","unknown"),("step_ns",0),("settle_band_pct",100)]:
            value = self.cfg[k]
            self.cfg[k] = v
            self.run_case(2)
            self.cfg[k] = value
