import json
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent


class PassivityTests(unittest.TestCase):
    def solve(self, path, *args, code=0):
        before = path.read_bytes()
        with tempfile.TemporaryDirectory() as tmp:
            proc = subprocess.run(["uv", "run", ROOT/"scripts/passivity.py", path, *args],
                                  cwd=tmp, text=True, capture_output=True)
        self.assertEqual(proc.returncode, code, proc.stderr or proc.stdout[:250])
        self.assertNotIn("Traceback", proc.stderr)
        self.assertEqual(path.read_bytes(), before)
        if code != 2:
            return json.loads(proc.stdout)

    def test_coherent_witness(self):
        data = self.solve(ROOT/"assets/coherent.s2p", "--trace", "--max-reciprocity", "0", code=1)
        self.assertEqual(data["failed_hz"], [2e9])
        self.assertAlmostEqual(data["max_single_port_ratio"], .72)
        self.assertAlmostEqual(data["max_sigma"], 1.2)
        self.assertAlmostEqual(data["tests"]["power_ratio"]["maximum"], 1.44)
        self.assertEqual(data["tests"]["reciprocity"]["violations"], 0)
        self.assertIsNone(data["tests"]["lossless"]["violations"])
        self.assertEqual(len(data["points"]), 3)
        drive = data["worst_drive"]
        x, y = [complex(w["real"], w["imag"]) for w in drive["inputs"]]
        self.assertAlmostEqual(y/x, -1j)
        self.assertAlmostEqual(abs(x)**2+abs(y)**2, 1)
        for v, w in zip((.6*x+.6j*y, .6j*x-.6*y), drive["outputs"]):
            self.assertAlmostEqual(v, complex(w["real"], w["imag"]))
            self.assertAlmostEqual(abs(v)**2, .72)

    def test_optional_tests_and_limits(self):
        path = ROOT/"assets/coherent.s2p"
        self.assertEqual(self.solve(path, "--hi", "1.9e9")["samples"], 1)
        data = self.solve(path, "--power-tolerance", ".45")
        self.assertEqual(data["raw_excess_samples"], 1)
        self.assertEqual(data["violations"], 0)
        for args in [("--power-tolerance", "-.1"), ("--max-lossless", "nan"),
                     ("--lo", "2.2e9", "--hi", "2.8e9"), ("--lo", "0")]:
            self.solve(path, *args, code=2)

    def test_isolator_passive_but_nonreciprocal_and_lossy(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"isolator.s2p"
            path.write_text("# MHz S RI R 75\n100 0 0 1 0 0 0 0 0\n")
            self.assertEqual(self.solve(path)["z0_ohm"], [75, 75])
            data = self.solve(path, "--max-reciprocity", ".1", "--max-lossless", ".1", code=1)
            self.assertEqual(data["violations"], 1)
            for key in ("reciprocity", "lossless"):
                self.assertEqual(data["tests"][key]["violations"], 1)

    def test_four_port_unitary_and_one_port(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"hybrid.s4p"
            path.write_text("# GHz S RI R 50\n1 " + "".join(
                " ".join(f"{sign*.5} 0" for sign in row)+"\n" for row in
                [(1,1,1,1), (1,-1,1,-1), (1,1,-1,-1), (1,-1,-1,1)]))
            data = self.solve(path, "--max-reciprocity", "0", "--max-lossless", "1e-12")
            self.assertAlmostEqual(data["max_single_port_ratio"], 1)
            self.assertAlmostEqual(data["max_sigma"], 1)
            path = Path(tmp)/"open.s1p"
            path.write_text("# GHz S RI R 50\n1 0 1.01\n")
            self.assertAlmostEqual(self.solve(path, code=1)["tests"]["power_ratio"]["maximum"], 1.0201)

    def test_openems_network(self):
        data = self.solve(ROOT.parent/"ee-pcb-layout/assets/stub-fine.s2p",
                          "--max-reciprocity", ".01", "--max-lossless", ".02")
        self.assertEqual(data["samples"], 321)
        self.assertAlmostEqual(data["tests"]["lossless"]["maximum"], .0113493316)
        self.assertAlmostEqual(data["tests"]["power_ratio"]["maximum"], .9990980118)
