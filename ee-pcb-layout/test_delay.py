import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parent


class DelayTests(unittest.TestCase):
    def run_case(self, *args, rows="", expected=0):
        with tempfile.TemporaryDirectory() as tmp:
            data = ROOT / "assets/delay.csv"
            if rows:
                data = Path(tmp) / "case.csv"
                data.write_text("net,layer,length_mm,ps_per_mm,via_ps,package_ps\n" + rows)
            p = subprocess.run([sys.executable, ROOT / "scripts/delay.py", data,
                                "--limit-ps", "10", *args], capture_output=True, text=True)
            self.assertEqual(p.returncode, expected, p.stderr)
            return json.loads(p.stdout) if expected != 2 else p.stderr

    def test_guide_example(self):
        r = self.run_case("--reserve-ps", "4", expected=1)
        self.assertEqual((r["skew_ps"], r["margin_ps"]), (7, -1))
        self.assertEqual(r["paths"]["A"]["total_ps"], 139)
        self.assertEqual(r["paths"]["A"]["layers_ps"], {"L1": 72, "L3": 52})

    def test_pcb_only(self):
        self.assertEqual(self.run_case("--pcb-only", expected=1)["skew_ps"], 12)

    def test_strobe_and_vias(self):
        rows = "DQ0,L1,5,5,0,0\nDQS,L1,5,5,10,0\nDQ1,L1,5,5,18,0\n"
        self.assertEqual(self.run_case(rows=rows, expected=1)["skew_ps"], 18)
        r = self.run_case("--reference", "DQS", rows=rows)
        self.assertEqual(r["paths"]["DQ0"]["delta_ps"], -10)
        self.assertEqual(r["margin_ps"], 0)

    def test_inconsistent_package(self):
        rows = "DQ0,L1,5,5,0,0\nDQ0,L2,5,5,10,1\n"
        self.assertIn("package_ps", self.run_case(rows=rows, expected=2))

    def test_missing_reference(self):
        self.assertIn("Missing reference", self.run_case("--reference", "DQ", expected=2))
