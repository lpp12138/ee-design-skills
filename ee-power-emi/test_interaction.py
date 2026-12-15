import json
import math
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent
DECK = ROOT/"assets/interaction.cir"


class InteractionTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)

    def check(self, data, args="", code=0):
        if isinstance(data, Path):
            path = data
        else:
            path = self.base/"test.csv"
            path.write_text("hz,zin_re,zin_im,dut_re,dut_im\n"+data)
        proc = subprocess.run([sys.executable, ROOT/"scripts/interaction.py", path, *args.split()],
                              capture_output=True, text=True, cwd=self.base)
        self.assertEqual(proc.returncode, code, proc.stderr or proc.stdout[:400])
        self.assertFalse((self.base/"trace.dat").exists())
        if code == 2:
            self.assertNotIn("Traceback", proc.stderr)
            return
        return json.loads(proc.stdout)

    def test_loaded_spice(self):
        args = "--min-distance 0.5 --min-separation-db 6"
        r = self.check(DECK, args, 1)
        self.assertEqual(r["failed"], ["bare"])
        self.assertEqual(r["cases"]["bare"]["violations"], 19)
        self.check(DECK, args+" --case damped")
        # Physically connect an identical input admittance to each filter.
        # The same 1 A Norton injection gives Vloaded/Vopen for each pair.
        netlist = DECK.read_text().split(".control")[0]
        for name in ("bare", "damp"):
            netlist += f"""
X{name} loaded{name} filter
I{name}load 0 loaded{name} DC 0 AC 1
E{name} x{name} 0 loaded{name} 0 1
R{name} x{name} y{name} 1k
C{name} y{name} 0 1.6n
G{name} loaded{name} 0 y{name} 0 -0.2
"""
        netlist += """Rextra loadeddamp extra 470m
Cextra extra 0 47u
.control
set wr_singlescale
set numdgt=15
ac dec 300 100 1Meg
let a = db(v(loadedbare)/v(bare))
let b = db(v(loadeddamp)/v(damp))
wrdata loaded.dat a b
quit
.endc
.end
"""
        model = self.base/"loaded.cir"
        model.write_text(netlist)
        subprocess.check_output(["ngspice", "-n", "-b", model], cwd=self.base)
        samples = [list(map(float, line.split())) for line in (self.base/"loaded.dat").read_text().splitlines()]
        for i, key in enumerate(("bare", "damped"), 1):
            peak = max(samples, key=lambda row: row[i])
            prediction = r["cases"][key]["closest"]
            self.assertAlmostEqual(peak[i], prediction["interaction_db"], places=6)
            self.assertAlmostEqual(peak[0], prediction["hz"], delta=.01)

    def test_phase_changes_result(self):
        r = self.check(ROOT/"assets/interaction.csv", "--min-distance .5 --min-separation-db 0", 1)
        self.assertEqual(r["failed"], ["negative"])
        row = r["cases"]["negative"]["closest"]
        self.assertAlmostEqual(row["interaction_db"], 20*math.log10(5))
        self.assertEqual(row["hz"], 1e4)
        self.assertEqual(r["cases"]["negative"]["failed_ranges"][0]["samples"], 1)

    def test_unresolved_chord(self):
        r = self.check("1,1,0,-.8,.5\n2,1,0,-.8,-.5", "--min-separation-db 0 --min-distance .4", 3)
        self.assertTrue(r["incomplete"])
        self.assertAlmostEqual(r["cases"]["dut"]["refine_interval"]["distance"], .2)

    def test_singular_and_zero(self):
        r = self.check("1,1,0,0,0\n2,1,0,-1,0", "--min-separation-db 0 --min-distance .1", 1)
        self.assertIsNone(r["cases"]["dut"]["closest"]["interaction_db"])
        self.assertEqual(r["cases"]["dut"]["closest"]["distance"], 0)
        self.check("1,1,0,1,0\n2,1,0,0,0", "--min-separation-db 0 --min-distance .1", 1)

    def test_invalid(self):
        args = "--min-separation-db 6 --min-distance .5"
        for row in ["2,0,0,1,1", "1,1,0,1,1", "2,1,0,nan,1", "2,1,0,1"]:
            self.check("1,1,0,.1,.1\n"+row, args, 2)
        self.check(DECK, args+" --case missing", 2)
