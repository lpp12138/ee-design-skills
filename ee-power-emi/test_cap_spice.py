import json
import math
from pathlib import Path
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parent


def simulate(folder):
    subprocess.run(["ngspice", "-n", "-b", ROOT / "assets/cap_current.cir"],
                   cwd=folder, capture_output=True, check=True)
    samples = [tuple(map(float, line.split()))
               for line in (folder / "cap_current.dat").read_text().splitlines()]
    duration = samples[-1][0] - samples[0][0]

    def average(column):
        # Integrate i² and the measured ESR terminal product v*i over two cycles.
        return math.fsum((b[0] - a[0]) * (a[1]*a[column] + b[1]*b[column]) / 2
                         for a, b in zip(samples, samples[1:])) / duration

    return duration, math.sqrt(average(1)), 1000 * average(2)


class CapacitorSpiceTests(unittest.TestCase):
    def test_two_tone_loss(self):
        with tempfile.TemporaryDirectory() as tmp:
            duration, rms, loss = simulate(Path(tmp))
            self.assertAlmostEqual(duration, 2e-6, delta=1e-12)
            self.assertAlmostEqual(rms, math.sqrt((2**2 + 0.5**2)/2), delta=2e-5)
            self.assertAlmostEqual(loss, 42.5, delta=0.001)
            proc = subprocess.run(["uv", "run", ROOT / "scripts/cap_current.py",
                                   ROOT / "assets/cap_current.csv", "--esr-mohm", "20"],
                                  cwd=tmp, capture_output=True, text=True)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            result = json.loads(proc.stdout)
            self.assertAlmostEqual(result["ac_rms_a"], rms, delta=2e-5)
            self.assertAlmostEqual(result["loss_mw"], loss, delta=0.001)
