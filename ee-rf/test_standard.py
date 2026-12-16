import cmath
import json
import math
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent
ASSETS = ROOT/"assets/osl"


class StandardTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.output = self.base/"port.s1p"

    def export(self, code=0, **model):
        config = dict(frequency_hz=[0, 1e9, 2e9], z0_ohm=50)
        config.update(model)
        path = self.base/"model.json"
        path.write_text(json.dumps(config))
        p = subprocess.run([sys.executable, ROOT/"scripts/standard.py", path, "--export", self.output],
                           cwd=self.base, text=True, capture_output=True)
        self.assertEqual(p.returncode, code, p.stderr)
        self.assertNotIn("Traceback", p.stderr)
        if code == 0:
            return [complex(*map(float, line.split()[1:])) for line in self.output.read_text().splitlines()
                    if not line.startswith(("!", "#"))]

    def test_polynomial_and_static_limits(self):
        g = self.export(kind="open", capacitance_ff=[50, -2, .1, .05])
        self.assertEqual(g[0], 1)
        # At 2 GHz C = 46.8 fF. Reflection phase is -2 atan(w*C*Z0).
        self.assertAlmostEqual(cmath.phase(g[2]), -2*math.atan(4e9*math.pi*46.8e-15*50))
        self.assertEqual(self.export(kind="short", inductance_ph=[0]), [-1]*3)
        self.assertEqual(self.export(kind="load", resistance_ohm=50), [0]*3)

    def test_round_trip(self):
        g = self.export(kind="open", capacitance_ff=[0], delay_ps=125, loss_db=1)
        self.assertAlmostEqual(g[1], -1j*10**(-.1))
        self.assertAlmostEqual(g[2], -10**(-.1))

    def test_bad_definition_preserves_output(self):
        self.output.write_text("previous")
        for args in [dict(max_hz=1e9), dict(loss_db=-.1), dict(line_ohm=0),
                     dict(capacitance_ff=[1,-1]), dict(capacitance_ff=[0]*5), dict(delay_ns=100)]:
            self.export(2, **dict(dict(kind="open", capacitance_ff=[55]), **args))
            self.assertEqual(self.output.read_text(), "previous")

    def test_mixed_reference_types(self):
        cfg = json.loads((ASSETS/"offset.json").read_text())
        cfg["measured"] = str(ASSETS/cfg["measured"])
        for pair in cfg["standards"]+cfg["checks"]:
            pair["measured"] = str(ASSETS/pair["measured"])
            if "ideal" in pair:
                pair["ideal"] = str(ASSETS/pair["ideal"])
        cfg["standards"][0]["ideal"] = str(self.output)
        self.export(**json.loads((ASSETS/"example_open.json").read_text()))
        for expected in (2, 0):
            path = self.base/"plan.json"
            path.write_text(json.dumps(cfg))
            proc = subprocess.run(["uv", "run", ROOT/"scripts/osl.py", path],
                                  cwd=self.base, text=True, capture_output=True)
            self.assertEqual(proc.returncode, expected, proc.stderr)
            if expected:
                del cfg["standards"][0]["model"]
        result = json.loads(proc.stdout)
        self.assertLess(result["max_check_error"], 1e-12)
        self.assertAlmostEqual(result["worst_corrected_db"], 11.13489215)
