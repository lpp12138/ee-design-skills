import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent
ASSETS = ROOT / "assets"


class BusTests(unittest.TestCase):
    def setUp(self):
        self.cfg = json.loads((ASSETS / "i2c.json").read_text())

    def run_case(self, code=0, scope=None):
        with tempfile.TemporaryDirectory() as temp:
            config = Path(temp, "bus.json")
            config.write_text(json.dumps(self.cfg))
            cmd = [sys.executable, ROOT / "scripts/i2c.py", config]
            if scope is not None:
                capture = Path(temp, "data.csv")
                capture.write_text(scope)
                cmd += ["--scope", capture, "--vdd", "3.3"]
            proc = subprocess.run(cmd, capture_output=True, text=True)
            self.assertEqual(proc.returncode, code, proc.stderr)
            return json.loads(proc.stdout) if code != 2 else proc.stderr

    def test_ngspice_parallel_corner(self):
        row = self.run_case()["design"]["sda"]
        self.assertAlmostEqual(row["equivalent_ohm"], 2350)
        out = subprocess.check_output(["ngspice", "-b", ASSETS / "i2c.cir"], text=True)
        measured = float(re.search(r"rise_s\s*=\s*(\S+)", out)[1]) * 1e9
        self.assertAlmostEqual(row["rise_max_ns"], measured, delta=0.01)

    def test_impossible_and_parallel_sink(self):
        self.cfg["sda"].update(cb_pf=[80, 400], pullups_ohm=[1800, 1800])
        row = self.run_case(1)["design"]["sda"]
        self.assertFalse(row["feasible"])
        self.assertGreater(row["nominal_min_ohm"], row["nominal_max_ohm"])
        self.assertIn("sink", row["violations"])

    def test_modes(self):
        self.cfg["scl"]["cb_pf"] = [5, 120]
        self.assertIn("rise_min", self.run_case(1)["design"]["scl"]["violations"])
        self.cfg["mode"] = "standard"
        self.run_case()
        self.cfg["mode"] = "fast-plus"
        self.assertIn("rise_max", self.run_case(1)["design"]["scl"]["violations"])

    def test_capture_overrides_estimate(self):
        report = self.run_case(1, (ASSETS / "i2c.csv").read_text())
        self.assertEqual(report["design"]["sda"]["status"], "within")
        self.assertAlmostEqual(report["scope"]["sda"]["rise"]["worst_ns"], 350)
        self.assertFalse(report["incomplete"])

    def test_fast_fall_and_incomplete(self):
        capture = "time_s,scl_v,sda_v\n0,3.3,0\n1e-8,1.65,0\n2e-8,0,0\n"
        report = self.run_case(1, capture)
        self.assertTrue(report["incomplete"])
        self.assertEqual(report["scope"]["scl"]["fall"]["status"], "over")
        self.cfg["mode"] = "standard"
        self.run_case(3, capture)

    def test_bad_inputs(self):
        for invalid in (dict(cb_pf=[120, 20]), dict(tolerance_pct=100),
                        dict(pullups_ohm=[]), dict(iol_ma=0)):
            with self.subTest(invalid):
                self.setUp()
                self.cfg["sda"].update(invalid)
                self.assertIn("error:", self.run_case(2))
