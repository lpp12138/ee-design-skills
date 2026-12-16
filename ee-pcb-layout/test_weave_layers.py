import json
import math
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parent
BOARD = ROOT/"assets/pair.kicad_pcb"


class WeaveLayersTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        layers = {name: dict(base_ps_mm=rate, pitch_mm=[1, 1], axis_deg=0, amplitude_ps_mm=[0, 0])
                  for name, rate in (("F.Cu", 6), ("B.Cu", 6.5))}
        self.case = dict(layers=layers, via_ps={"F.Cu/B.Cu": 5})
        self.cfg = dict(positive=dict(net="DP"), negative=dict(net="DM"),
                        fixed_n_minus_p_ps=5, installed_deg=0, limit_ps=10, reserve_ps=0,
                        width_mm_by_layer={"F.Cu": .2, "B.Cu": .2}, cases=dict(nominal=self.case))

    def solve(self, code=1, board=BOARD):
        path = self.folder/"layers.json"
        path.write_text(json.dumps(self.cfg))
        proc = subprocess.run(["uv", "run", ROOT/"scripts/kicad_weave.py", board, path],
                              cwd=self.folder, capture_output=True, text=True)
        self.assertEqual(proc.returncode, code, proc.stderr or proc.stdout[:500])
        self.assertNotIn("Traceback", proc.stderr)
        if code != 2:
            return json.loads(proc.stdout)["installed"]["cases"]["nominal"]

    def test_reference_delay(self):
        routes = subprocess.run(["uv", "run", ROOT/"scripts/kicad_routes.py", BOARD, ROOT/"assets/pair.json"],
                                cwd=self.folder, text=True, capture_output=True, check=True)
        path = self.folder/"routes.csv"
        path.write_text(routes.stdout)
        delay = subprocess.run([sys.executable, ROOT/"scripts/delay.py", path, "--limit-ps", "10",
                                "--reference", "DP"], cwd=self.folder, text=True, capture_output=True)
        self.assertEqual(delay.returncode, 1, delay.stderr)
        baseline = json.loads(delay.stdout)["paths"]["DM"]["delta_ps"]
        self.assertAlmostEqual(baseline, 5+6*(2*math.pi-5))
        case = self.solve()
        self.assertAlmostEqual(case["center_ps"], baseline)
        self.assertAlmostEqual(case["radius_ps"], 0)

    def test_independent_layer_radii_and_reversal(self):
        for layer in self.case["layers"].values():
            layer.update(pitch_mm=[1, 2.4], amplitude_ps_mm=[0, .08])
        forward = self.solve()
        front = forward["layers"]["F.Cu"]["radius_ps"]
        back = forward["layers"]["B.Cu"]["radius_ps"]
        self.assertGreater(front, 0)
        # 6 mm transverse separation equals 2.5 periods for the two 5 mm back traces.
        self.assertAlmostEqual(back, 2*5*.08)
        self.assertAlmostEqual(forward["radius_ps"], front+back)
        self.cfg["positive"].update({"from": ["B.Cu", 20, 10], "to": ["F.Cu", 10, 10]})
        self.cfg["negative"].update({"from": ["B.Cu", 19, 16], "to": ["F.Cu", 10, 16]})
        reverse = self.solve()
        for key in ("center_ps", "radius_ps", "worst_abs_ps"):
            self.assertAlmostEqual(forward[key], reverse[key])

    def test_one_leg_crosses_via(self):
        self.cfg["positive"].update({"from": ["F.Cu", 10, 10], "to": ["F.Cu", 15, 10]})
        first = self.solve()
        self.assertAlmostEqual(first["center_ps"], 5+6*(2*math.pi-5)+5+5*6.5)
        self.case["via_ps"]["F.Cu/B.Cu"] = 8
        self.assertAlmostEqual(self.solve()["center_ps"]-first["center_ps"], 3)

    def test_missing_parameters(self):
        for mapping, key in ((self.case["via_ps"], "F.Cu/B.Cu"), (self.case["layers"], "B.Cu"),
                             (self.cfg["width_mm_by_layer"], "F.Cu")):
            with self.subTest(key=key):
                value = mapping.pop(key)
                self.solve(2)
                mapping[key] = value

    def test_same_layer_registration_after_return(self):
        board = self.folder/"return.kicad_pcb"
        def path(net, y):
            return f"""
            (segment (start 0 {y}) (end 5 {y}) (width 0.2) (layer "F.Cu") (net "{net}"))
            (via (at 5 {y}) (layers "F.Cu" "B.Cu") (net "{net}"))
            (segment (start 5 {y}) (end 6 {y+.5}) (width 0.2) (layer "B.Cu") (net "{net}"))
            (via (at 6 {y+.5}) (layers "F.Cu" "B.Cu") (net "{net}"))
            (segment (start 6 {y+.5}) (end 11 {y+.5}) (width 0.2) (layer "F.Cu") (net "{net}"))
            """
        board.write_text('(kicad_pcb (layers (0 "F.Cu" signal) (31 "B.Cu" signal))'
                         + path("DP", 0) + path("DM", 2.25) + ')')
        self.case["layers"]["F.Cu"]["amplitude_ps_mm"] = [0, .08]
        self.case["via_ps"]["F.Cu/B.Cu"] = dict(positive=5, negative=5.5)
        row = self.solve(0, board)
        # Equal 5 mm sections half a pitch apart cancel on each leg.
        self.assertAlmostEqual(row["radius_ps"], 0)
        self.assertEqual(row["via_ps"], dict(positive=10, negative=11))
        self.assertAlmostEqual(row["center_ps"], 6)
