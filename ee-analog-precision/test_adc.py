import json
from pathlib import Path
import subprocess
import sys
import unittest


class TestADC(unittest.TestCase):
    def run_adc(self, extra="", status=0):
        cmd = [sys.executable, str(Path(__file__).parent / "scripts" / "adc.py")]
        cmd += "--bits 12 --span-v 1 --r-ohm 1000 --c-pf 100 --acq-ns 1000".split()
        proc = subprocess.run(cmd + extra.split(), capture_output=True, text=True)
        self.assertEqual(proc.returncode, status, proc.stderr)
        if status != 2:
            return json.loads(proc.stdout)

    def test_full_step(self):
        r = self.run_adc()
        self.assertAlmostEqual(r["required_ns"], 901.0913, places=4)
        self.assertAlmostEqual(r["residual_uv"], 45.39993, places=5)
        self.assertIsNone(r["noise_rms_uv"])

    def test_error_sources(self):
        r = self.run_adc("--bound-uv 60 --bound-uv 20 --noise-uv 3 --noise-uv 4", 1)
        self.assertEqual(r["noise_rms_uv"], 5)
        self.assertAlmostEqual(r["margin_uv"], -3.32962, places=4)
        self.assertGreater(r["required_ns"], 1000)

    def test_infeasible(self):
        self.assertIsNone(self.run_adc("--bound-uv 125", 1)["required_ns"])

    def test_no_transition(self):
        self.assertEqual(self.run_adc("--step-v 0 --acq-ns 0")["required_ns"], 0)

    def test_invalid(self):
        for arg in ("--span-v 0", "--c-pf nan", "--r-ohm -1", "--bits 0"):
            self.run_adc(arg, 2)
