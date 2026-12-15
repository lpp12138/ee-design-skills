import json
import math
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent
MODEL = ROOT/"assets/modal.s4p"
MASK = ROOT/"assets/coupling.csv"


class CouplingTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.tmp = Path(temp.name)
        self.mask = self.tmp/"mask.csv"
        self.mask.write_text("hz,next_db,fext_db\n0,-20,-20\n5e9,-20,-20\n")

    def solve(self, path=MODEL, mask=MASK, ports="1234", code=0, extra=()):
        proc = subprocess.run(["uv","run",ROOT/"scripts/coupling.py",path,mask,"--ports",*ports,*extra],
                              cwd=self.tmp, capture_output=True, text=True)
        self.assertEqual(proc.returncode, code, proc.stderr or proc.stdout[:200])
        self.assertNotIn("Traceback", proc.stderr)
        if code != 2:
            return json.loads(proc.stdout)

    def test_mask_peak_and_worst_differ(self):
        data = self.solve(code=1, extra=["--trace"])
        self.assertEqual(data["violations"], 13)
        self.assertEqual(data["samples"], 20)
        near = data["paths"]["forward_next"]
        self.assertEqual(near["peak_hz"], 3.25e9)
        self.assertEqual(near["worst_hz"], 3e9)
        self.assertAlmostEqual(near["limit_db"], -22+2/3)
        self.assertAlmostEqual(near["margin_db"], -1.27579722)
        self.assertEqual(data["paths"]["reverse_fext"]["failed_hz"], [4.25e9, 4.5e9, 4.75e9])
        self.assertEqual(len(near["points"]), 20)

    def test_asymmetric_port_permutation(self):
        path = self.tmp/"asym.s4p"
        rows = "0 0 0 0 0 .01 .1 0\n0 0 0 0 .2 0 .05 0\n"+"0 0 "*8+"\n"
        path.write_text("# Hz S RI R 50\n"+"".join(f"{f} {rows}" for f in [0,5e9]))
        data = self.solve(path, self.mask, "3412", code=1)
        for key, port, value in zip(("forward_next","forward_fext","reverse_next","reverse_fext"),
                                    ("S13","S23","S24","S14"), (.01,.2,.05,.1)):
            row = data["paths"][key]
            self.assertEqual(row["parameter"], port)
            self.assertAlmostEqual(row["peak_db"], 20*math.log10(value))
            self.assertEqual(len(row["failed_hz"]), 2 if value > .1 else 0)

    def test_coverage(self):
        self.assertFalse(self.solve(mask=self.mask, extra=["--max-gap-hz","250e6"])["incomplete"])
        self.solve(mask=self.mask, extra=["--max-gap-hz","200e6"], code=3)
        self.assertTrue(self.solve(extra=["--max-gap-hz","200e6"], code=1)["incomplete"])
        self.mask.write_text("hz,next_db,fext_db\n0,-20,-20\n1.1e9,-20,-20\n6e9,-20,-20\n")
        self.assertEqual(self.solve(mask=self.mask, code=3)["missing_mask_hz"], [1.1e9,6e9])

    def test_zero_coupling_and_lossless_modes(self):
        path = self.tmp/"uncoupled.s4p"
        path.write_bytes(subprocess.check_output([sys.executable,ROOT/"scripts/modal_line.py","--even","52","81",
                                                 "--odd","52","81","--stop-hz","5e9","--steps","4"]))
        for entry in self.solve(path, self.mask)["paths"].values():
            self.assertIsNone(entry["peak_db"])
            self.assertEqual(entry["failed_hz"], [])
        subprocess.run(["uv","run",ROOT/"scripts/passivity.py",MODEL,"--max-lossless","1e-12",
                        "--max-reciprocity","0"], stdout=subprocess.DEVNULL, check=True)

    def test_bad_inputs(self):
        self.solve(ports="1123", code=2)
        self.solve(ROOT/"assets/coherent.s2p", code=2)
        for rows in ("1,0,0\n1,0,0", "1,0,nan\n2,0,0", "6e9,0,0\n7e9,0,0"):
            self.mask.write_text("hz,next_db,fext_db\n"+rows)
            self.solve(mask=self.mask, code=2)

    def test_modal_against_ngspice(self):
        subprocess.check_output(["ngspice","-n","-b",ROOT/"assets/modal.cir"], cwd=self.tmp)
        simulated = (self.tmp/"modal.dat").read_text().splitlines()
        generated = subprocess.check_output([sys.executable,ROOT/"scripts/modal_line.py","--even","55","80",
                                              "--odd","45","76","--stop-hz","5e9","--steps","20"], text=True)
        self.assertEqual(len(simulated), 20)
        for model in (MODEL.read_text(), generated):
            # First row equals the driven first column for this reciprocal fixture.
            rows = model.splitlines()[6::4]
            for line, ref in zip(rows, simulated, strict=True):
                for actual, expected in zip(line.split(), ref.split(), strict=True):
                    self.assertAlmostEqual(float(actual), float(expected), delta=1e-11)

    def test_frequency_roundoff(self):
        path = self.tmp/"rounded.s4p"
        samples = ["1000000000.0000001","1000999999.9999999","1002000000.0000002"]
        path.write_text("# Hz S RI R 50\n"+"".join(f+" "+("0 0 "*4+"\n")*4 for f in samples))
        self.mask.write_text("hz,next_db,fext_db\n1e9,-20,-20\n1001e6,-20,-20\n1002e6,-20,-20\n")
        data = self.solve(path, self.mask, extra=["--max-gap-hz","1e6"])
        self.assertEqual(data["samples"], 3)
        self.assertFalse(data["incomplete"])
        self.solve(path, self.mask, extra=["--max-gap-hz","999999"], code=3)
