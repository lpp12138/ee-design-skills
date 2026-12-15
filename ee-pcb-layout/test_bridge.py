import json
import math
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent
BOARD = (ROOT / "assets/bridge.kicad_pcb").read_text()


class BridgeTests(unittest.TestCase):
    def setUp(self):
        self.cfg = json.loads((ROOT / "assets/bridge.json").read_text())

    def measure(self, board=BOARD, code=0):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, "test.kicad_pcb")
            path.write_text(board)
            Path(tmp, "config.json").write_text(json.dumps(self.cfg))
            p = subprocess.run(["uv", "run", ROOT / "scripts/bridge.py", path, "config.json"],
                               cwd=tmp, text=True, capture_output=True)
            self.assertEqual(path.read_text(), board)
            self.assertEqual(p.returncode, code, p.stderr or p.stdout)
            if code == 2:
                self.assertNotIn("Traceback", p.stderr)
                return p.stderr
            return json.loads(p.stdout)

    def test_symmetry_and_power_balance(self):
        report = self.measure()
        self.assertEqual(len(report["vias"]), 2)
        expected = .017241*1.195*1.6/(math.pi*.025*.475)
        for via in report["vias"]:
            self.assertAlmostEqual(via["current_a"], 1)
            self.assertAlmostEqual(via["resistance_mohm"], expected)
        self.assertAlmostEqual(report["source_a"], 2)
        self.assertAlmostEqual(report["loss_mw"], 2*report["loads"]["TP2"]["drop_mv"])
        self.assertAlmostEqual(report["via_loss_mw"], 2*expected)

    def test_unresolved_contact_grid(self):
        self.cfg["step_mm"] = .2
        r = self.measure(code=3)
        self.assertGreater(r["loads"]["TP2"]["change_mv"], self.cfg["tolerance_mv"])

    def test_unequal_plating_and_refinement(self):
        board = BOARD.replace("(drill 0.5)", "(drill 0.3)", 1)
        self.cfg["holes"].append(dict(drill_mm=.3, finished_mm=.27, plating_um=15))
        self.cfg["tolerance_a"] = .1
        a, b = self.measure(board)["vias"]
        self.assertLess(a["current_a"], b["current_a"])
        self.assertAlmostEqual(a["current_a"]+b["current_a"], 2)
        self.cfg["tolerance_a"] = 1e-10
        self.assertTrue(self.measure(board, 3)["incomplete"])

    def test_reversed_load_and_tight_budget(self):
        self.cfg["source"], self.cfg["loads"]["TP2"] = (
            self.cfg["loads"]["TP2"], dict(self.cfg["source"], current_a=2, max_drop_mv=1))
        report = self.measure(code=1)
        self.assertAlmostEqual(report["vias"][0]["current_a"], -1)
        self.assertEqual(report["loads"]["TP2"]["status"], "over")

    def test_middle_plane_tap(self):
        start = BOARD.index('  (zone (net 1) (net_name "VCC") (layer "B.Cu")')
        inner = BOARD[start:BOARD.rfind(")")].replace("B.Cu", "In1.Cu")
        board = BOARD[:start]+inner+BOARD[start:]
        board = board.replace('(31 "B.Cu" signal)', '(1 "In1.Cu" signal) (31 "B.Cu" signal)')
        self.cfg["layers"]["In1.Cu"] = dict(z_mm=.6, copper_um=18)
        self.cfg["loads"]["middle"] = dict(layer="In1.Cu", box=[12, 12, 13, 14],
                                             current_a=.5, max_drop_mv=10)
        self.cfg["loads"]["TP2"]["max_drop_mv"] = 10
        result = self.measure(board)
        self.assertEqual(len(result["vias"]), 4)
        for layer, amps in [("F.Cu", 2.5), ("In1.Cu", 2)]:
            self.assertAlmostEqual(sum(v["current_a"] for v in result["vias"] if v["start"] == layer), amps)
        self.assertAlmostEqual(result["loss_mw"], sum(r["drop_mv"]*r["current_a"]
                                                      for r in result["loads"].values()))

    def test_missing_connections(self):
        missing = "\n".join(line for line in BOARD.splitlines() if "(via " not in line)
        self.assertIn("No vias", self.measure(missing, 3)["reason"])
        self.assertTrue(self.measure(BOARD.replace("filled_polygon", "polygon", 1), 3)["incomplete"])
        self.cfg["holes"] = []
        self.assertIn("drill", self.measure(code=2))
