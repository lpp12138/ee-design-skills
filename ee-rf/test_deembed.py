import cmath
import json
import math
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent
MODEL = ROOT / "assets/embedded.s2p"
FEED = ROOT / "assets/feed.s2p"


def samples(path):
    return [list(map(float, row.split()))[1:] for row in path.read_text().splitlines()
            if row and row[0] not in "!#"]


class RemovalTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name)
        self.out = self.base / "dut.s2p"

    def remove(self, *args, code=0):
        proc = subprocess.run(["uv", "run", ROOT / "scripts/deembed.py", *args,
                               "--export", self.out], cwd=self.base, capture_output=True, text=True)
        self.assertEqual(proc.returncode, code, proc.stderr or proc.stdout)
        if code == 2:
            self.assertNotIn("Traceback", proc.stderr)
            return proc.stderr
        return json.loads(proc.stdout)

    def test_asymmetric_fixtures(self):
        r = self.remove(MODEL, "--left", FEED, "--right", FEED, "--flip-right", "--max-il-db", "3")
        self.assertLess(r["max_residual"], 1e-12)
        self.assertEqual(r["sampled_status"], "within")
        self.assertAlmostEqual(r["max_noise_gain"], 2.5897133)
        expected = samples(ROOT / "assets/filter.s2p")
        recovered = samples(self.out)
        self.assertEqual(len(recovered), 3)
        for row, target in zip(recovered, expected):
            self.assertEqual(len(row), 8)
            for value, truth in zip(row, target):
                self.assertAlmostEqual(value, truth)
        wrong = self.remove(MODEL, "--left", FEED, "--right", FEED)
        self.assertLess(wrong["max_residual"], 1e-12)
        self.assertGreater(abs(samples(self.out)[1][6]-expected[1][6]), .1)

    def test_zero_transmission_dut_and_one_sided_fixtures(self):
        fixture, measured = self.base / "fixture.s2p", self.base / "meas.s2p"
        fixture.write_text("# Hz S RI R 50\n1e9 0 0 0.5 0 0.25 0 0 0\n")
        measured.write_text("# Hz S RI R 50\n1e9 0.1 0 0 0 0.1 0 0.08 0\n")
        for side in ("--left", "--right"):
            report = self.remove(measured, side, fixture, "--max-il-db", "20", code=1)
            self.assertAlmostEqual(report["max_noise_gain"], 8)
            data = samples(self.out)[0]
            self.assertAlmostEqual(data[0], .8 if side == "--left" else .1)
            self.assertAlmostEqual(data[6], .08 if side == "--left" else .64)
            self.assertAlmostEqual(data[2], 0)
            self.assertAlmostEqual(data[4], .4)

    def test_invalid_fixtures(self):
        dead = self.base / "dead.s2p"
        dead.write_text("# MHz S RI R 50\n2400 0 0 0 0 0 0 0 0\n")
        self.assertIn("Singular", self.remove(MODEL, "--left", dead,
                                             "--lo", "2.4e9", "--hi", "2.4e9", code=2))
        self.assertIn("harmonic", self.remove(MODEL, "--thru", FEED, code=2))
        self.assertFalse(self.out.exists())

    def test_thru_delay(self):
        for name, attenuation in (("thru", 1), ("measured", 0.75)):
            with (self.base / (name+".s2p")).open("w") as f:
                print("# MHz S RI R 50", file=f)
                for i in range(1, 129):
                    s = attenuation*cmath.exp(-2j*math.pi*i/16)
                    print(i, 0, 0, s.real, s.imag, s.real, s.imag, 0, 0, file=f)
        report = self.remove("measured.s2p", "--thru", "thru.s2p")
        self.assertLess(report["thru_split_max_residual"], 1e-8)
        self.assertLess(report["max_residual"], 1e-10)
        self.assertAlmostEqual(report["insertion_loss"]["worst_db"], -20*math.log10(.75))
