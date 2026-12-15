import json
import math
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent
ASSETS = ROOT / "assets"


class DampingTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.plan = json.loads((ASSETS/"damping.json").read_text())
        for case in self.plan["cases"].values():
            case["file"] = str(ASSETS/"interaction.cir")

    def check(self, code=0):
        path = self.base/"plan.json"
        path.write_text(json.dumps(self.plan))
        proc = subprocess.run([sys.executable, ROOT/"scripts/damping.py", path], cwd=self.base,
                              capture_output=True, text=True)
        self.assertEqual(proc.returncode, code, proc.stderr or proc.stdout[:300])
        self.assertNotIn("Traceback", proc.stderr)
        if code != 2:
            return json.loads(proc.stdout)

    def test_joint_limits(self):
        r = self.check()
        self.assertEqual(r["evaluated"], 16)
        self.assertEqual([(v["r_ohm"], v["c_uf"]) for v in r["qualified"]], [(.47, 22), (.47, 47), (.47, 100)])
        self.assertEqual(r["qualified"][0]["resistor_mw_case"], "biased")
        limited = next(v for v in r["candidates"] if v["r_ohm"] == .1 and v["c_uf"] == 47)
        self.assertEqual(limited["cases"]["biased"]["failed"], ["capacitor_rms"])
        self.plan["max_resistor_mw"] = 1
        self.assertFalse(self.check(1)["qualified"])

    def test_loaded_branch_against_spice(self):
        # One physical network with 1 A port current and a zero-volt branch probe.
        deck = self.base/"loaded.cir"
        deck.write_text("""Biased 22 uF candidate, AC division with converter connected
I1 0 p DC 0 AC 1
Rline 0 a 40m
Lf a p 2.2u
Resr p b 8m
Cf b 0 10u
Ebuf x 0 p 0 1
Rbw x y 1k
Cbw y 0 1.6n
Gneg p 0 y 0 -0.2
Vsense p t DC 0
Rd t u 0.4935
Rc u v 20m
Lc v w 3n
Cd w 0 12.1u
.control
set numdgt=15
ac dec 10 10k 100k
let branch = mag(i(Vsense))
wrdata branch.dat branch
quit
.endc
.end
""")
        subprocess.check_output(["ngspice", "-n", "-b", deck], cwd=self.base)
        samples = [list(map(float, row.split())) for row in (self.base/"branch.dat").read_text().splitlines()]
        self.assertAlmostEqual(samples[0][0], 1e4, delta=.01)
        self.assertAlmostEqual(samples[-1][0], 1e5, delta=.01)
        low, high = samples[0][1], samples[-1][1]
        rms = math.hypot(low*.2, high)
        result = self.check()["qualified"][0]
        self.assertAlmostEqual(result["capacitor_rms_a"], rms)
        self.assertAlmostEqual(result["resistor_mw"], 493.5*rms*rms, places=5)

    def test_missing_tone_does_not_rate_power(self):
        self.plan["cases"]["biased"]["injection"][0]["hz"] = 12345
        r = self.check(3)
        self.assertGreater(r["unresolved"], 0)
        row = r["candidates"][0]["cases"]["biased"]
        self.assertEqual(row["missing_hz"], [12345])
        self.assertIsNone(row["resistor_mw"])
        self.assertIn("impedance", row["failed"])

    def test_ideal_matches_reference(self):
        self.plan["cases"].pop("biased")
        self.plan["cases"]["nominal"].update(esr_mohm=0, esl_nh=0)
        self.plan.update(resistors_ohm=[.47], capacitors_uf=[47])
        summary = self.check()["qualified"][0]
        self.assertAlmostEqual(summary["distance"], .91736606)
        self.assertAlmostEqual(summary["separation_db"], 21.48026105)

    def test_invalid_inputs(self):
        tones = self.plan["cases"]["nominal"]["injection"]
        tones.append(tones[0])
        self.check(2)
        tones.pop()
        self.plan["resistors_ohm"] = [-1]
        self.check(2)
