import json
import math
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent
BOARD = (ROOT/"assets/weave.kicad_pcb").read_text()


class WeaveBoardTests(unittest.TestCase):
    def setUp(self):
        self.cfg = json.loads((ROOT/"assets/kicad-weave.json").read_text())

    def solve(self, board=BOARD, code=1):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, "board.kicad_pcb")
            path.write_text(board)
            Path(tmp, "model.json").write_text(json.dumps(self.cfg))
            p = subprocess.run(["uv", "run", ROOT/"scripts/kicad_weave.py", path, "model.json"],
                               cwd=tmp, text=True, capture_output=True)
            self.assertEqual(p.returncode, code, p.stderr or p.stdout[:200])
            self.assertEqual(board, path.read_text())
            self.assertNotIn("Traceback", p.stderr)
            if code == 2:
                return p.stderr
            return json.loads(p.stdout)

    def test_named_and_numbered_nets(self):
        result = self.solve()
        self.assertEqual(result, self.solve(BOARD.replace("(net 1)", '(net "DP")')))
        self.assertAlmostEqual(result["positive_mm"], 60+math.sqrt(50))
        self.assertEqual(result["arc_reserve_ps"], 0)
        self.assertAlmostEqual(result["installed"]["worst_abs_ps"], 9.930142556)

    def test_branch_endpoints(self):
        extra = '(segment (start 70 20) (end 70 17) (width 0.2) (layer "F.Cu") (net 1))'
        board = BOARD.rstrip()[:-1] + extra + ")"
        result = self.solve(board)
        self.assertEqual(result["traces"]["positive"]["omitted_edges"], 1)
        self.cfg["positive"] = {"net": "DP"}
        self.assertIn("branched", self.solve(board, 2))

    def test_arc_and_layer_selection(self):
        board = (ROOT/"assets/pair.kicad_pcb").read_text()
        self.cfg["positive"]["to"] = ["F.Cu", 15, 10]
        self.cfg["positive"]["from"] = ["F.Cu", 10, 10]
        self.cfg["negative"]["from"] = ["F.Cu", 10, 16]
        self.cfg["negative"]["to"] = ["F.Cu", 14, 16]
        result = self.solve(board)
        self.assertAlmostEqual(result["negative_mm"], 2*math.pi)
        self.assertGreater(result["arc_reserve_ps"], 0)
        self.assertEqual(result["traces"]["negative"]["omitted_edges"], 2)
        self.cfg["arc_error_um"] = .001
        path = self.cfg["negative"]
        path["from"], path["to"] = path["to"], path["from"]
        fine = self.solve(board)
        self.assertAlmostEqual(fine["arc_reserve_ps"], result["arc_reserve_ps"]/100)
        for a, b in zip(result["candidates"], fine["candidates"]):
            self.assertLess(abs(a["worst_abs_ps"]-b["worst_abs_ps"]), result["arc_reserve_ps"])
        self.cfg["positive"] = {"net": "DP"}
        self.assertIn("excluding vias", self.solve(board, 2))

    def test_coordinate_frame(self):
        expected = dict(self.cfg, positive_mm=[[10, -20], [70, -20], [75, -15]],
                        negative_mm=[[10, -20.6], [70, -20.6], [75, -15.6]])
        with tempfile.TemporaryDirectory() as tmp:
            model = Path(tmp, "paths.json")
            model.write_text(json.dumps(expected))
            p = subprocess.run([sys.executable, ROOT/"scripts/weave.py", model],
                               text=True, capture_output=True)
            self.assertEqual(p.returncode, 1)
            for a, b in zip(json.loads(p.stdout)["candidates"], self.solve()["candidates"], strict=True):
                for name in self.cfg["cases"]:
                    self.assertAlmostEqual(a["cases"][name]["radius_ps"], b["cases"][name]["radius_ps"],
                                           delta=1e-10)

    def test_calibration_mismatch(self):
        self.cfg["width_mm"] = .16
        self.assertIn("width_mm", self.solve(code=2))
        self.cfg["negative"] = self.cfg["positive"]
        self.assertIn("different nets", self.solve(code=2))
