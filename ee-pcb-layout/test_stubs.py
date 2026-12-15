import json
from pathlib import Path
import re
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent
BOARD = (ROOT/"assets/stubs.kicad_pcb").read_text()


class StubTests(unittest.TestCase):
    def setUp(self):
        self.cfg = json.loads((ROOT/"assets/stubs.json").read_text())

    def run_board(self, board=BOARD, code=1):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp, "input.kicad_pcb")
            cfg = Path(tmp, "config.json")
            src.write_text(board)
            cfg.write_text(json.dumps(self.cfg))
            result = subprocess.run(["uv", "run", ROOT/"scripts/stubs.py", src, cfg],
                                    cwd=tmp, text=True, capture_output=True)
            self.assertEqual(result.returncode, code, result.stderr)
            self.assertNotIn("Traceback", result.stderr)
            self.assertEqual(src.read_text(), board)
            if code != 2:
                return json.loads(result.stdout)

    def test_open_line_notch(self):
        data = self.run_board()
        self.assertEqual(data["violations"], 1)
        a, b, c = data["vias"]
        self.assertEqual(c["stubs"], [])
        self.assertEqual(b["stubs"][0]["side"], "top")
        self.assertEqual(a["stubs"][0]["side"], "bottom")
        self.assertAlmostEqual(data["lowest_corner_ghz"], 24.613502299)
        self.assertAlmostEqual(data["max_corner_length_mm"], 1.189652611)
        text = subprocess.check_output(["ngspice", "-n", "-b", ROOT/"assets/stubs.cir"], text=True)
        notch = float(re.search(r"notch_hz\s*=\s*(\S+)", text)[1])
        self.assertAlmostEqual(a["stubs"][0]["nominal_ghz"], notch/1e9, delta=.00051)

    def test_two_ends_and_blind_via(self):
        self.cfg["nets"] = ["DM"]
        board = BOARD.replace('(layer "F.Cu") (net 2)', '(layer "In1.Cu") (net 2)').replace(
            '(layer "B.Cu") (net 2)', '(layer "In2.Cu") (net 2)')
        row = self.run_board(board, 0)["vias"][0]
        self.assertEqual([s["side"] for s in row["stubs"]], ["top", "bottom"])
        self.assertAlmostEqual(row["stubs"][1]["length_mm"], .2)
        blind = board.replace('(layers "F.Cu" "B.Cu") (net 2)', '(layers "In2.Cu" "In1.Cu") (net 2)')
        self.assertIsNone(self.run_board(blind, 0)["lowest_corner_ghz"])

    def test_uncertain_geometry(self):
        self.cfg["nets"] = ["DM", "absent"]
        self.assertEqual(self.run_board(code=3)["missing_vias"], ["absent"])
        self.cfg["nets"] = ["DM"]
        for extra in ('(via (at 14 16) (layers "F.Cu" "B.Cu") (net 2))',
                      '(segment (start 14 16) (end 14 15) (layer "In1.Cu") (net 2))'):
            self.assertTrue(self.run_board(BOARD.rstrip()[:-1]+extra+")", 3)["incomplete"])

    def test_corner_and_stack(self):
        self.cfg["min_notch_ghz"] = 25
        self.run_board()
        self.cfg.update(extra_length_mm=0, max_effective_er=4)
        self.run_board(code=0)
        self.cfg["depth_mm"]["In2.Cu"] = .1
        self.run_board(code=2)
