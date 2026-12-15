import json
import math
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent


class SnubberTests(unittest.TestCase):
    def setUp(self):
        self.plan = json.loads((ROOT/"assets/snubber.json").read_text())

    def run_plan(self, expected=0, export=False):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"input.json"
            path.write_text(json.dumps(self.plan))
            args = [sys.executable, ROOT/"scripts/snubber.py", path]
            if export:
                args.extend(["--export", "saved/model.cir"])
            proc = subprocess.run(args, text=True, capture_output=True, cwd=tmp)
            self.assertEqual(proc.returncode, expected, proc.stderr or proc.stdout[:300])
            self.assertNotIn("Traceback", proc.stderr)
            if export:
                text = subprocess.check_output(["ngspice", "-n", "-b", "saved/model.cir"],
                                               cwd=tmp, text=True)
                power = float(re.search(r"pw6_2\s*=\s*(\S+)", text)[1])
                self.assertAlmostEqual(power, .052, delta=.00015)
            if expected != 2:
                return json.loads(proc.stdout)

    def test_select_lowest_resistor_heat(self):
        r = self.run_plan(export=True)
        self.assertEqual((r["evaluated"], r["feasible"], r["unresolved"]), (12, 2, 0))
        self.assertAlmostEqual(r["baseline"]["excursion_v"], 10.483, delta=.02)
        choice = r["selected"]
        self.assertEqual((choice["r_ohm"], choice["c_pf"]), (12, 330))
        self.assertAlmostEqual(choice["excursion_v"], 3.726, delta=.02)
        self.assertAlmostEqual(choice["resistor_mw"], 52, delta=.15)
        self.assertAlmostEqual(choice["cv2f_mw"], 47.52)
        self.assertLess(choice["power_change_mw"], .2)

    def test_half_frequency_and_probe(self):
        del self.plan["measurements"][1]
        self.plan.update(resistors_ohm=[12, 12], capacitors_pf=[330])
        report = self.run_plan()
        self.assertEqual(report["evaluated"], 1)
        m = report["model"]
        self.assertAlmostEqual(m["loaded_pf"], 300/3)
        self.assertAlmostEqual(m["node_pf"], 90)
        self.assertAlmostEqual(m["loop_nh"], 1e9/((2*math.pi*100e6)**2*100e-12))

    def test_no_candidate(self):
        self.plan.update(max_resistor_mw=50, resistors_ohm=[12], capacitors_pf=[330])
        row = self.run_plan(1)
        self.assertIsNone(row["selected"])
        self.assertLess(row["candidates"][0]["power_margin_mw"], 0)

    def test_poor_fit_and_unsettled_cycles(self):
        self.plan.update(resistors_ohm=[12], capacitors_pf=[330])
        self.plan["measurements"][1]["ring_mhz"] = 84
        self.assertGreater(self.run_plan(3)["model"]["max_error_percent"], 1)
        self.plan["measurements"][1]["ring_mhz"] = 70.71
        self.plan.update(switch_khz=25000, resistors_ohm=[1000], capacitors_pf=[10], loop_ohm=.1)
        self.assertGreater(self.run_plan(3)["candidates"][0]["voltage_change_v"], 1)

    def test_invalid(self):
        for field, bad in (("probe_pf", 120), ("switch_khz", 500000), ("resistors_ohm", []),
                           ("capacitors_pf", [-1]), ("measurements", self.plan["measurements"][:1])):
            original = self.plan[field]
            self.plan[field] = bad
            self.run_plan(2)
            self.plan[field] = original
        self.plan["measurements"][-1]["ring_mhz"] = 200
        self.run_plan(2)
