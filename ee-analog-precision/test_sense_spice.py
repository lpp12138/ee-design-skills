import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parent


def simulate(folder):
    subprocess.run(["ngspice", "-n", "-b", ROOT/"assets/current_sense.cir"],
                   cwd=folder, capture_output=True, check=True)
    _, temp_c, loss_mw, output_v = map(float, (folder/"current_sense.dat").read_text().split())
    return temp_c, loss_mw, output_v


class SenseSpiceTests(unittest.TestCase):
    def test_hot_shunt(self):
        with tempfile.TemporaryDirectory() as tmp:
            temp_c, loss_mw, output_v = simulate(Path(tmp))
            self.assertGreater(temp_c, 75)
            self.assertAlmostEqual(temp_c-75, 55*loss_mw/1000, delta=1e-6)
            self.assertAlmostEqual(output_v, 1.65 + 50*(loss_mw/8000 + 8*30e-6), delta=1e-7)
            proc = subprocess.run([sys.executable, ROOT/"scripts/current_sense.py",
                                   ROOT/"assets/current_sense.json"],
                                  cwd=tmp, capture_output=True, text=True)
            self.assertEqual(proc.returncode, 1, proc.stderr)
            hot = json.loads(proc.stdout)["installed"]["cases"]["hot"]["nominal"]
            self.assertAlmostEqual(hot["shunt_c"], temp_c, delta=1e-6)
            self.assertAlmostEqual(hot["loss_mw"], loss_mw, delta=1e-6)
            self.assertAlmostEqual(hot["output_v"], output_v, delta=1e-7)
