"""Compare exported standards against a direct circuit simulation at the reference plane."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parent


class StandardSpiceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.base = Path(tmp.name)
        subprocess.run(["ngspice", "-n", "-b", ROOT/"assets/standard.cir"],
                       cwd=cls.base, check=True, stdout=subprocess.PIPE)
        rows = (cls.base/"standard.dat").read_text().splitlines()
        cls.ports = [list(map(float, row.split())) for row in rows if row.strip()]

    def check_standard(self, kind, column, **termination):
        frequencies = [1e9 + i*5e8 for i in range(19)]
        cfg = dict(kind=kind, frequency_hz=frequencies, z0_ohm=50,
                   line_ohm=53, delay_ps=28, **termination)
        config = self.base/(kind+".json")
        export = self.base/(kind+".s1p")
        config.write_text(json.dumps(cfg))
        proc = subprocess.run([sys.executable, ROOT/"scripts/standard.py", config, "--export", export],
                              cwd=self.base, capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        rows = [line.partition("!")[0].strip() for line in export.read_text().splitlines()]
        header, *samples = [line for line in rows if line]
        self.assertEqual(header.upper().split()[:5], ["#", "HZ", "S", "RI", "R"])
        self.assertEqual(float(header.split()[5]), 50)
        self.assertEqual(len(samples), len(frequencies))
        self.assertEqual(len(self.ports), len(frequencies))
        for hz, row, raw in zip(frequencies, samples, self.ports):
            with self.subTest(kind=kind, hz=hz):
                frequency, real, imag = map(float, row.split())
                self.assertEqual(frequency, hz)
                self.assertAlmostEqual(raw[0], hz, delta=.001)
                # With a 1 V incident wave the reflected wave equals Vport - 1.
                expected = complex(raw[column], raw[column+1])-1
                self.assertLess(abs(complex(real, imag)-expected), 1e-9)

    def test_open(self):
        self.check_standard("open", 1, capacitance_ff=[55])

    def test_short(self):
        self.check_standard("short", 3, inductance_ph=[40])

    def test_load(self):
        self.check_standard("load", 5, resistance_ohm=49.5)
