import json
import math
from pathlib import Path
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parent


class BranchSharingTests(unittest.TestCase):
    def test_two_tone_antiresonance(self):
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run(["ngspice", "-n", "-b", ROOT / "assets/cap_share.cir"],
                           cwd=tmp, capture_output=True, check=True)
            rows = [tuple(map(float, line.split()))
                    for line in Path(tmp, "cap_share.dat").read_text().splitlines()]
            self.assertEqual([row[0] for row in rows], [1e6, 2e6, 3e6])
            # At 3 MHz each branch carries more than five times the net current.
            # Summing complex currents in SPICE recovers the unit drive.
            self.assertGreater(min(rows[-1][2:4]), 5)
            for row in rows:
                self.assertAlmostEqual(row[4], 1, delta=1e-9)

            def rms(column):
                # Two orthogonal tones at 1 and 3 MHz, peak currents 2 A and 0.5 A.
                return math.hypot(2 * rows[0][column], 0.5 * rows[-1][column]) / math.sqrt(2)

            proc = subprocess.run(["uv", "run", ROOT / "scripts/cap_share.py",
                                   ROOT / "assets/cap_current.csv", ROOT / "assets/cap_share.json"],
                                  cwd=tmp, capture_output=True, text=True)
            self.assertEqual(proc.returncode, 1, proc.stderr)
            case = json.loads(proc.stdout)["cases"]["nominal"]
            self.assertAlmostEqual(case["rail_rms_mv"], 1000 * rms(1), delta=1e-6)
            for key, column, esr_mohm in (("bulk", 2, 5), ("local", 3, 4)):
                bank = case["banks"][key]
                self.assertAlmostEqual(bank["part_rms_a"], rms(column), delta=1e-7)
                self.assertAlmostEqual(bank["part_loss_mw"], rms(column)**2 * esr_mohm, delta=1e-6)
