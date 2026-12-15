"""Independent complex-wave checks for the differential CLI."""
import json
import math
from pathlib import Path
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parent
PAIR = ROOT / "assets/pair.s4p"


class MixedModeTests(unittest.TestCase):
    def measure(self, name, options="", ports="1 2 3 4", board=PAIR, status=0):
        cmd = ["uv", "run", ROOT / "scripts/check.py", "rf", board, "--parameter", name,
               "--complex-trace", *options.split()]
        if ports:
            cmd.extend(["--ports", *ports.split()])
        p = subprocess.run(cmd, text=True, capture_output=True)
        self.assertEqual(p.returncode, status, p.stderr)
        if status == 2:
            self.assertNotIn("Traceback", p.stderr)
            return
        return json.loads(p.stdout)

    def test_signed_wave_sums(self):
        # At 200 MHz the far-end forward block is -j [[.8, .1], [0, .6]].
        for mode, magnitude in [("DD", .65), ("DC", .15), ("CD", .05), ("CC", .75)]:
            with self.subTest(mode=mode):
                r = self.measure("S"+mode+"21", "--lo 2e8 --hi 2e8")
                self.assertEqual(len(r["trace"]), 1)
                t = r["trace"][0]
                self.assertAlmostEqual(t["real"], 0)
                self.assertAlmostEqual(t["imag"], -magnitude)
                self.assertAlmostEqual(t["db"], 20*math.log10(magnitude))
                self.assertAlmostEqual(t["phase_deg"], -90)
                self.assertEqual((r["differential_ohm"], r["common_ohm"]), (100, 25))

    def test_polarity_and_reciprocity(self):
        swapped = self.measure("Sdd21", ports="1 2 4 3")
        self.assertAlmostEqual(swapped["trace"][1]["imag"], .65)
        reverse = self.measure("Sdc12")
        self.assertAlmostEqual(reverse["trace"][1]["imag"], -.05)
        self.assertIsNone(reverse["trace"][0]["phase_deg"])

    def test_nontrivial_permutation(self):
        # Physical file order far+, near+, near-, far-. Positive and negative
        # legs have amplitudes .9 and .5 respectively. Mapping is a 3-cycle.
        with tempfile.TemporaryDirectory() as tmp:
            board = Path(tmp, "alternate.s4p")
            board.write_text("""# MHz S RI R 75
100  0 0 .9 0 0 0 0 0
     .9 0 0 0 0 0 0 0
     0 0 0 0 0 0 .5 0
     0 0 0 0 .5 0 0 0
""")
            r = self.measure("SCD21", "--z0 75", ports="2 3 1 4", board=board)
            self.assertAlmostEqual(r["trace"][0]["real"], .2)
            self.assertEqual((r["differential_ohm"], r["common_ohm"]), (150, 37.5))

    def test_conversion_limit(self):
        r = self.measure("SCD21", "--limit -23", status=1)
        self.assertEqual(r["worst_at"], 300e6)
        self.assertAlmostEqual(r["margin"], -3)
        self.assertEqual(r["violations"], 1)
        self.assertAlmostEqual(self.measure("S31", ports="")["trace"][0]["real"], .8)

    def test_phase_slope(self):
        intervals = self.measure("SDD21")["intervals"]
        self.assertEqual([row["mid_hz"] for row in intervals], [150e6, 250e6])
        for row in intervals:
            self.assertAlmostEqual(row["group_delay_s"], 2.5e-9, places=16)
        self.assertIsNone(self.measure("SCD21")["intervals"][0]["group_delay_s"])

    def test_phase_wrap_and_ambiguity(self):
        with tempfile.TemporaryDirectory() as tmp:
            board = Path(tmp, "phase.s1p")
            board.write_text("# MHz S MA R 50\n100 1 -170\n110 1 170\n130 1 -10\n")
            data = self.measure("S11", ports="", board=board)["intervals"]
            self.assertAlmostEqual(data[0]["group_delay_s"], 20/(360*10e6), places=16)
            self.assertIsNone(data[1]["group_delay_s"])

    def test_ambiguous_input(self):
        self.measure("SDD21", ports="", status=2)
        self.measure("SDD21", ports="1 2 2 4", status=2)
        self.measure("SDD21", board=ROOT / "assets/forward.s2p", status=2)
        self.measure("S21", status=2)
