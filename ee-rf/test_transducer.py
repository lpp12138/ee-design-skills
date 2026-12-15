import json
import math
from pathlib import Path
import re
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent
AMP = ROOT / "assets/amplifier.s2p"
SRC = ROOT / "assets/source.s1p"
ANT = ROOT / "assets/antenna.s1p"


class GainTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)

    def solve(self, *args, code=0):
        proc = subprocess.run(["uv", "run", ROOT / "scripts/transducer.py", *args], cwd=self.base,
                              capture_output=True, text=True)
        self.assertEqual(proc.returncode, code, proc.stderr or proc.stdout)
        self.assertNotIn("Traceback", proc.stderr)
        if code != 2:
            return json.loads(proc.stdout)

    def fixture(self, name, rows, z=50):
        path = self.base / name
        path.write_text(f"# MHz S RI R {z}\n{rows}\n")
        return path

    def test_matched_and_gain_budget(self):
        r = self.solve(AMP)
        self.assertEqual(r["sampled_status"], "unrated")
        self.assertEqual(r["conditional_count"], 1)
        for row in r["points"]:
            self.assertAlmostEqual(row["gain_db"], row["matched_db"])
        report = self.solve(AMP, "--source", SRC, "--load", ANT, "--lo", "9e8",
                            "--available-dbm", "-30", "--min-gain-db", "6", code=1)
        self.assertEqual(report["failed_hz"], [2.4e9])
        self.assertGreater(report["points"][0]["change_db"], 0)
        self.assertAlmostEqual(report["minimum_delivered_dbm"], -24.96688275)

    def test_bilateral_series_resistor_against_spice(self):
        # 25 ohm series DUT gives S11=S22=.2, S21=S12=.8 in 50 ohms.
        dut = self.fixture("series.s2p", "1000 .2 0 .8 0 .8 0 .2 0")
        def port(name, impedance):
            g = (impedance-50)/(impedance+50)
            return self.fixture(name, f"1000 {g.real} {g.imag}")
        w = 2*math.pi*1e9
        zs, zl = 35+1j*w*4e-9, 75+1/(1j*w*3e-12)
        r = self.solve(dut, "--source", port("s.s1p", zs), "--load", port("l.s1p", zl))["points"][0]
        for key, z in [("gamma_in", zl+25), ("gamma_out", zs+25)]:
            gamma = (z-50)/(z+50)
            self.assertAlmostEqual(r[key]["real"], gamma.real)
            self.assertAlmostEqual(r[key]["imag"], gamma.imag)
        circuit = self.base / "series.cir"
        circuit.write_text("""Transducer gain at 1 GHz with a 1 V open circuit source
V1 s 0 dc 0 ac 1
Rs s n 35
Ls n a 4n
Rd a b 25
Cl b out 3p
Rl out 0 75
.control
set numdgt=14
ac lin 1 1G 1G
let power_ratio = mag(v(out))^2 / 75 * 4 * 35
print power_ratio
quit
.endc
.end
""")
        raw = subprocess.check_output(["ngspice", "-n", "-b", circuit], text=True)
        self.assertAlmostEqual(r["gain_linear"], float(re.search(r"power_ratio\s*=\s*(\S+)", raw)[1]), places=9)

    def test_grid_and_reference(self):
        self.solve(AMP, "--source", SRC, code=2)
        self.solve(AMP, "--load", ANT, "--lo", "1e9", code=2)
        r = self.solve(AMP, "--load", ANT, "--lo", "1e9", "--interpolate")
        self.assertEqual(r["inputs"]["device"]["interpolated_hz"], [1e9])
        self.assertEqual(r["inputs"]["load"]["interpolated_hz"], [1e9])
        self.solve(AMP, "--load", self.fixture("z.s1p", "100 0 0", 75), code=2)
        self.solve(AMP, "--source", AMP, code=2)

    def test_zero_power_and_singular(self):
        thru = self.fixture("thru.s2p", "1 0 0 1 0 1 0 0 0")
        open_port = self.fixture("open.s1p", "1 1 0")
        self.solve(thru, "--source", open_port, code=2)
        self.solve(thru, "--load", self.fixture("active.s1p", "1 1.2 0"), code=2)
        row = self.solve(thru, "--load", open_port, "--min-gain-db", "-100", code=1)["points"][0]
        self.assertEqual(row["gain_linear"], 0)
        self.assertIsNone(row["gain_db"])
        pole = self.fixture("pole.s2p", "1 0 0 2 0 .1 0 2 0")
        bad = self.solve(pole, "--load", self.fixture("l.s1p", "1 .5 0"), code=3)
        self.assertTrue(bad["incomplete"])
        self.assertIsNone(bad["points"][0]["gamma_in"])
